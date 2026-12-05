"""Live (paper) side of the lab: paper probation, owner approval and the
Setup Scanner (Agent 09). Uses real current data from the configured
provider; every action goes through the Risk Manager and is recorded.

Timing matches the backtest: the signal is read from the LAST COMPLETED
session's close, and the paper entry uses current quotes.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

from ..config import SECTORS
from ..data.models import OptionQuote
from ..data.providers import MarketDataProvider
from ..engine.payoff import Leg, Position
from ..events import EventCalendar
from ..paper import FillError, PaperPortfolio, RiskVeto
from ..regime import detect_regime
from ..risk import RiskManager
from .modeled import strike_step
from .registry import PermissionDenied, Registry
from .strategies import StrategySpec


def _pick_expiry(exps: list[date], today: date, target: int) -> date | None:
    ok = [e for e in exps if 21 <= (e - today).days <= 75]
    return min(ok, key=lambda e: abs((e - today).days - target)) if ok else None


def _by_delta(chain: list[OptionQuote], kind: str, target: float) -> OptionQuote | None:
    c = [o for o in chain if o.kind == kind and o.delta is not None and o.bid is not None and o.ask]
    return min(c, key=lambda o: abs(abs(o.delta) - target)) if c else None  # type: ignore[arg-type]


def build_live_legs(spec: StrategySpec, chain: list[OptionQuote], S: float) -> list[tuple[OptionQuote, int]] | str:
    """Translate the frozen contract rule into real listed contracts, or return the reason it can't."""
    st = spec.structure
    kind = "call" if st in ("long_call", "bull_call_debit", "bear_call_credit") else "put"
    anchor = _by_delta(chain, kind, spec.long_delta)
    if anchor is None:
        return "no contract with usable delta and quotes"
    if st in ("long_call", "long_put"):
        return [(anchor, 1)]
    w = spec.width_steps * strike_step(S)
    up = st in ("bull_call_debit", "bear_call_credit")
    target_k = anchor.strike + w if up else anchor.strike - w
    same = [o for o in chain if o.kind == kind and o.bid is not None and o.ask and
            (o.strike > anchor.strike if up else o.strike < anchor.strike)]
    if not same:
        return "no second strike available"
    wing = min(same, key=lambda o: abs(o.strike - target_k))
    if st in ("bull_call_debit", "bear_put_debit"):
        return [(anchor, 1), (wing, -1)]
    return [(anchor, -1), (wing, 1)]  # credit: sell the delta strike, buy the wing


def evaluate_signal(spec: StrategySpec, provider: MarketDataProvider, symbol: str, today: date,
                    regime_labels: list[str]) -> dict:
    h = provider.history(symbol, today - timedelta(days=420), today)
    bars = [b for b in h.bars if b.day < today]  # last COMPLETED session only
    closes = [b.close for b in bars]
    if len(closes) < 220:
        return {"signal": False, "reason": "insufficient history", "data_label": h.provenance.label}
    fired = spec.signal_at(closes, len(closes) - 1)
    reg_ok = not spec.regimes or bool(set(spec.regimes) & set(regime_labels))
    return {"signal": fired and reg_ok, "raw_signal": fired, "regime_ok": reg_ok, "signal_day": bars[-1].day,
            "close": closes[-1], "data_label": h.provenance.label}


class LiveDesk:
    def __init__(self, registry: Registry, provider: MarketDataProvider, store, risk: RiskManager | None = None,
                 calendar: EventCalendar | None = None, scorecard: dict | None = None):
        from .pipeline import load_scorecard

        self.reg, self.p, self.store = registry, provider, store
        self.risk = risk or RiskManager()
        self.cal = calendar or EventCalendar()
        self.score = scorecard or load_scorecard()

    def regime_now(self, today: date) -> list[str]:
        try:
            h = self.p.history("SPY", today - timedelta(days=420), today)
            return detect_regime([b.close for b in h.bars if b.day < today]).labels
        except Exception:  # noqa: BLE001
            return ["UNCERTAIN"]

    # -------------------------------------------------------- probation
    def run_probation(self, today: date | None = None) -> dict:
        today = today or date.today()
        pf = PaperPortfolio(self.store, "PROBATION", self.risk)
        report = {"day": today.isoformat(), "opened": [], "closed": [], "skipped": [], "errors": []}
        live = [v for v in self.reg.all_versions() if v["status"] == "probation"]
        self._manage_exits(pf, today, report)
        regime = self.regime_now(today)
        open_syms = {(t.get("strategy_version"), h.underlying) for pid, legs in pf.state().holdings.items()
                     for h in legs.values() for t in [pf.position_tags(pid)]}
        for v in live:
            spec = StrategySpec.from_json(v["spec"])
            for sym in spec.universe:
                if (v["id"], sym) in open_syms:
                    continue
                try:
                    sig = evaluate_signal(spec, self.p, sym, today, regime)
                    if "SYNTHETIC" in sig["data_label"]:
                        report["skipped"].append(f"{sym}: synthetic data cannot be used for probation")
                        continue
                    if not sig["signal"]:
                        continue
                    exp = _pick_expiry(self.p.expirations(sym), today, spec.target_dte)
                    if exp is None:
                        report["skipped"].append(f"{sym}: no expiry 21-75 days out")
                        continue
                    legs = build_live_legs(spec, self.p.chain(sym, exp), sig["close"])
                    if isinstance(legs, str):
                        report["skipped"].append(f"{sym}: {legs}")
                        continue
                    pid, dec = pf.open(legs, SECTORS.get(sym, "other"), today,
                                       tags={"strategy_version": v["id"], "family": v["family"],
                                             "signal_day": str(sig["signal_day"]), "regime": "+".join(regime)})
                    report["opened"].append({"version": v["id"], "symbol": sym, "position_id": pid})
                except (RiskVeto, FillError) as exc:
                    report["skipped"].append(f"{sym}: {exc}")
                except Exception as exc:  # noqa: BLE001
                    report["errors"].append(f"{sym}: {exc}")
        self.reg.log("paper_auditor", "probation_run", None, None, **report)
        return report

    def _manage_exits(self, pf: PaperPortfolio, today: date, report: dict) -> None:
        st = pf.state()
        for pid, legs in st.holdings.items():
            tags = pf.position_tags(pid)
            vid = tags.get("strategy_version")
            if vid is None:
                continue
            spec = self.reg.spec(vid)
            first = next(iter(legs.values()))
            try:
                if first.expiry < today:
                    h = self.p.history(first.underlying, first.expiry - timedelta(days=7), first.expiry)
                    closes = {first.underlying: next(b.close for b in reversed(h.bars) if b.day <= first.expiry)}
                    pf.settle_expired(today, closes)
                    report["closed"].append({"position_id": pid, "reason": "expiry"})
                    continue
                chain = {o.occ_symbol: o for o in self.p.chain(first.underlying, first.expiry)}
                if any(i not in chain for i in legs):
                    report["errors"].append(f"{pid}: missing quotes; position left open")
                    continue
                value = sum(h.quantity * ((chain[i].bid if h.quantity > 0 else chain[i].ask) or 0) * 100
                            for i, h in legs.items())
                cost = sum(h.quantity * h.avg_price * 100 for h in legs.values())
                pnl = value - cost
                ml = st.position_max_loss.get(pid) or abs(cost)
                pos = Position([Leg(h.kind, h.quantity, h.avg_price, h.strike, h.expiry) for h in legs.values()])  # type: ignore[arg-type]
                mp = pos.max_profit()
                target = spec.exits.profit_take * (mp if math.isfinite(mp) else abs(cost))
                held = (today - datetime.fromisoformat(str(tags.get("signal_day", today))).date()).days
                reason = ("profit_target" if pnl >= target else "stop_loss" if pnl <= -spec.exits.stop_loss * ml
                          else "max_hold" if held >= spec.exits.max_hold_days
                          else "dte_exit" if (first.expiry - today).days <= spec.exits.exit_dte else None)
                if reason:
                    pf.close(pid, chain)
                    report["closed"].append({"position_id": pid, "reason": reason})
            except Exception as exc:  # noqa: BLE001
                report["errors"].append(f"{pid}: {exc}")

    def probation_evidence(self, vid: int) -> dict:
        pf = PaperPortfolio(self.store, "PROBATION", self.risk)
        trades = [c for c in pf.closed_positions() if c["tags"].get("strategy_version") == vid]
        started = next((e["ts"] for e in reversed(self.reg.ledger(self.reg.get(vid)["family"]))
                        if e["version_id"] == vid and e["event"].endswith("->probation")), None)
        weeks = ((datetime.now(timezone.utc) - started.replace(tzinfo=started.tzinfo or timezone.utc)).days / 7) if started else 0
        rules = self.score["probation"]
        ror = [t["pnl"] / t["max_loss"] for t in trades if t["max_loss"]]
        return {"trades": len(trades), "weeks": round(weeks, 1),
                "expectancy_ror": round(sum(ror) / len(ror), 4) if ror else None,
                "total_pnl": round(sum(t["pnl"] for t in trades), 2),
                "meets_minimum": weeks >= rules["min_weeks"] and len(trades) >= rules["min_trades"],
                "rules": rules}

    def request_approval(self, vid: int) -> dict:
        ev = self.probation_evidence(vid)
        self.reg.transition(vid, "awaiting_approval", "cio", "probation complete; presenting to owner", {"probation": ev})
        return ev

    def owner_decision(self, vid: int, approve: bool, note: str) -> None:
        """Only callable from the owner's own action in the dashboard/CLI."""
        if not note.strip():
            raise PermissionDenied("A note explaining the decision is required")
        self.reg.transition(vid, "approved" if approve else "rejected", "owner", note)

    # ---------------------------------------------------------- scanner
    def scan(self, today: date | None = None, equity: float = 100_000.0) -> dict:
        today = today or date.today()
        regime = self.regime_now(today)
        approved_pf = PaperPortfolio(self.store, "APPROVED", self.risk)
        open_risk = approved_pf.state().open_risk()
        if approved_pf.state().deposits > 0:
            equity = approved_pf.equity()
        ideas, experimental = [], []
        for v in self.reg.all_versions():
            if v["status"] not in ("approved", "probation"):
                continue
            spec = StrategySpec.from_json(v["spec"])
            for sym in spec.universe:
                try:
                    sig = evaluate_signal(spec, self.p, sym, today, regime)
                    if not sig["signal"]:
                        continue
                    exp = _pick_expiry(self.p.expirations(sym), today, spec.target_dte)
                    if exp is None:
                        continue
                    legs = build_live_legs(spec, self.p.chain(sym, exp), sig["close"])
                    if isinstance(legs, str):
                        continue
                    pos = Position([Leg(q.kind, n, q.ask if n > 0 else q.bid, q.strike, q.expiry, q.iv) for q, n in legs])  # type: ignore[arg-type]
                    warn = self.cal.warnings_for(sym, today, exp)
                    dec = self.risk.evaluate(pos, sym, SECTORS.get(sym, "other"), equity, open_risk, dte=(exp - today).days,
                                             spread_pcts=[q.spread_pct for q, _ in legs if q.spread_pct is not None],
                                             event_warnings=warn)
                    oos = next((e["metrics"] for e in reversed(self.reg.experiments_for(v["id"])) if e["kind"] == "oos"), {})
                    idea = {
                        "strategy_version": v["id"], "family": v["family"], "status": v["status"], "symbol": sym,
                        "underlying_price": sig["close"], "signal_day": str(sig["signal_day"]), "regime": regime,
                        "structure": spec.structure, "expiry": exp.isoformat(), "dte": (exp - today).days,
                        "legs": [{"contract": q.occ_symbol, "qty": n, "bid": q.bid, "ask": q.ask, "iv": q.iv,
                                  "delta": q.delta, "strike": q.strike, "kind": q.kind} for q, n in legs],
                        "net_premium": round(pos.net_premium, 2), "max_loss": round(pos.max_loss(), 2),
                        "max_profit": None if not math.isfinite(pos.max_profit()) else round(pos.max_profit(), 2),
                        "breakevens": pos.breakevens(), "risk": dec.as_dict(), "data_label": sig["data_label"],
                        "evidence": {k: oos.get(k) for k in ("trades", "expectancy_ror", "win_rate", "profit_factor",
                                                             "max_drawdown")} | {"evidence_type": "MODELED_ESTIMATE backtest"},
                        "why": explain(spec, sym, sig, regime, oos),
                    }
                    (ideas if v["status"] == "approved" else experimental).append(idea)
                except Exception:  # noqa: BLE001
                    continue
        return {"day": today.isoformat(), "regime": regime,
                "ideas": ideas or "NO QUALIFYING SETUPS",
                "experimental": experimental,
                "note": "Experimental = strategies still in paper probation. They are research, not approved ideas."}


def explain(spec: StrategySpec, sym: str, sig: dict, regime: list[str], oos: dict) -> str:
    """Why Explainer (Agent 14), deterministic version: built only from the
    rule text and recorded statistics, never invented."""
    rule = {"breakout": f"closed at a new {spec.params.get('lookback')}-day high above its {spec.params.get('trend_sma')}-day average",
            "pullback": f"RSI({spec.params.get('rsi_len')}) fell below {spec.params.get('rsi_max')} while above its {spec.params.get('trend_sma')}-day average",
            "breakdown": f"closed at a new {spec.params.get('lookback')}-day low below its {spec.params.get('trend_sma')}-day average",
            "rally_fade": f"RSI({spec.params.get('rsi_len')}) rose above {spec.params.get('rsi_min')} while below its {spec.params.get('trend_sma')}-day average",
            }.get(spec.signal, spec.signal)
    ev = (f"In out-of-sample testing on modeled option prices it made {oos.get('trades')} trades with "
          f"{oos.get('expectancy_ror')} average return on risk and a {oos.get('win_rate')} win rate. "
          "Those prices were estimates, so treat this as provisional." if oos else "No recorded evidence.")
    return (f"{sym} {rule} on {sig['signal_day']} (close {sig['close']:.2f}). Strategy '{spec.name}' "
            f"expresses this {spec.direction} view with a {spec.structure.replace('_', ' ')} about {spec.target_dte} days out, "
            f"exiting at {int(spec.exits.profit_take * 100)}% of max profit, a {int(spec.exits.stop_loss * 100)}% stop, "
            f"or after {spec.exits.max_hold_days} days. Market regime now: {', '.join(regime)}. {ev}")
