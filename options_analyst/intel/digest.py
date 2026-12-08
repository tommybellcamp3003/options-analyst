"""News digest for the morning briefing: the day's (or week's) top stories,
market moves, and what to watch next.

Everything here is assembled by fixed rules from data already collected. The
"what to watch" notes explain what an event usually means for option prices;
they describe, they never recommend a trade.

Scopes:
  day  - news from the last 24 hours (72 on a Monday, to cover the weekend),
         one-day price moves, and events through the next trading day.
  week - news from the last 7 days, five-day price moves, and events over
         the next 7 days.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from statistics import pstdev

from ..events import monthly_opex

SCOPES = ("day", "week")
INDEXES = ("SPY", "QQQ", "IWM", "DIA")

# What each scheduled event usually means for an options swing trader. Plain
# descriptions of known market mechanics, not predictions.
WATCH_NOTES = {
    "FOMC": "Fed rate decision at 2:00pm ET, press conference at 2:30pm. Index implied volatility often rises "
            "into the decision and drops after it, and the statement or press conference can reverse the "
            "first move.",
    "CPI": "Inflation report at 8:30am ET, before the open. A surprise versus forecasts can gap the whole market "
           "at the open and shift rate expectations ahead of the next Fed meeting.",
    "JOBS": "Jobs report at 8:30am ET, before the open. A surprise can gap the market and move rate expectations.",
    "PPI": "Producer prices at 8:30am ET. Usually smaller than CPI but can move rate expectations.",
    "OPEX": "Monthly options expiration (third Friday). Large open interest can pin prices near big strikes, and "
            "volume and intraday swings are often higher. Options you hold expiring this day must be closed, "
            "rolled or exercised.",
    "QUAD": "Quarterly expiration (stock options, index options and futures all expire). Usually the heaviest "
            "volume day of the quarter, with index rebalancing trades near the close.",
    "EARNINGS": "Earnings can gap the stock either way. Option prices usually include an expected move, and "
                "implied volatility normally falls right after the report (\"IV crush\"), which hurts option buyers "
                "even when the direction is right.",
    "DIVIDEND": "Ex-dividend date. The stock drops by about the dividend, and short calls that are in the money "
                "can be assigned early the day before.",
}


def news_hours(scope: str, today: date) -> int:
    if scope == "week":
        return 24 * 7
    return 72 if today.weekday() == 0 else 24          # Monday: cover the weekend


def watch_end(scope: str, today: date) -> date:
    if scope == "week":
        return today + timedelta(days=7)
    nxt = today + timedelta(days=1)
    while nxt.weekday() >= 5:                           # roll Saturday/Sunday to Monday
        nxt += timedelta(days=1)
    return nxt


def _story(i: dict) -> dict:
    p = i.get("published_at")
    return {"title": i["title"], "source": i["source"], "url": i.get("url"), "kind": i["kind"],
            "tickers": list(i.get("tickers") or []), "tone": i.get("tone"),
            "published_at": p.isoformat() if isinstance(p, datetime) else p}


def top_stories(items: list[dict], universe: list[str], n: int) -> list[dict]:
    """Rank by source weight (official > filing > media) plus how many watched
    tickers a story mentions. Ties keep the newest-first archive order."""
    weight = {"official": 3, "filing": 2, "media": 1}
    uni = set(universe)

    def score(i: dict) -> int:
        return weight.get(i["kind"], 0) + 2 * len(uni & set(i.get("tickers") or []))
    ranked = sorted(enumerate(items), key=lambda t: (-score(t[1]), t[0]))
    return [_story(i) for _, i in ranked if i["kind"] in weight][:n]


def stories_by_ticker(items: list[dict], universe: list[str], per: int = 3) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for sym in universe:
        mine = [i for i in items if sym in (i.get("tickers") or [])]
        if mine:
            out[sym] = {"count": len(mine), "headlines": [_story(i) for i in mine[:per]]}
    return out


def price_move(closes: list[float], days: int) -> dict | None:
    """Change over ``days`` trading days, and how unusual it is versus the
    stock's own recent daily swings (z = move / (daily stdev * sqrt(days)))."""
    if len(closes) <= days:
        return None
    chg = closes[-1] / closes[-1 - days] - 1
    rets = [closes[k] / closes[k - 1] - 1 for k in range(max(1, len(closes) - 21), len(closes) - days)]
    sd = pstdev(rets) if len(rets) >= 5 else None
    z = round(chg / (sd * days ** 0.5), 1) if sd else None
    return {"close": round(closes[-1], 2), "change": round(chg, 4), "z": z}


def movers(provider, universe: list[str], today: date, days: int) -> dict:
    rows, errors = [], []
    for sym in universe:
        try:
            h = provider.history(sym, today - timedelta(days=60), today)
            m = price_move([b.close for b in h.bars], days)
            if m:
                rows.append({"symbol": sym, **m, "data_label": h.provenance.label})
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{sym}: {exc}")
    return {"days": days, "rows": rows, "errors": errors}


def _opex_events(start: date, end: date) -> list[dict]:
    out = []
    for y, m in sorted({(start.year, start.month), (end.year, end.month)}):
        d = monthly_opex(y, m)
        if start <= d <= end:
            kind = "QUAD" if m in (3, 6, 9, 12) else "OPEX"
            out.append({"day": d.isoformat(), "kind": kind, "symbol": "*", "status": "ESTIMATED",
                        "source": "third Friday rule (exchange holidays can move it)", "note": ""})
    return out


def watch_ahead(calendar, today: date, end: date, universe: list[str]) -> list[dict]:
    evs = [e.__dict__ | {"day": e.day.isoformat()} for e in calendar.between(today, end)
           if e.symbol == "*" or e.symbol in universe]
    have = {(e["day"], e["kind"]) for e in evs}
    evs += [o for o in _opex_events(today, end) if (o["day"], o["kind"]) not in have and (o["day"], "OPEX") not in have]
    evs.sort(key=lambda e: (e["day"], e["kind"]))
    for e in evs:
        e["what_to_watch"] = WATCH_NOTES.get(e["kind"], "")
        e["when"] = "TODAY" if e["day"] == today.isoformat() else ""
    return evs


def flags(move_rows: list[dict], by_ticker: dict, sentiment: dict, flow: dict, calendar, universe: list[str],
          today: date) -> list[str]:
    """Rule-based things worth a look today. READINGs, not signals."""
    out = []
    for r in move_rows:
        if r["z"] is not None and abs(r["z"]) >= 2:
            n = by_ticker.get(r["symbol"], {}).get("count", 0)
            out.append(f"{r['symbol']} moved {r['change']:+.1%}, about {abs(r['z'])}x its usual swing"
                       + (f"; {n} archived headline(s) mention it." if n else "; no archived headline explains it yet."))
    for sym, v in (flow or {}).items():
        if not v.get("error") and v.get("unusual_count"):
            out.append(f"{sym} has {v['unusual_count']} option contract(s) trading well above their open interest "
                       f"(put/call volume {v.get('pc_volume_ratio')}). Direction of those trades is unknown.")
    for sym, v in (sentiment or {}).items():
        if (v.get("chatter") or {}).get("spike"):
            out.append(f"{sym} chatter is spiking versus its normal rate (sentiment {v.get('score')}, {v.get('band')}).")
    soon = today + timedelta(days=14)
    for e in calendar.between(today, soon):
        if e.kind == "EARNINGS" and e.symbol in universe:
            out.append(f"{e.symbol} reports earnings {e.day.isoformat()} ({e.status.lower()}): inside a 2-8 week hold "
                       "opened now.")
    return out
