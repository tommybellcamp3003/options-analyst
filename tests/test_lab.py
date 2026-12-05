"""Strategy Lab tests: no look-ahead, unbiased simulator, statistics,
registry integrity rules, recorder, probation/approval and scanner.
All price data here is SYNTHETIC."""
import math
import random
import statistics as st
from dataclasses import replace
from datetime import date, timedelta

import pytest

from options_analyst.data.providers import FixtureProvider
from options_analyst.lab.backtest import RegimeSeries, SeriesData, run_backtest
from options_analyst.lab.live import LiveDesk, build_live_legs
from options_analyst.lab.metrics import summarize
from options_analyst.lab.modeled import ModelAssumptions, ModeledChain, monthly_expiry_near
from options_analyst.lab.pipeline import Lab, LabConfig, load_universe
from options_analyst.lab.registry import DuplicateStrategy, PermissionDenied, Registry
from options_analyst.lab.skeptic import block_bootstrap_mean, deflated_sharpe, pbo_cscv
from options_analyst.lab.strategies import StrategySpec, grid_points, inventor_library, rsi_at
from options_analyst.recorder import load_recorded, record_chains
from options_analyst.store import Store

TODAY = date(2026, 12, 4)
FREE = ModelAssumptions(iv_hv_ratio=1.0, skew=0.0, half_spread_pct=0, min_half_spread=0, etf_half_spread_pct=0,
                        etf_min_half_spread=0, fee_per_contract=0, rate=0.0)


@pytest.fixture(autouse=True)
def _audit(tmp_path, monkeypatch):
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "audit.jsonl"))


def walk(seed, vol=0.25, start=date(2015, 1, 2), end=date(2023, 12, 29), label="SYNTHETIC_FIXTURE", sym=None):
    rng = random.Random(seed)
    p, days, closes, d = 100.0, [], [], start
    while d <= end:
        if d.weekday() < 5:
            p *= math.exp(rng.gauss(-0.5 * vol**2 / 252, vol / math.sqrt(252)))
            days.append(d)
            closes.append(p)
        d += timedelta(days=1)
    return SeriesData(sym or f"S{seed}", days, closes, label)


def spec_for(data, i=0, **kw):
    return replace(inventor_library()[i], universe=tuple(data), **kw)


# ---------------------------------------------------------------- data/model
def test_modeled_quote_is_point_in_time():
    s = walk(1)
    i = 1000
    a = ModeledChain(s.days, s.closes).quote(i, "call", 100, s.days[i] + timedelta(days=40))
    future_changed = s.closes[: i + 1] + [x * 3 for x in s.closes[i + 1:]]
    b = ModeledChain(s.days, future_changed).quote(i, "call", 100, s.days[i] + timedelta(days=40))
    assert a == b


def test_modeled_iv_missing_without_history():
    s = walk(2)
    assert ModeledChain(s.days, s.closes).quote(10, "call", 100, s.days[10] + timedelta(days=30)) is None


def test_monthly_expiry_is_third_friday():
    e = monthly_expiry_near(date(2026, 12, 4), 45)
    assert e.weekday() == 4 and 15 <= e.day <= 21


def test_rsi_bounds():
    c = [100 + i for i in range(10)]
    assert rsi_at(c, 9, 3) == 100.0


# ---------------------------------------------------------------- backtester
def test_backtest_has_no_lookahead():
    data = {f"S{k}": walk(k) for k in range(3)}
    spec = spec_for(data)
    cut = date(2020, 6, 30)
    a = run_backtest(spec, data, date(2018, 1, 1), cut, FREE, RegimeSeries(None))
    shocked = {k: SeriesData(v.symbol, v.days, [c if d <= cut else c * 5 for d, c in zip(v.days, v.closes)], v.label)
               for k, v in data.items()}
    b = run_backtest(spec, shocked, date(2018, 1, 1), cut, FREE, RegimeSeries(None))
    assert [t.pnl for t in a.trades] == [t.pnl for t in b.trades] and a.trades
    assert all(t.exit_day <= cut for t in a.trades)


def test_simulator_is_unbiased_on_random_walk_without_costs():
    """With fair option prices and no costs, no rule should make money on a
    random walk. A large positive mean would reveal look-ahead or a pricing bug."""
    data = {f"S{k}": walk(k) for k in range(6)}
    for i in (0, 1):
        res = run_backtest(spec_for(data, i), data, date(2017, 1, 1), date(2023, 6, 30), FREE, RegimeSeries(None))
        r = [t.ret_on_risk for t in res.trades]
        se = st.stdev(r) / math.sqrt(len(r))
        assert len(r) > 50
        assert abs(st.fmean(r)) < 3 * se + 0.02


def test_costs_make_results_worse():
    data = {f"S{k}": walk(k) for k in range(3)}
    spec = spec_for(data)
    free = run_backtest(spec, data, date(2018, 1, 1), date(2022, 12, 31), FREE, RegimeSeries(None))
    with_costs = ModelAssumptions(iv_hv_ratio=1.0, skew=0, rate=0.0)  # default spreads and fees
    costly = run_backtest(spec, data, date(2018, 1, 1), date(2022, 12, 31), with_costs, RegimeSeries(None))
    assert st.fmean(t.ret_on_risk for t in costly.trades) < st.fmean(t.ret_on_risk for t in free.trades)


def test_fills_never_midpoint():
    s = walk(3)
    q = ModeledChain(s.days, s.closes).quote(900, "call", round(s.closes[900]), s.days[900] + timedelta(days=40))
    assert q.bid < q.mid < q.ask


# ---------------------------------------------------------------- statistics
def test_dsr_penalizes_many_trials():
    rng = random.Random(1)
    r = [rng.gauss(0.05, 0.5) for _ in range(200)]
    one, many = deflated_sharpe(r, 1)["dsr"], deflated_sharpe(r, 500)["dsr"]
    assert many < one


def test_pbo_on_pure_noise_is_high():
    rng = random.Random(3)
    m = [[rng.gauss(0, 1) for _ in range(8)] for _ in range(20)]
    assert pbo_cscv(m)["pbo"] > 0.3


def test_pbo_on_real_skill_is_low():
    m = [[(0.5 if v == 0 else 0.0) + 0.01 * b for b in range(8)] for v in range(10)]
    assert pbo_cscv(m)["pbo"] == 0.0


def test_bootstrap_detects_positive_mean():
    assert block_bootstrap_mean([1.0, 0.5, 0.8, 1.2, 0.9, 0.7] * 5)["p_mean_le_0"] == 0.0


def test_grid_points():
    assert len(grid_points({"a": [1, 2], "b": [3, 4, 5]})) == 6


# ---------------------------------------------------------------- registry
@pytest.fixture
def reg():
    return Registry(Store("sqlite:///:memory:"))


def test_renamed_failure_is_refused(reg):
    s = inventor_library()[0]
    vid = reg.register(s)
    reg.transition(vid, "development", "backtester", "t")
    reg.transition(vid, "rejected", "skeptic", "t")
    renamed = replace(s, family="SHINY-NEW-IDEA", name="Totally new", hypothesis="different words")
    with pytest.raises(DuplicateStrategy):
        reg.register(renamed)
    assert any(e["event"] == "duplicate_of_rejected_refused" for e in reg.ledger())


def test_roles_and_state_machine(reg):
    vid = reg.register(inventor_library()[1])
    with pytest.raises(PermissionDenied):
        reg.register(inventor_library()[2], actor="backtester")
    with pytest.raises(PermissionDenied):
        reg.transition(vid, "approved", "owner", "skip the pipeline")
    reg.transition(vid, "development", "backtester", "t")
    with pytest.raises(PermissionDenied):
        reg.transition(vid, "validation", "inventor", "inventor cannot validate")


def test_synthetic_evidence_cannot_leave_development(reg):
    vid = reg.register(inventor_library()[0])
    reg.transition(vid, "development", "backtester", "t")
    reg.record_experiment(vid, "oos", "SYNTHETIC_FIXTURE|MODELED_ESTIMATE", (date(2023, 1, 1), date(2024, 6, 30)), {}, {})
    with pytest.raises(PermissionDenied):
        reg.transition(vid, "validation", "skeptic", "t")


def test_holdout_once_and_owner_only(reg):
    with pytest.raises(PermissionDenied):
        reg.open_holdout("FAM", "cio")
    reg.open_holdout("FAM", "owner")
    with pytest.raises(PermissionDenied):
        reg.open_holdout("FAM", "owner")
    with pytest.raises(PermissionDenied):
        reg.record_experiment(1, "holdout", "X", (1, 2), {}, {}, actor="refiner")


def _to_probation(reg, spec):
    vid = reg.register(spec)
    reg.transition(vid, "development", "backtester", "t")
    reg.record_experiment(vid, "oos", "HISTORICAL|MODELED_ESTIMATE", (date(2023, 1, 1), date(2024, 6, 30)), spec.params,
                          {"trades": 30, "expectancy_ror": 0.1})
    for to in ("validation", "final_pending", "probation"):
        reg.transition(vid, to, "skeptic", "t")
    return vid


def test_approval_requires_probation_evidence_and_owner(reg):
    vid = _to_probation(reg, inventor_library()[0])
    with pytest.raises(PermissionDenied):
        reg.transition(vid, "awaiting_approval", "cio", "too early", {"probation": {"meets_minimum": False}})
    reg.transition(vid, "awaiting_approval", "cio", "ok", {"probation": {"meets_minimum": True}})
    with pytest.raises(PermissionDenied):
        reg.transition(vid, "approved", "cio", "CIO cannot approve")
    reg.transition(vid, "approved", "owner", "looks good")
    assert reg.winners_losers()["winners"][0]["id"] == vid


# ---------------------------------------------------------------- pipeline
def test_lab_pipeline_on_synthetic_data_never_promotes(tmp_path):
    from options_analyst.data.history import HistoryCache

    cfg = LabConfig(random_runs=3, wf_years=(2021, 2022))
    data, _ = load_universe(["SPY", "AAPL"], [FixtureProvider(today=TODAY)], HistoryCache(tmp_path), cfg)
    reg = Registry(Store("sqlite:///:memory:"))
    lab = Lab(reg, data, cfg)
    spec = replace(inventor_library()[0], universe=("SPY", "AAPL"), param_grid={"lookback": [20, 50]})
    out = lab.run_hypothesis(spec)
    assert out["status"] in ("rejected", "development")
    assert all(v["status"] in ("rejected", "development") for v in reg.all_versions())
    assert reg.count_trials(spec.family) >= 2
    assert any(e["kind"] == "walk_forward" for e in reg.experiments_for(1))
    with pytest.raises(DuplicateStrategy):
        reg.register(spec)


# ---------------------------------------------------------------- recorder & live
def test_recorder_writes_immutable_files(tmp_path):
    p = FixtureProvider(today=date.today())
    a = record_chains(p, ["SPY"], root=tmp_path)
    b = record_chains(p, ["SPY"], root=tmp_path)
    assert a[0]["contracts"] > 0 and a[0]["file"] != b[0]["file"]
    header, rows = load_recorded("SPY", date.today(), tmp_path)
    assert header["label"] == "SYNTHETIC_FIXTURE" and rows[0]["type"] == "option"


def test_build_live_legs_credit_and_debit():
    p = FixtureProvider(today=date.today())
    exp = p.expirations("AAPL")[5]
    chain = p.chain("AAPL", exp)
    S = p.quote("AAPL").last
    debit = build_live_legs(inventor_library()[0], chain, S)
    credit = build_live_legs(inventor_library()[1], chain, S)
    assert [n for _, n in debit] == [1, -1] and debit[1][0].strike > debit[0][0].strike
    assert [n for _, n in credit] == [-1, 1] and credit[1][0].strike < credit[0][0].strike


def test_probation_refuses_synthetic_and_scanner_reports_none(reg):
    store = reg.store
    vid = _to_probation(reg, replace(inventor_library()[2], universe=("SPY", "AAPL", "MSFT", "NVDA"),
                                     params={"rsi_len": 2, "rsi_max": 101, "trend_sma": 20}))  # fires almost always
    desk = LiveDesk(reg, FixtureProvider(today=date.today()), store)
    rep = desk.run_probation()
    assert rep["opened"] == [] and any("synthetic" in s for s in rep["skipped"])
    sc = desk.scan()
    assert sc["ideas"] == "NO QUALIFYING SETUPS"  # probation strategies are only 'experimental'
    assert all(i["status"] == "probation" for i in sc["experimental"])
    assert desk.probation_evidence(vid)["meets_minimum"] is False
