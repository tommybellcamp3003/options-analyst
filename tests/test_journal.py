"""Trading Journal: arithmetic, storage, Excel workbooks and API."""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from options_analyst.journal import Journal, JournalError
from options_analyst.journal import stats
from options_analyst.store import Store


@pytest.fixture
def jr(tmp_path, monkeypatch):
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    return Journal(Store(f"sqlite:///{tmp_path}/j.db"), out_dir=tmp_path / "journal", default_balance=10_000)


def T(**k):
    base = dict(ticker="NVDA", kind="call", strike=150, expiry="2027-01-15", entry_at="2026-12-01T10:00",
                entry_price=4.0, contracts=2)
    return base | k


# ---------------------------------------------------------------- arithmetic
def test_pnl_long_short_fees_and_held():
    t = {"side": "long", "entry_price": 4.0, "exit_price": 6.0, "contracts": 2, "fees": 2.6,
         "entry_at": datetime(2026, 12, 1, 10), "exit_at": datetime(2026, 12, 8, 22)}
    assert stats.pnl(t) == 397.4 and stats.pnl_pct(t) == 0.5 and stats.held_days(t) == 7.5
    assert stats.held_text(t) == "7.5 days"
    short = t | {"side": "short"}
    assert stats.pnl(short) == -402.6 and stats.pnl_pct(short) == -0.5
    assert stats.held_text(t | {"exit_at": datetime(2026, 12, 1, 13)}) == "3.0 hours"
    assert stats.pnl(t | {"exit_price": None}) is None


def test_drawdown_is_worst_drop_from_a_high():
    mk = lambda p, d: {"entry_price": 1.0, "exit_price": 1.0 + p / 100, "contracts": 1, "side": "long",
                       "entry_at": datetime(2026, 12, 1), "exit_at": datetime(2026, 12, d)}
    closed = [mk(500, 2), mk(-300, 3), mk(-400, 4), mk(200, 5), mk(1000, 6), mk(-100, 7)]
    dd = stats.drawdown(10_000, closed)
    assert dd["high"] == 10_500 and dd["low"] == 9_800 and dd["drop"] == 700
    assert dd["drop_pct"] == round(700 / 10_500, 4)


def test_rule_cost_defaults_to_the_loss_and_splits_between_rules():
    base = {"entry_price": 3.0, "contracts": 1, "side": "long", "entry_at": datetime(2026, 12, 1),
            "exit_at": datetime(2026, 12, 2)}
    loser = base | {"exit_price": 1.0, "rules_broken": ["Moved stop", "Sized too big"]}
    winner = base | {"exit_price": 4.0, "rules_broken": ["Chased entry"]}
    override = base | {"exit_price": 4.0, "rules_broken": ["Held through earnings"], "rule_cost": 50}
    assert stats.rule_cost(loser) == 200 and stats.rule_cost(winner) == 0 and stats.rule_cost(override) == 50
    rt = {r["rule"]: r for r in stats.rule_table([loser, winner, override])}
    assert rt["Moved stop"]["cost"] == 100 and rt["Sized too big"]["cost"] == 100 and rt["Chased entry"]["times"] == 1


def test_weekly_periods_chain_balances_and_rank_setups():
    mk = lambda p, d, setup, grade: {"entry_price": 1.0, "exit_price": 1.0 + p / 100, "contracts": 1, "side": "long",
                                     "entry_at": datetime(2026, 11, 30), "exit_at": datetime(2026, 12, d),
                                     "setup_type": setup, "app_grade": grade}
    trades = [mk(300, 1, "Breakout", "A"), mk(-100, 2, "Rally fade", "C"), mk(200, 9, "Breakout", "B")]
    weeks = stats.by_period(10_000, trades, stats.week_key)
    assert [w["period"] for w in weeks] == ["2026-11-30", "2026-12-07"]
    assert weeks[0]["ending_balance"] == 10_200 and weeks[1]["starting_balance"] == 10_200
    assert weeks[0]["win_rate"] == 0.5 and weeks[0]["win_loss_ratio"] == 3.0
    s = stats.period_stats(10_000, stats.closed_sorted(trades))
    assert s["best_setup"] == "Breakout" and s["worst_setup"] == "Rally fade"
    assert s["setups"][0]["avg_grade"] in ("A-", "B+")


# ------------------------------------------------------------------- storage
def test_add_close_and_validate(jr):
    t = jr.add_trade(T(iv_entry=38, delta_entry=45, kind="C", setup_type="Breakout", app_grade="b+"))
    assert t["pod"] == "Main" and t["kind"] == "call" and t["iv_entry"] == 0.38 and t["delta_entry"] == 0.45
    assert t["status"] == "open" and t["app_grade"] == "B+" and t["greeks_source"] == "entered"
    c = jr.close_trade(t["id"], 6.0, "2026-12-08T15:00", followed_plan="y", rules_broken="Moved stop; ")
    assert c["pnl"] == 400 and c["followed_plan"] is True and c["rules_broken"] == ["Moved stop"]
    with pytest.raises(JournalError):
        jr.add_trade(T(contracts=0))
    with pytest.raises(JournalError):
        jr.add_trade(T(exit_price=5.0))  # exit price without exit date
    with pytest.raises(JournalError):
        jr.add_trade(T(exit_price=5.0, exit_at="2026-11-01"))  # exit before entry
    with pytest.raises(JournalError):
        jr.add_trade({k: v for k, v in T().items() if k != "ticker"})
    with pytest.raises(JournalError):
        jr.set_pod("../etc", 100)


def test_greeks_read_from_chain_only_for_trades_entered_today(jr):
    from options_analyst.data.providers import FixtureProvider

    p = FixtureProvider()
    exp = p.expirations("SPY")[2]
    q = next(o for o in p.chain("SPY", exp) if o.kind == "put" and o.delta is not None and o.iv is not None)
    jr.provider = p
    today = jr.add_trade(T(ticker="SPY", kind="put", strike=q.strike, expiry=exp.isoformat(),
                           entry_at=datetime.now().isoformat(timespec="minutes")))
    assert today["delta_entry"] == round(q.delta, 4) and today["greeks_source"].startswith("chain")
    old = jr.add_trade(T(ticker="SPY", kind="put", strike=q.strike, expiry=exp.isoformat(), entry_at="2026-01-05"))
    assert old["delta_entry"] is None and old["greeks_source"] is None


def test_pods_and_master_workbooks(jr):
    jr.set_pod("Swing", 25_000, "2-8 week swings")
    a = jr.add_trade(T(pod="Swing", setup_type="Breakout", app_grade="A"))
    jr.close_trade(a["id"], 6.0, "2026-12-08T15:00", followed_plan=True)
    b = jr.add_trade(T(pod="Swing", ticker="AAPL", kind="put", strike=200, entry_price=3.0, contracts=3,
                       setup_type="Rally fade", rules_broken=["Sized too big"]))
    jr.close_trade(b["id"], 1.0, "2026-12-09T10:00", followed_plan=False)
    jr.add_trade(T(pod="Earnings Plays", ticker="TSLA", strike=400, entry_price=10, contracts=1,
                   entry_at="2026-12-08T09:45", exit_at="2026-12-08T14:00", exit_price=13, fees=1.3))
    jr.add_trade(T(ticker="SPY", kind="put", strike=600))  # open, in Main
    out = jr.export()
    assert not out["errors"] and set(out["files"]) == {"Swing", "Earnings Plays", "Main", "MASTER"}

    s = jr.summary(None)
    assert s["starting_balance"] == 45_000 and s["all_time"]["total_pnl"] == round(400 - 600 + 298.7, 2)
    assert s["open_trades"] == 1 and s["all_time"]["rules_cost"] == 600
    assert {p["pod"]: p["balance"] for p in s["pods"]} == {"Swing": 24_800, "Earnings Plays": 10_298.7, "Main": 10_000}

    wb = load_workbook(jr.master_path())
    assert wb.sheetnames == ["Summary", "Daily P&L", "Trade Log", "Weekly", "Monthly", "Setups", "Rules Broken"]
    log = wb["Trade Log"]
    head = [c.value for c in log[1]]
    for col in ("Pod", "Date", "Ticker", "Call / Put", "Strike", "Expiration", "Entry price", "Exit price",
                "# Contracts", "P/L $", "P/L %", "Delta at entry", "IV at entry", "Planned stop", "Planned target",
                "Setup type", "App grade", "Time held", "Rules broken", "Cost of broken rules $"):
        assert col in head, col
    assert sum(1 for r in log.iter_rows(min_row=2, max_col=1, values_only=True) if r[0] in
               ("Swing", "Earnings Plays", "Main")) == 4
    daily = wb["Daily P&L"]
    dhead = [c.value for c in daily[1]]
    assert "Swing P/L $" in dhead and "Earnings Plays P/L $" in dhead and dhead[-1] == "Running balance $"
    rows = [r for r in daily.iter_rows(min_row=2, values_only=True) if r[0]]
    assert rows[0][0].date() == date(2026, 12, 8) and rows[0][-2] == round(400 + 298.7, 2)
    assert rows[-1][-1] == round(45_000 + 400 - 600 + 298.7, 2)
    weekly = wb["Weekly"]
    assert weekly["A2"].value == "Week of 2026-12-07" and weekly["F2"].value == round(400 - 600 + 298.7, 2)
    monthly = wb["Monthly"]
    assert monthly["A2"].value == "December 2026"
    rules = [r for r in wb["Rules Broken"].iter_rows(min_row=2, values_only=True) if r[0] == "All time"]
    assert rules == [("All time", None, "Sized too big", 1, 600)]

    pod = load_workbook(jr.pod_path("Earnings Plays"))
    assert pod.sheetnames == ["Summary", "Trade Log", "Daily", "Weekly", "Monthly", "Setups", "Rules Broken"]
    assert jr.pod_path("Earnings Plays").name == "Earnings_Plays.xlsx"
    assert pod["Trade Log"]["M2"].value == 298.7  # P/L $ column


def test_edit_and_delete_rebuild_files(jr):
    t = jr.add_trade(T(exit_at="2026-12-03", exit_price=5.0))
    assert jr.summary("Main")["all_time"]["total_pnl"] == 200
    jr.update_trade(t["id"], {"exit_price": 3.0})
    assert jr.summary("main")["all_time"]["total_pnl"] == -200
    with pytest.raises(JournalError):
        jr.update_trade(t["id"], {"ticker": None})
    jr.delete_trade(t["id"])
    assert jr.trades() == []
    assert load_workbook(jr.master_path())["Trade Log"]["A2"].value != t["id"]


# ----------------------------------------------------------------------- API
@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OA_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    monkeypatch.setenv("OA_JOURNAL_DIR", str(tmp_path / "journal"))
    monkeypatch.setenv("OA_DATA_PROVIDER", "fixture")
    monkeypatch.delenv("TRADIER_SANDBOX_TOKEN", raising=False)
    from options_analyst import api
    api.ctx.cache_clear()
    api.journal.cache_clear()
    yield TestClient(api.app)
    api.ctx.cache_clear()
    api.journal.cache_clear()


def test_api_journal_flow(client, tmp_path):
    assert client.post("/api/journal/pods", json={"name": "Swing", "starting_balance": 20000}).status_code == 200
    r = client.post("/api/journal/trades", json=T(pod="Swing", planned_stop=2.5, planned_target=8, setup_type="Breakout"))
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    assert client.post("/api/journal/trades", json=T(contracts=-1)).status_code == 422
    c = client.post(f"/api/journal/trades/{tid}/close", json={"exit_price": 5.5, "exit_at": "2026-12-04T11:00",
                                                              "followed_plan": True})
    assert c.status_code == 200 and c.json()["pnl"] == 300
    assert client.post("/api/journal/trades/999/close", json={"exit_price": 1}).status_code == 404
    s = client.get("/api/journal/summary?pod=Swing").json()
    assert s["current_balance"] == 20300 and s["weekly"][0]["period"] == "2026-11-30"
    assert client.get("/api/journal/summary?pod=Nope").status_code == 404
    assert client.post(f"/api/journal/trades/{tid}/edit", json={"app_grade": "a"}).json()["app_grade"] == "A"
    x = client.get("/api/journal/excel/master")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert client.get("/api/journal/excel/pod/Swing").status_code == 200
    assert client.get("/api/journal/excel/pod/Nope").status_code == 404
    assert (tmp_path / "journal" / "pods" / "Swing.xlsx").exists()
    assert client.post(f"/api/journal/trades/{tid}/delete").json() == {"ok": True}
    assert client.get("/api/journal/trades").json() == []


def test_review_fixes(jr):
    jr.set_pod("Income Q1", 5000)
    with pytest.raises(JournalError):
        jr.set_pod("income_q1", 5000)  # would share Income_Q1.xlsx
    assert jr.add_trade(T(iv_entry=5))["iv_entry"] == 0.05
    assert jr.add_trade(T(iv_entry=0.45))["iv_entry"] == 0.45
    t = jr.add_trade(T(side="short"))
    with pytest.raises(JournalError):
        jr.update_trade(t["id"], {"side": ""})
    assert jr.trade(t["id"])["side"] == "short"
    base = {"entry_at": datetime(2026, 12, 1, 10), "exit_price": 1.0}
    assert stats.held_text(base | {"exit_at": datetime(2026, 12, 1, 10, 59, 50)}) == "1.0 hours"
    assert stats.held_text(base | {"exit_at": datetime(2026, 12, 1, 10, 30)}) == "30 min"
    c = jr.add_trade(T(exit_at="2026-12-02", exit_price=5.0, rules_broken=["Chased entry"]))
    jr.export()
    log = load_workbook(jr.pod_path("Main"))["Trade Log"]
    col = [x.value for x in log[1]].index("Cost of broken rules $") + 1
    row = next(r for r in range(2, log.max_row + 1) if log.cell(row=r, column=1).value == c["id"])
    assert log.cell(row=row, column=col).value == 0


def test_iv_percent_from_dashboard_is_exact(jr, client):
    r = client.post("/api/journal/trades", json=T(iv_entry_pct=300))
    assert r.status_code == 200 and r.json()["iv_entry"] == 3.0
    assert client.post("/api/journal/trades", json=T(iv_entry_pct=2)).json()["iv_entry"] == 0.02
    assert jr.add_trade(T(iv_entry_pct=32))["iv_entry"] == 0.32
