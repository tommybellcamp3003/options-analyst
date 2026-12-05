"""Risk Manager, paper accounting, data quality, events and regime tests.
All market data here is SYNTHETIC test fixture data."""
from datetime import date, datetime, timedelta, timezone

import pytest

from options_analyst.data.models import Bar, OptionQuote, PriceHistory, Provenance, Quote
from options_analyst.data.providers import FixtureProvider
from options_analyst.data.quality import check_history, check_option, check_quote
from options_analyst.engine import Leg, Position
from options_analyst.events import Event, EventCalendar, load_events, monthly_opex
from options_analyst.ingest import ingest
from options_analyst.paper import FillError, PaperPortfolio, RiskVeto
from options_analyst.regime import detect_regime
from options_analyst.risk import OpenRisk, RiskLimits, RiskManager, has_naked_short
from options_analyst.store import Store

TODAY = date(2026, 12, 4)
EXP = TODAY + timedelta(days=42)
NOW = datetime(2026, 12, 4, 21, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _audit(tmp_path, monkeypatch):
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "audit.jsonl"))


@pytest.fixture
def store():
    return Store("sqlite:///:memory:")


def prov():
    return Provenance(source="test", label="SYNTHETIC_FIXTURE", as_of=NOW)


def oq(kind, K, bid, ask, exp=EXP, oi=1000, iv=0.2, sym="SPY"):
    return OptionQuote(occ_symbol=f"{sym}{kind}{K}{exp}", underlying=sym, kind=kind, strike=K, expiry=exp,
                       bid=bid, ask=ask, open_interest=oi, iv=iv, provenance=prov())


# ---------------- Risk Manager ----------------
def spread(debit=3.0):
    return Position([Leg("call", 1, debit + 2, 100, EXP), Leg("call", -1, 2.0, 105, EXP)])


def test_risk_approves_small_defined_risk():
    d = RiskManager().evaluate(spread(), "SPY", "index", 100_000, [], dte=42)
    assert d.approved and d.max_loss == pytest.approx(300)


def test_risk_vetoes_above_absolute_cap():
    d = RiskManager().evaluate(spread(), "SPY", "index", 10_000, [], dte=42)  # 3% of equity
    assert not d.approved and any("absolute cap" in r for r in d.reasons)


def test_risk_warns_between_normal_and_cap():
    d = RiskManager().evaluate(spread(), "SPY", "index", 20_000, [], dte=42)  # 1.5%
    assert d.approved and any("above the normal" in w for w in d.warnings)


def test_risk_vetoes_naked_short():
    naked = Position([Leg("put", -1, 3.0, 100, EXP)])
    assert has_naked_short(naked)
    d = RiskManager().evaluate(naked, "SPY", "index", 1_000_000, [], dte=42)
    assert not d.approved and "Undefined-risk" in d.reasons[0]


def test_covered_vertical_is_not_naked():
    assert not has_naked_short(spread())


def test_risk_aggregate_ticker_sector_limits():
    rm = RiskManager()
    eq = 100_000
    d = rm.evaluate(spread(), "AAPL", "tech", eq, [OpenRisk("AAPL", "tech", 1_800)], dte=42)
    assert not d.approved and any("AAPL risk" in r for r in d.reasons)
    d = rm.evaluate(spread(), "MSFT", "tech", eq, [OpenRisk("AAPL", "tech", 1_500), OpenRisk("NVDA", "tech", 1_300)], dte=42)
    assert any("Sector" in r for r in d.reasons)
    many = [OpenRisk(f"T{i}", f"s{i}", 950) for i in range(5)]
    d = rm.evaluate(spread(), "XYZ", "other", eq, many, dte=42)
    assert any("Aggregate" in r for r in d.reasons)


def test_risk_dte_and_liquidity():
    d = RiskManager().evaluate(spread(), "SPY", "index", 100_000, [], dte=5, spread_pcts=[0.4])
    assert not d.approved and len(d.reasons) == 2


def test_limits_are_configurable():
    strict = RiskManager(RiskLimits(absolute_risk_per_idea=0.002))
    assert not strict.evaluate(spread(), "SPY", "index", 100_000, [], dte=42).approved


# ---------------- Paper accounting ----------------
def test_paper_fills_at_bid_ask_with_fees(store):
    pf = PaperPortfolio(store, "LABORATORY")
    pf.deposit(100_000)
    long_c, short_c = oq("call", 100, 4.9, 5.1), oq("call", 105, 1.9, 2.1)
    pid, dec = pf.open([(long_c, 1), (short_c, -1)], "index", TODAY)
    # buy at ask+0.01 = 5.11, sell at bid-0.01 = 1.89 -> debit 3.22 * 100 = 322, fees 1.30
    st = pf.state()
    assert st.cash == pytest.approx(100_000 - 322 - 1.30)
    assert dec.max_loss == pytest.approx(322)
    # close: sell long at bid 5.99, buy short at ask 3.01 -> credit (5.99-3.01)*100 = 298
    pf.close(pid, {long_c.occ_symbol: oq("call", 100, 6.0, 6.2), short_c.occ_symbol: oq("call", 105, 2.8, 3.0)})
    st = pf.state()
    assert not st.holdings
    assert st.cash == pytest.approx(100_000 - 322 - 1.30 + 298 - 1.30)
    assert st.realized_pnl == pytest.approx(298 - 322 - 2.60)


def test_portfolios_are_independent(store):
    a, b = PaperPortfolio(store, "LABORATORY"), PaperPortfolio(store, "APPROVED")
    a.deposit(50_000)
    assert b.state().cash == 0
    with pytest.raises(RiskVeto):  # an unfunded portfolio cannot borrow from another
        b.open([(oq("call", 100, 4.9, 5.1), 1)], "index", TODAY)


def test_paper_veto_records_nothing(store):
    pf = PaperPortfolio(store, "LABORATORY")
    pf.deposit(10_000)
    with pytest.raises(RiskVeto):
        pf.open([(oq("put", 100, 2.9, 3.1), -1)], "index", TODAY)
    assert len(store.transactions("LABORATORY")) == 1  # only the deposit


def test_missing_quote_cannot_fill(store):
    pf = PaperPortfolio(store, "LABORATORY")
    pf.deposit(100_000)
    with pytest.raises(FillError):
        pf.open([(oq("call", 100, None, None), 1)], "index", TODAY)


def test_expiry_settlement_never_leaves_contract_open(store):
    pf = PaperPortfolio(store, "PROBATION")
    pf.deposit(100_000)
    pid, _ = pf.open([(oq("call", 100, 4.9, 5.1), 1), (oq("call", 105, 1.9, 2.1), -1)], "index", TODAY)
    after = EXP + timedelta(days=1)
    assert pf.settle_expired(after, {}) == []          # missing close -> not settled, reported
    assert len(pf.settle_expired(after, {"SPY": 103.0})) == 2
    st = pf.state()
    assert not st.holdings
    # intrinsic: long 3.00, short 0 -> +300 back
    assert st.cash == pytest.approx(100_000 - 322 - 1.30 + 300)


# ---------------- Data quality ----------------
def test_quote_checks():
    q = Quote(symbol="X", last=10, bid=10.2, ask=10.1, provenance=prov())
    assert not check_quote(q, now=NOW).ok
    fut = Quote(symbol="X", last=10, bid=9.9, ask=10.1,
                provenance=Provenance(source="t", label="DELAYED", as_of=NOW + timedelta(hours=2)))
    assert "FUTURE_TIMESTAMP" in [i.code for i in check_quote(fut, now=NOW).issues]


def test_option_checks():
    assert check_option(oq("call", 100, 4.9, 5.1), TODAY, now=NOW).ok
    expired = oq("call", 100, 4.9, 5.1, exp=TODAY - timedelta(days=1))
    assert not check_option(expired, TODAY, now=NOW).ok
    wide = check_option(oq("call", 100, 1.0, 2.0), TODAY, now=NOW)
    assert "WIDE_SPREAD" in [i.code for i in wide.issues]
    assert not check_option(oq("call", 100, 4.9, 5.1, iv=9.0), TODAY, now=NOW).ok


def test_history_checks():
    b = lambda d, c: Bar(day=d, open=c, high=c + 1, low=c - 1, close=c)  # noqa: E731
    h = PriceHistory(symbol="X", bars=[b(TODAY, 10), b(TODAY, 10)], provenance=prov())
    assert "DUPLICATE_BAR" in [i.code for i in check_history(h).issues]
    bad = PriceHistory(symbol="X", bars=[Bar(day=TODAY, open=10, high=9, low=8, close=10)], provenance=prov())
    assert not check_history(bad).ok


# ---------------- Events ----------------
def test_event_window_and_unknown_earnings():
    cal = EventCalendar([Event(TODAY + timedelta(days=5), "FOMC", "*", "CONFIRMED", "test")])
    w = cal.warnings_for("AAPL", TODAY, TODAY + timedelta(days=30))
    assert any("FOMC" in x for x in w) and any("UNKNOWN" in x for x in w)
    assert cal.warnings_for("SPY", TODAY + timedelta(days=10), TODAY + timedelta(days=30)) == []


def test_seed_events_load_with_sources():
    ev = load_events()
    assert ev and all(e.source.startswith("https://") for e in ev)


def test_monthly_opex_third_friday():
    assert monthly_opex(2026, 12) == date(2026, 12, 18)


# ---------------- Regime ----------------
def test_regime_uncertain_without_data():
    assert detect_regime([100.0] * 50).labels == ["UNCERTAIN"]


def test_regime_bull_trend():
    closes = [100 * 1.001**i for i in range(300)]
    assert "BULLISH_TRENDING" in detect_regime(closes).labels


def test_regime_bear_fear():
    import math
    closes = [100 * 1.0005**i for i in range(260)] + [113 * math.exp(-0.01 * i + 0.03 * (-1) ** i) for i in range(30)]
    labels = detect_regime(closes).labels
    assert "BEARISH_TRENDING" in labels and "HIGH_FEAR" in labels


# ---------------- Ingestion ----------------
def test_ingest_fixture_records_snapshots(store):
    res = ingest(FixtureProvider(today=TODAY), store, ["SPY", "AAPL"], today=TODAY)
    assert all(not r["errors"] for r in res)
    snaps = store.latest_snapshots()
    assert len(snaps) == 6 and all(s["label"] == "SYNTHETIC_FIXTURE" for s in snaps)


def test_fixture_is_deterministic():
    a = FixtureProvider(today=TODAY).history("SPY", TODAY - timedelta(days=30), TODAY)
    b = FixtureProvider(today=TODAY).history("SPY", TODAY - timedelta(days=60), TODAY)
    assert a.bars[-1].close == b.bars[-1].close
