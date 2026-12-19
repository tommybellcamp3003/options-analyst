"""FastAPI backend for the Phase 1 dashboard. Every route is read-only with
respect to the outside world; the only writes are to the local paper
ledger, audit log and snapshot store."""
from __future__ import annotations

import math
import time
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .audit import audit, read_audit
from .config import SECTORS, load_settings, make_provider
from .data.quality import check_quote
from .engine.payoff import Leg, Position
from .engine.stats import expected_move, historical_vol, size_by_risk, sma
from .events import EventCalendar
from .data.macro import apply_live_rate, live_allowed, vix_term_structure
from .ingest import ingest
from .paper import CATEGORIES, FillError, PaperPortfolio, RiskVeto
from .regime import detect_regime
from .risk import RiskManager
from .safety import ALLOWED
from .store import Store
from .lab.registry import PermissionDenied, Registry

WEB = Path(__file__).resolve().parent / "web"
app = FastAPI(title="Options Analyst (AXIOM V3) - research and paper trading only")


@lru_cache
def ctx():
    s = apply_live_rate(load_settings())
    store = Store()
    return {"settings": s, "provider": make_provider(s), "store": store, "registry": Registry(store), "calendar": EventCalendar.for_settings(s), "calendar_at": time.time(),
            "risk": RiskManager()}


def _f(x: float) -> float | None:
    return None if x is None or not math.isfinite(x) else round(x, 4)


# ------------------------------------------------------------------ status
def _fresh_settings():
    """Settings with the risk-free rate refreshed (Treasury file is re-downloaded
    at most every 12 hours; otherwise this is a cheap disk read)."""
    c = ctx()
    s = apply_live_rate(c["settings"])
    for attr in ("rate", "r"):
        if hasattr(c["provider"], attr):
            setattr(c["provider"], attr, s.risk_free_rate)
    return s


def _calendar():
    """Event calendar, rebuilt every 12 hours so earnings dates stay current."""
    c = ctx()
    if time.time() - c.get("calendar_at", 0) > 12 * 3600:
        c["calendar"], c["calendar_at"] = EventCalendar.for_settings(c["settings"]), time.time()
    return c["calendar"]


def _vix_term(s) -> dict:
    if not live_allowed(s.data_mode):
        return {"available": False, "note": "Not loaded in synthetic demo mode"}
    try:
        return vix_term_structure()
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "note": f"DATA UNAVAILABLE: {exc}"}


@app.get("/api/status")
def status():
    s = _fresh_settings()
    return {"phase": 3, "data_mode": s.data_mode, "universe": s.universe, "risk_free_rate": s.risk_free_rate,
            "rate_source": s.rate_source,
            "real_money_execution": "DISABLED (no order code exists; network guard blocks order endpoints)",
            "allowed_hosts": {h: list(p) for h, p in ALLOWED.items()},
            "risk_limits": ctx()["risk"].limits.__dict__,
            "phase_note": "Phase 3 Market Intelligence active (news, flow, sentiment, briefings: descriptive only). Strategy Lab backtests use MODELED option prices until recorded chains accumulate.",
            "data_caveat": ("Yahoo Finance is unofficial, for personal use only, and can break without notice."
                            if s.data_mode == "YAHOO_UNOFFICIAL" else None),
            "approved_strategies": sum(v["status"] == "approved" for v in ctx()["registry"].all_versions()),
            "strategy_counts": _status_counts()}


def _status_counts() -> dict:
    out: dict = {}
    for v in ctx()["registry"].all_versions():
        out[v["status"]] = out.get(v["status"], 0) + 1
    return out


# ------------------------------------------------------------- calculator
class LegIn(BaseModel):
    kind: Literal["call", "put", "stock"]
    quantity: int
    premium: float = Field(ge=0)
    strike: float | None = None
    expiry: date | None = None
    iv: float | None = Field(default=None, gt=0, lt=5)


class CalcIn(BaseModel):
    ticker: str = "SPY"
    underlying_price: float = Field(gt=0)
    legs: list[LegIn]
    valuation_date: date | None = None
    rate: float | None = None
    dividend_yield: float = 0.0
    paper_equity: float = Field(default=100_000, gt=0)
    risk_fraction: float = Field(default=0.01, gt=0, le=0.02)


@app.post("/api/calculator")
def calculator(inp: CalcIn):
    s = _fresh_settings()
    r = s.risk_free_rate if inp.rate is None else inp.rate
    today = inp.valuation_date or date.today()
    try:
        pos = Position([Leg(**l.model_dump()) for l in inp.legs])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if any(e <= today for e in pos.expiries):
        raise HTTPException(422, "An option leg is already expired on the valuation date; expired contracts are not modelled as open")
    S = inp.underlying_price
    out: dict = {"ticker": inp.ticker.upper(), "underlying_price": S, "valuation_date": today.isoformat(),
                 "net_premium": round(pos.net_premium, 2), "type": "debit" if pos.net_premium > 0 else "credit",
                 "labels": ["THEORETICAL: model values use Black-Scholes with the IVs you entered; not observed prices"]}
    single = len(pos.expiries) <= 1
    if single:
        lo, hi = S * 0.7, S * 1.3
        out |= {"max_profit": _f(pos.max_profit()), "max_loss": _f(pos.max_loss()),
                "breakevens": pos.breakevens(), "payoff": [[round(a, 2), round(b, 2)] for a, b in pos.payoff_curve(lo, hi)]}
    else:
        out["notes"] = ["Multiple expiries: expiry payoff/max loss not defined; see scenarios"]
        lo, hi = S * 0.7, S * 1.3
    has_iv = all(l.iv for l in pos.option_legs)
    if has_iv:
        g = pos.greeks(S, today, r, inp.dividend_yield)
        out["greeks"] = {k: round(getattr(g, k), 4) for k in ("delta", "gamma", "theta", "vega", "rho")}
        first_exp = min(pos.expiries) if pos.expiries else today + timedelta(days=56)
        scen = []
        for wk in (2, 4, 8):
            d = today + timedelta(weeks=wk)
            if d >= first_exp:
                continue
            pts = [[round(lo + i * (hi - lo) / 60, 2), 0.0] for i in range(61)]
            for p in pts:
                p[1] = round(pos.scenario_pnl(p[0], d, r, inp.dividend_yield), 2)
            iv_up = round(pos.scenario_pnl(S, d, r, inp.dividend_yield, iv_shift=0.05), 2)
            iv_dn = round(pos.scenario_pnl(S, d, r, inp.dividend_yield, iv_shift=-0.05), 2)
            scen.append({"weeks": wk, "date": d.isoformat(), "curve": pts,
                         "pnl_unchanged_price": round(pos.scenario_pnl(S, d, r, inp.dividend_yield), 2),
                         "pnl_iv_plus5": iv_up, "pnl_iv_minus5": iv_dn})
        out["scenarios"] = scen
        days = (first_exp - today).days
        avg_iv = sum(l.iv for l in pos.option_legs) / max(len(pos.option_legs), 1)
        if pos.option_legs:
            out["expected_move_to_expiry"] = round(expected_move(S, avg_iv, days), 2)
    else:
        out["notes"] = out.get("notes", []) + ["Enter IV on every option leg to see Greeks and pre-expiry scenarios"]
    ml = out.get("max_loss")
    if ml:
        out["sizing"] = {"risk_budget": round(inp.paper_equity * inp.risk_fraction, 2),
                         "max_units": size_by_risk(inp.paper_equity, inp.risk_fraction, ml)}
    dte = (min(pos.expiries) - today).days if pos.expiries else None
    events = _calendar().warnings_for(inp.ticker.upper(), today, min(pos.expiries) if pos.expiries else today)
    dec = ctx()["risk"].evaluate(pos, inp.ticker.upper(), SECTORS.get(inp.ticker.upper(), "other"),
                                 inp.paper_equity, [], dte=dte, event_warnings=events)
    out["risk"] = dec.as_dict()
    return out


# --------------------------------------------------------- market views
def _history(sym: str, days: int = 420):
    today = date.today()
    return ctx()["provider"].history(sym, today - timedelta(days=days), today)


@app.get("/api/watchlist")
def watchlist():
    c = ctx()
    rows, today = [], date.today()
    for sym in c["settings"].universe:
        row: dict = {"symbol": sym, "sector": SECTORS.get(sym, "other")}
        try:
            q = c["provider"].quote(sym)
            h = _history(sym)
            closes = [b.close for b in h.bars]
            rep = check_quote(q)
            row |= {"price": q.last, "data_label": q.provenance.label, "as_of": q.provenance.as_of.isoformat(),
                    "quality_ok": rep.ok, "quality_issues": [i.code for i in rep.issues],
                    "chg_1d": _f(closes[-1] / closes[-2] - 1) if len(closes) > 1 else None,
                    "chg_5d": _f(closes[-1] / closes[-6] - 1) if len(closes) > 5 else None,
                    "hv20": _f(historical_vol(closes, 20)) if len(closes) > 21 else None,
                    "trend": ("above" if closes[-1] > sma(closes, 50) else "below") + " 50d avg" if len(closes) >= 50 else None,
                    "events_8w": _calendar().warnings_for(sym, today, today + timedelta(weeks=8)),
                    "strategy_matches": [], "sentiment": None, "flow": None}
        except Exception as exc:  # noqa: BLE001
            row["error"] = f"DATA UNAVAILABLE: {exc}"
        rows.append(row)
    return {"rows": rows, "note": "Sentiment and flow: see the Market Intelligence tab (descriptive only). Strategy matches need approved strategies."}


@app.get("/api/regime")
def regime(symbol: str = "SPY"):
    try:
        h = _history(symbol)
    except Exception as exc:  # noqa: BLE001 - a data outage must not break the dashboard
        return {"symbol": symbol, "as_of": None, "labels": ["UNCERTAIN"], "metrics": {},
                "notes": [f"DATA UNAVAILABLE: {exc}"], "data_label": "UNAVAILABLE"}
    vt = _vix_term(ctx()["settings"])
    vix = vt.get("vix") if vt.get("available") and symbol.upper() == "SPY" else None
    rg = detect_regime([b.close for b in h.bars], h.bars[-1].day if h.bars else None, vix=vix)
    return {"symbol": symbol, "as_of": rg.as_of, "labels": rg.labels, "metrics": rg.metrics, "notes": rg.notes,
            "data_label": h.provenance.label, "vix_term": vt}


@app.get("/api/positioning")
def positioning():
    """FINRA daily short volume for the universe and CFTC weekly futures positioning (descriptive only)."""
    s = ctx()["settings"]
    if not live_allowed(s.data_mode):
        return {"finra": {"available": False, "note": "Not loaded in synthetic demo mode"},
                "cftc": {"available": False, "note": "Not loaded in synthetic demo mode"}}
    from .data.positioning import cftc_positioning, finra_short_volume

    return {"finra": finra_short_volume(s.universe), "cftc": cftc_positioning()}


@app.get("/api/events")
def events(days: int = 90):
    today = date.today()
    return [e.__dict__ for e in _calendar().between(today, today + timedelta(days=days))]


@app.get("/api/chain/{symbol}")
def chain(symbol: str, expiry: date | None = None):
    p = ctx()["provider"]
    exps = p.expirations(symbol.upper())
    if not exps:
        raise HTTPException(404, "No expirations available")
    exp = expiry or next((e for e in exps if (e - date.today()).days >= 28), exps[-1])
    return {"symbol": symbol.upper(), "expiry": exp, "expirations": exps,
            "contracts": [o.model_dump() | {"mid": o.mid} for o in p.chain(symbol.upper(), exp)]}


@app.post("/api/ingest")
def run_ingest():
    c = ctx()
    return ingest(c["provider"], c["store"], c["settings"].universe)


# --------------------------------------------------------------- paper
def _portfolio(cat: str) -> PaperPortfolio:
    cat = cat.upper()
    if cat not in CATEGORIES:
        raise HTTPException(404, "Unknown portfolio")
    return PaperPortfolio(ctx()["store"], cat, ctx()["risk"])  # type: ignore[arg-type]


@app.get("/api/portfolios")
def portfolios():
    out = []
    for cat in CATEGORIES:
        pf = _portfolio(cat)
        st = pf.state()
        out.append({"category": cat, "cash": round(st.cash, 2), "deposits": st.deposits,
                    "equity_at_entry_marks": round(pf.equity(), 2), "realized_pnl": round(st.realized_pnl, 2),
                    "fees": round(st.fees, 2), "open_positions": [
                        {"position_id": pid, "max_loss": st.position_max_loss.get(pid),
                         "legs": [h.__dict__ for h in legs.values()]} for pid, legs in st.holdings.items()]})
    return out


class DepositIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)


@app.post("/api/portfolios/{cat}/deposit")
def deposit(cat: str, body: DepositIn):
    _portfolio(cat).deposit(body.amount)
    return {"ok": True}


class PaperLegIn(BaseModel):
    occ_symbol: str
    quantity: int


class PaperOpenIn(BaseModel):
    symbol: str
    expiry: date
    legs: list[PaperLegIn]


@app.post("/api/portfolios/{cat}/open")
def paper_open(cat: str, body: PaperOpenIn):
    """Simulated paper fill at observed bid/ask. Not an order. Nothing leaves this machine."""
    pf = _portfolio(cat)
    chain_ = {o.occ_symbol: o for o in ctx()["provider"].chain(body.symbol.upper(), body.expiry)}
    try:
        legs = [(chain_[l.occ_symbol], l.quantity) for l in body.legs]
    except KeyError as exc:
        raise HTTPException(404, f"Contract not in chain: {exc}") from exc
    try:
        pid, dec = pf.open(legs, SECTORS.get(body.symbol.upper(), "other"), date.today())
    except RiskVeto as v:
        raise HTTPException(409, {"decision": "VETOED", **v.decision.as_dict()}) from v
    except FillError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"position_id": pid, "risk": dec.as_dict()}


@app.get("/api/audit")
def audit_log(limit: int = 100):
    return read_audit(limit)


# ------------------------------------------------------------ strategy lab
import threading  # noqa: E402

_LAB = {"running": False, "last": None, "error": None}


@app.get("/api/lab/ledger")
def lab_ledger():
    return ctx()["registry"].winners_losers()


@app.get("/api/lab/events")
def lab_events(limit: int = 200):
    return ctx()["registry"].ledger(limit=limit)


@app.get("/api/lab/versions/{vid}")
def lab_version(vid: int):
    reg = ctx()["registry"]
    try:
        v = reg.get(vid)
    except KeyError as exc:
        raise HTTPException(404, "No such version") from exc
    from .lab.live import LiveDesk

    ev = LiveDesk(reg, ctx()["provider"], ctx()["store"]).probation_evidence(vid) if v["status"] in (
        "probation", "awaiting_approval", "approved") else None
    return {"version": v, "experiments": reg.experiments_for(vid), "probation": ev,
            "holdout_used": reg.holdout_used(v["family"])}


@app.get("/api/lab/scorecard")
def lab_scorecard():
    from .lab.pipeline import load_scorecard

    return load_scorecard()


@app.get("/api/lab/status")
def lab_status():
    return _LAB


@app.post("/api/lab/run")
def lab_run():
    """Starts the lab in a background thread (it can take several minutes)."""
    if _LAB["running"]:
        raise HTTPException(409, "Lab is already running")

    def work():
        from .data.history import HistoryCache, StooqHistory
        from .lab.pipeline import Lab, LabConfig, load_universe

        _LAB.update(running=True, error=None)
        try:
            c = ctx()
            cfg = LabConfig()
            srcs = [c["provider"]] if c["settings"].data_mode == "SYNTHETIC_FIXTURE" else [c["provider"], StooqHistory()]
            data, notes = load_universe(c["settings"].universe, srcs, HistoryCache(), cfg)
            _LAB["last"] = {"notes": notes, "results": Lab(c["registry"], data, cfg).run_all()}
        except Exception as exc:  # noqa: BLE001
            _LAB["error"] = str(exc)
        finally:
            _LAB["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


class OwnerIn(BaseModel):
    confirm: str
    note: str = ""


OWNER_PHRASE = "I am the owner"


def _owner(body: OwnerIn) -> None:
    if body.confirm.strip().lower() != OWNER_PHRASE.lower():
        raise HTTPException(403, f'Type "{OWNER_PHRASE}" to confirm an owner decision')


@app.post("/api/lab/versions/{vid}/holdout")
def lab_holdout(vid: int, body: OwnerIn):
    _owner(body)
    from .data.history import HistoryCache, StooqHistory
    from .lab.pipeline import Lab, LabConfig, load_universe

    c = ctx()
    cfg = LabConfig()
    srcs = [c["provider"]] if c["settings"].data_mode == "SYNTHETIC_FIXTURE" else [c["provider"], StooqHistory()]
    data, _ = load_universe(c["settings"].universe, srcs, HistoryCache(), cfg)
    try:
        return Lab(c["registry"], data, cfg).run_holdout(vid, "owner")
    except PermissionDenied as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/lab/versions/{vid}/request-approval")
def lab_request_approval(vid: int):
    from .lab.live import LiveDesk

    try:
        return LiveDesk(ctx()["registry"], ctx()["provider"], ctx()["store"]).request_approval(vid)
    except PermissionDenied as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/lab/versions/{vid}/{decision}")
def lab_decide(vid: int, decision: Literal["approve", "reject"], body: OwnerIn):
    _owner(body)
    from .lab.live import LiveDesk

    try:
        LiveDesk(ctx()["registry"], ctx()["provider"], ctx()["store"]).owner_decision(vid, decision == "approve", body.note)
    except PermissionDenied as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@app.post("/api/probation/run")
def probation_run():
    from .lab.live import LiveDesk

    return LiveDesk(ctx()["registry"], ctx()["provider"], ctx()["store"]).run_probation()


@app.get("/api/scan")
def scan():
    from .lab.live import LiveDesk

    return LiveDesk(ctx()["registry"], ctx()["provider"], ctx()["store"]).scan()


@app.get("/api/recorder")
def recorder_status():
    from .recorder import recorded_days

    days = recorded_days()
    return {"days_recorded": len(days), "first": days[0] if days else None, "last": days[-1] if days else None}


@app.post("/api/recorder/run")
def recorder_run():
    from .recorder import record_chains

    c = ctx()
    return record_chains(c["provider"], c["settings"].universe)


# ------------------------------------------------- Phase 3 intelligence
@lru_cache
def intel():
    from .intel.desk import IntelDesk
    from .lab.live import LiveDesk

    c = ctx()
    return IntelDesk(c["settings"], c["store"], c["provider"], _calendar(),
                     scan_fn=lambda: LiveDesk(c["registry"], c["provider"], c["store"]).scan())


def _iso(rows: list[dict]) -> list[dict]:
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]


@app.post("/api/intel/news/collect")
def intel_collect():
    return intel().news.collect()


@app.get("/api/intel/news")
def intel_news(hours: int = 72, ticker: str | None = None, kind: str | None = None, limit: int = 150):
    from datetime import datetime, timezone

    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    rows = intel().archive.recent_news(since, ticker.upper() if ticker else None, limit=limit)
    return _iso([r for r in rows if kind is None or r["kind"] == kind])


@app.get("/api/intel/sentiment/{symbol}")
def intel_sentiment(symbol: str):
    return intel().sentiment.read(symbol.upper())


@app.get("/api/intel/flow/{symbol}")
def intel_flow(symbol: str):
    return intel().flow.read(symbol.upper())


@app.get("/api/intel/why/{symbol}")
def intel_why(symbol: str):
    return intel().editor.explain(symbol.upper())


@app.get("/api/intel/features")
def intel_features(horizon: int = 10):
    return {"horizon_days": horizon, "results": intel().evaluate_all(horizon),
            "note": "Point-in-time check of archived readings against later returns. Needs months of daily readings."}


@app.post("/api/intel/briefing")
def intel_briefing(include_flow: bool = True, include_sentiment: bool = True, scope: str = "day",
                   collect_news: bool = False):
    if scope not in ("day", "week"):
        raise HTTPException(422, "scope must be 'day' or 'week'")
    return intel().editor.build(include_flow=include_flow, include_sentiment=include_sentiment, scope=scope,
                                collect_news=collect_news)


@app.get("/api/intel/briefings")
def intel_briefings():
    return _iso(intel().archive.briefings())


@app.get("/api/intel/briefings/{bid}")
def intel_briefing_get(bid: int):
    b = intel().archive.briefing(bid)
    if not b:
        raise HTTPException(404, "No such briefing")
    return _iso([b])[0]


# ---------------------------------------------------------- trading journal
from .journal import Journal, JournalError  # noqa: E402


@lru_cache
def journal() -> Journal:
    c = ctx()
    return Journal(c["store"], provider=c["provider"])


class PodIn(BaseModel):
    name: str
    starting_balance: float | None = Field(default=None, gt=0, le=100_000_000)
    note: str | None = Field(default=None, max_length=500)


class TradeIn(BaseModel):
    """All fields optional so the same model serves add (required ones are
    checked by the journal) and partial edits."""
    pod: str | None = None
    ticker: str | None = None
    kind: str | None = None
    side: str | None = None
    strike: float | None = None
    expiry: str | None = None
    entry_at: str | None = None
    entry_price: float | None = None
    contracts: int | None = None
    exit_at: str | None = None
    exit_price: float | None = None
    fees: float | None = None
    delta_entry: float | None = None
    iv_entry: float | None = None
    iv_entry_pct: float | None = None  # always a percent (32 = 32%); the dashboard sends this
    planned_stop: float | None = None
    planned_target: float | None = None
    followed_plan: bool | None = None
    setup_type: str | None = Field(default=None, max_length=64)
    app_grade: str | None = Field(default=None, max_length=8)
    rules_broken: list[str] | str | None = None
    rule_cost: float | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CloseIn(BaseModel):
    exit_price: float = Field(ge=0)
    exit_at: str | None = None
    followed_plan: bool | None = None
    rules_broken: list[str] | str | None = None
    rule_cost: float | None = None
    notes: str | None = Field(default=None, max_length=2000)


def _jcall(fn, *a, **k):
    try:
        return fn(*a, **k)
    except JournalError as exc:
        raise HTTPException(422, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, f"Not found: {exc.args[0]}") from exc


def _jiso(x):
    if isinstance(x, dict):
        return {k: _jiso(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_jiso(v) for v in x]
    return x.isoformat() if hasattr(x, "isoformat") else x


@app.get("/api/journal/pods")
def journal_pods():
    return _jiso(journal().summary(None)["pods"])


@app.post("/api/journal/pods")
def journal_pod_save(body: PodIn):
    p = _jcall(journal().set_pod, body.name, body.starting_balance, body.note)
    return _jiso(p) | {"export": journal().export()}


@app.get("/api/journal/trades")
def journal_trades(pod: str | None = None):
    return _jiso(journal().trades(pod))


@app.post("/api/journal/trades")
def journal_add(body: TradeIn):
    return _jiso(_jcall(journal().add_trade, body.model_dump(exclude_none=True)))


@app.post("/api/journal/trades/{tid}/edit")
def journal_edit(tid: int, body: TradeIn):
    return _jiso(_jcall(journal().update_trade, tid, body.model_dump(exclude_unset=True)))


@app.post("/api/journal/trades/{tid}/close")
def journal_close(tid: int, body: CloseIn):
    extra = body.model_dump(exclude_none=True, exclude={"exit_price", "exit_at"})
    return _jiso(_jcall(journal().close_trade, tid, body.exit_price, body.exit_at, **extra))


@app.post("/api/journal/trades/{tid}/delete")
def journal_delete(tid: int):
    _jcall(journal().delete_trade, tid)
    return {"ok": True}


@app.get("/api/journal/summary")
def journal_summary(pod: str | None = None):
    return _jiso(_jcall(journal().summary, pod))


@app.post("/api/journal/export")
def journal_export():
    return journal().export()


@app.get("/api/journal/excel/master")
def journal_excel_master():
    j = journal()
    j.export()
    return FileResponse(j.master_path(), filename="Trading Journal - Master.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/journal/excel/pod/{pod}")
def journal_excel_pod(pod: str):
    j = journal()
    p = j.pod(pod)
    if p is None:
        raise HTTPException(404, "No such pod")
    j.export()
    return FileResponse(j.pod_path(p["name"]), filename=f"Trading Journal - {p['name']}.xlsx",
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")

