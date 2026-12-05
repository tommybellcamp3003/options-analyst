"""Strategy Lab pipeline (CIO + Orchestrator, spec §4, §9A, §18).

For each Inventor hypothesis:
  1. register (duplicate / renamed-failure check)
  2. development 2018-2022: evaluate every pre-registered parameter point
     (all counted as trials), pick the best by dev expectancy
  3. walk-forward inside development (expanding window, yearly steps)
  4. overfitting check (PBO via CSCV) and parameter stability
  5. Refiner: if development fails, up to N bounded revisions (dev data only)
  6. independent out-of-sample (default 2023-01 .. 2024-06), cost stress,
     random-entry benchmark, Deflated Sharpe, block bootstrap -> Skeptic gates
  7. pass -> validation -> final_pending (holdout needs OWNER authorization)
  8. holdout (separate command) -> probation (paper trading on real data)

All evidence is recorded as experiments + ledger events. Profitability is not
the goal of the software: it is expected that most or all hypotheses fail.
"""
from __future__ import annotations

import json
import statistics as st
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

from ..data.history import HistoryCache
from ..data.providers import ProviderUnavailable
from .backtest import BacktestResult, RegimeSeries, SeriesData, run_backtest
from .metrics import by_group, summarize
from .modeled import ModelAssumptions
from .registry import DuplicateStrategy, PermissionDenied, Registry
from .skeptic import block_bootstrap_mean, deflated_sharpe, evaluate, pbo_cscv
from .strategies import Exits, StrategySpec, grid_points, inventor_library

SCORECARD = Path(__file__).resolve().parent.parent.parent / "data_seed" / "scorecard.json"
VOL_INDEX = {"SPY": "VIXCLS", "QQQ": "VXNCLS", "IWM": "RVXCLS", "DIA": "VXDCLS"}


def load_scorecard(path: Path = SCORECARD) -> dict:
    return json.loads(path.read_text())


@dataclass
class LabConfig:
    data_start: date = date(2016, 6, 1)
    dev: tuple[date, date] = (date(2018, 1, 1), date(2022, 12, 31))
    oos: tuple[date, date] = (date(2023, 1, 1), date(2024, 6, 30))
    holdout: tuple[date, date] = (date(2024, 7, 1), date.today())
    random_runs: int = 40
    seed: int = 7
    max_refinements: int = 3
    wf_years: tuple[int, ...] = (2019, 2020, 2021, 2022)
    pbo_blocks: int = 8
    assumptions: ModelAssumptions = field(default_factory=ModelAssumptions)


def load_universe(symbols: list[str], sources: list, cache: HistoryCache, cfg: LabConfig,
                  use_vol_index: bool = True) -> tuple[dict[str, SeriesData], list[str]]:
    data, notes = {}, []
    for sym in symbols:
        try:
            h = cache.price_history(sym, cfg.data_start, date.today(), sources)
        except ProviderUnavailable as exc:
            notes.append(f"{sym}: {exc}")
            continue
        vix = None
        if use_vol_index and sym in VOL_INDEX and h.provenance.label != "SYNTHETIC_FIXTURE":
            try:
                vix = cache.fred(VOL_INDEX[sym])
            except Exception as exc:  # noqa: BLE001
                notes.append(f"{sym}: volatility index unavailable ({exc}); using realized-vol estimate")
        data[sym] = SeriesData(sym, [b.day for b in h.bars], [b.close for b in h.bars], h.provenance.label, vix)
    return data, notes


class Lab:
    def __init__(self, registry: Registry, data: dict[str, SeriesData], cfg: LabConfig | None = None,
                 scorecard: dict | None = None):
        self.reg, self.data, self.cfg = registry, data, cfg or LabConfig()
        self.score = scorecard or load_scorecard()
        self.gates = self.score["gates"]
        self.rf = self.score["risk_fraction_per_trade"]
        self.regime = RegimeSeries(data.get("SPY"))

    # ---------------------------------------------------------------- helpers
    def bt(self, spec: StrategySpec, window: tuple[date, date], assumptions: ModelAssumptions | None = None) -> BacktestResult:
        return run_backtest(spec, self.data, window[0], window[1], assumptions or self.cfg.assumptions, self.regime,
                            symbols=[s for s in spec.universe if s in self.data])

    def _summ(self, res: BacktestResult, window) -> dict:
        m = summarize(res.trades, window[0], window[1], self.rf)
        m["by_symbol"] = by_group(res.trades, lambda t: t.symbol)
        m["by_regime"] = by_group(res.trades, lambda t: t.regime.split("+")[0])
        m["skipped"] = res.skipped
        return m

    def _develop(self, vid: int, spec: StrategySpec) -> dict:
        """Evaluate every registered grid point on development data."""
        grid = grid_points(spec.param_grid) or [spec.params]
        results = []
        for p in grid:
            s = spec.with_params({**spec.params, **p})
            res = self.bt(s, self.cfg.dev)
            m = self._summ(res, self.cfg.dev)
            self.reg.record_experiment(vid, "development", res.data_label, self.cfg.dev, s.params, m)
            results.append((s, res, m))
        eligible = [x for x in results if x[2].get("trades", 0) >= self.gates["min_dev_trades"]]
        pool = eligible or results
        best = max(pool, key=lambda x: x[2].get("expectancy_ror", -9))
        # PBO matrix: variants x time blocks (mean return on risk per block; 0 if no trades)
        blocks = self._blocks(self.cfg.dev, self.cfg.pbo_blocks)
        matrix = [[st.fmean([t.ret_on_risk for t in r.trades if b0 <= t.exit_day <= b1] or [0.0]) for b0, b1 in blocks]
                  for _, r, _ in results]
        pbo = pbo_cscv(matrix)
        # parameter stability: neighbours of the selected point (one parameter changed)
        sel = best[0].params
        neigh = [m for s, _, m in results if sum(s.params.get(k) != sel.get(k) for k in spec.param_grid) == 1]
        share = (sum(1 for m in neigh if (m.get("expectancy_ror") or -1) > 0) / len(neigh)) if neigh else None
        sharpes = [m["sharpe_per_trade"] for _, _, m in results if m.get("sharpe_per_trade") is not None]
        var_sr = st.pvariance(sharpes) if len(sharpes) > 1 else None
        wf = self._walk_forward(vid, spec, grid)
        return {"best": best, "results": results, "pbo": pbo, "neighbor_share": share, "var_sr": var_sr, "walk_forward": wf,
                "eligible": bool(eligible)}

    @staticmethod
    def _blocks(window, k):
        a, b = window
        span = (b - a).days
        out = []
        for i in range(k):
            s = date.fromordinal(a.toordinal() + span * i // k)
            e = date.fromordinal(a.toordinal() + span * (i + 1) // k - (0 if i == k - 1 else 1))
            out.append((s, e))
        return out

    def _walk_forward(self, vid: int, spec: StrategySpec, grid: list[dict]) -> dict:
        """Expanding-window selection: choose params on dev years before Y, test on Y."""
        test_trades, picks = [], []
        start = self.cfg.dev[0]
        for y in self.cfg.wf_years:
            train = (start, date(y - 1, 12, 31))
            test = (date(y, 1, 1), date(y, 12, 31))
            scored = []
            for p in grid:
                s = spec.with_params({**spec.params, **p})
                m = summarize(self.bt(s, train).trades, *train)
                scored.append((m.get("expectancy_ror", -9) if m.get("trades", 0) >= 10 else -9, s))
            chosen = max(scored, key=lambda x: x[0])[1]
            tr = self.bt(chosen, test).trades
            test_trades.extend(tr)
            picks.append({"year": y, "params": chosen.params, "test_trades": len(tr)})
        m = summarize(test_trades, date(self.cfg.wf_years[0], 1, 1), self.cfg.dev[1], self.rf)
        m["picks"] = picks
        label = "+".join(sorted({self.data[s].label for s in self.data})) + "|MODELED_ESTIMATE"
        self.reg.record_experiment(vid, "walk_forward", label, (date(self.cfg.wf_years[0], 1, 1), self.cfg.dev[1]),
                                   {"selection": "expanding window, yearly"}, m)
        return m

    def _dev_ok(self, d: dict) -> tuple[bool, list[str]]:
        m = d["best"][2]
        why = []
        if not d["eligible"]:
            why.append(f"no setting reached {self.gates['min_dev_trades']} development trades")
        if (m.get("expectancy_ror") or -1) <= 0:
            why.append(f"best development expectancy {m.get('expectancy_ror')} <= 0")
        if (d["walk_forward"].get("expectancy_ror") or -1) <= 0:
            why.append(f"walk-forward expectancy {d['walk_forward'].get('expectancy_ror')} <= 0")
        return not why, why

    def _refinements(self, spec: StrategySpec) -> list[StrategySpec]:
        """Refiner (Agent 04): bounded, rationale-backed revisions using
        development data only. Each one is a new version and a counted trial."""
        bull = spec.direction == "bullish"
        trend = ("BULLISH_TRENDING",) if bull else ("BEARISH_TRENDING",)
        return [
            replace(spec, regimes=trend, name=spec.name + " [regime-filtered]"),
            replace(spec, target_dte=60 if spec.target_dte < 50 else 30, name=spec.name + " [alt DTE]"),
            replace(spec, exits=Exits(profit_take=0.75, stop_loss=0.5, max_hold_days=spec.exits.max_hold_days,
                                      exit_dte=spec.exits.exit_dte), name=spec.name + " [wider target]"),
        ][: self.cfg.max_refinements]

    # ------------------------------------------------------------------ run
    def run_hypothesis(self, spec: StrategySpec) -> dict:
        reg = self.reg
        try:
            vid = reg.register(spec, "inventor")
        except DuplicateStrategy as exc:
            return {"family": spec.family, "status": "skipped", "reason": str(exc)}
        reg.transition(vid, "development", "backtester", "registered; starting development backtests")
        d = self._develop(vid, spec)
        ok, why = self._dev_ok(d)
        version_n = spec.version
        tried = [(vid, spec, d)]
        if not ok:
            reg.transition(vid, "rejected", "skeptic", "development failed: " + "; ".join(why))
            for ref in self._refinements(spec):
                version_n += 1
                ref = replace(ref, version=version_n)
                try:
                    rid = reg.register(ref, "refiner", parent_id=vid)
                except DuplicateStrategy as exc:
                    reg.log("refiner", "refinement_skipped", spec.family, vid, reason=str(exc))
                    continue
                reg.transition(rid, "development", "backtester", f"refinement of #{vid}: {ref.name}")
                rd = self._develop(rid, ref)
                rok, rwhy = self._dev_ok(rd)
                tried.append((rid, ref, rd))
                if rok:
                    vid, spec, d, ok = rid, ref, rd, True
                    break
                reg.transition(rid, "rejected", "skeptic", "development failed: " + "; ".join(rwhy))
        if not ok:
            return {"family": spec.family, "status": "rejected", "stage": "development",
                    "versions_tried": len(tried), "reason": "; ".join(why)}

        # ---- independent out-of-sample (Skeptic) -------------------------
        sel = d["best"][0]
        if sel.params != reg.spec(vid).params:
            reg.log("cio", "selected_params", spec.family, vid, params=sel.params)
        oos_res = self.bt(sel, self.cfg.oos)
        oos_m = self._summ(oos_res, self.cfg.oos)
        stress = summarize(self.bt(sel, self.cfg.oos, self.cfg.assumptions.stressed(2.0)).trades, *self.cfg.oos, self.rf)
        rnd = self._random_benchmark(sel, oos_m)
        r = [t.ret_on_risk for t in oos_res.trades]
        extra = {
            "walk_forward_expectancy": d["walk_forward"].get("expectancy_ror"),
            "dsr": deflated_sharpe(r, reg.count_trials(spec.family), d["var_sr"]),
            "bootstrap": block_bootstrap_mean(r, seed=self.cfg.seed),
            "pbo": d["pbo"],
            "stress_expectancy": stress.get("expectancy_ror"),
            "random_benchmark_p": rnd["p"],
            "random_benchmark": rnd,
            "param_neighbor_share": d["neighbor_share"],
        }
        verdict = evaluate(oos_m, d["best"][2], self.gates, extra)
        verdict["modeled_data_caveat"] = ("Option prices are MODELED ESTIMATES. A PASS here is provisional: real "
                                          "recorded chains and paper probation must confirm it.")
        reg.record_experiment(vid, "oos", oos_res.data_label, self.cfg.oos, sel.params, oos_m | {"extra": extra},
                              verdict, seed=self.cfg.seed, actor="skeptic")
        if verdict["verdict"] == "FAIL":
            reg.transition(vid, "rejected", "skeptic", "out-of-sample failed: " + "; ".join(verdict["failed"][:4]))
            return {"family": spec.family, "status": "rejected", "stage": "out_of_sample", "version_id": vid,
                    "failed": verdict["failed"]}
        try:
            reg.transition(vid, "validation", "skeptic", "passed out-of-sample gates", {"passed": verdict["passed"]})
            reg.transition(vid, "final_pending", "skeptic", "frozen; protected holdout awaits owner authorization")
        except PermissionDenied as exc:
            reg.log("skeptic", "promotion_blocked", spec.family, vid, reason=str(exc))
            return {"family": spec.family, "status": "development", "version_id": vid,
                    "note": f"Passed gates on non-market data but cannot be promoted: {exc}"}
        return {"family": spec.family, "status": "final_pending", "version_id": vid, "passed": verdict["passed"]}

    def _random_benchmark(self, spec: StrategySpec, oos_m: dict) -> dict:
        """Same structure/exits/universe with random entries at a matched rate."""
        n_days = max(sum(1 for s in spec.universe if s in self.data) * 252 * 1.5, 1)
        prob = min(max(oos_m.get("trades", 0) / n_days * 3, 0.002), 0.2)
        exps = []
        for k in range(self.cfg.random_runs):
            rs = replace(spec, signal="random", params={"seed": self.cfg.seed * 1000 + k, "prob": prob}, regimes=())
            m = summarize(self.bt(rs, self.cfg.oos).trades, *self.cfg.oos)
            if m.get("trades"):
                exps.append(m["expectancy_ror"])
        e = oos_m.get("expectancy_ror")
        if e is None or not exps:
            return {"p": None, "runs": len(exps)}
        return {"p": round(sum(1 for x in exps if x >= e) / len(exps), 4), "runs": len(exps),
                "random_mean": round(st.fmean(exps), 4), "entry_prob": round(prob, 4)}

    def run_holdout(self, vid: int, authorized_by: str) -> dict:
        """Protected final evaluation. One use per family, owner authorization required."""
        row = self.reg.get(vid)
        if row["status"] != "final_pending":
            raise PermissionDenied(f"Version #{vid} is {row['status']}, not final_pending")
        self.reg.open_holdout(row["family"], authorized_by)
        spec = self.reg.spec(vid)
        sel_params = next((e["params"] for e in reversed(self.reg.experiments_for(vid)) if e["kind"] == "oos"), spec.params)
        sel = spec.with_params(sel_params)
        res = self.bt(sel, self.cfg.holdout)
        m = self._summ(res, self.cfg.holdout)
        g = self.score["holdout_gates"]
        fails = []
        if m.get("trades", 0) < g["min_trades"]:
            fails.append(f"{m.get('trades', 0)} trades < {g['min_trades']}")
        if (m.get("expectancy_ror") or -1) <= g["min_expectancy_ror"]:
            fails.append(f"expectancy {m.get('expectancy_ror')}")
        if (m.get("profit_factor") or 0) < g["min_profit_factor"]:
            fails.append(f"profit factor {m.get('profit_factor')}")
        verdict = {"verdict": "FAIL" if fails else "PASS", "failed": fails}
        self.reg.record_experiment(vid, "holdout", res.data_label, self.cfg.holdout, sel.params, m, verdict,
                                   actor="skeptic")
        if fails:
            self.reg.transition(vid, "rejected", "skeptic", "holdout failed: " + "; ".join(fails))
        else:
            self.reg.transition(vid, "probation", "skeptic", "holdout passed; paper probation on real data begins")
        return {"version_id": vid, **verdict, "metrics": {k: m.get(k) for k in ("trades", "expectancy_ror", "profit_factor")}}

    def run_all(self, library: list[StrategySpec] | None = None) -> list[dict]:
        self.reg.log("cio", "lab_run_started", detail_windows={"dev": self.cfg.dev, "oos": self.cfg.oos},
                     symbols=sorted(self.data), labels=sorted({d.label for d in self.data.values()}))
        out = [self.run_hypothesis(s) for s in (library or inventor_library())]
        self.reg.log("cio", "lab_run_finished", summary=out)
        return out
