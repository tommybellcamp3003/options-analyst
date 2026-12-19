"""Earnings dates from Finnhub's free calendar endpoint (FINNHUB_API_KEY).

One request per stock (index ETFs skipped) covers the next ~10 weeks. The
free tier truncates the all-symbols listing, so symbols are asked one by
one (about 8 calls, well under the 60/minute limit). Results are cached in var/earnings_cache.json for 12 hours so the
free rate limit is never a concern. Finnhub does not say whether a date is
confirmed by the company, so every date is labelled ESTIMATED. Any failure
returns an empty list: earnings then show as UNKNOWN, never guessed."""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

from ..audit import audit
from ..events import Event
from ..safety import SafeClient

URL = "https://finnhub.io/api/v1/calendar/earnings"
CACHE = Path("var/earnings_cache.json")
CACHE_SECONDS = 12 * 3600
HORIZON_DAYS = 70
INDEX_ETFS = {"SPY", "QQQ", "IWM", "DIA"}
SOURCE = "finnhub.io earnings calendar"


def _hour_note(hour: str) -> str:
    return {"bmo": "before market open", "amc": "after market close", "dmh": "during market hours"}.get(hour or "", "")


def parse(payload: dict, universe: list[str]) -> list[Event]:
    want = {s.upper() for s in universe} - INDEX_ETFS
    out: list[Event] = []
    for r in payload.get("earningsCalendar") or []:
        sym = (r.get("symbol") or "").upper()
        if sym not in want or not r.get("date"):
            continue
        try:
            day = date.fromisoformat(r["date"])
        except ValueError:
            continue
        out.append(Event(day, "EARNINGS", sym, "ESTIMATED", SOURCE, _hour_note(r.get("hour", ""))))
    return out


def fetch_earnings(key: str, universe: list[str], today: date | None = None, transport=None,
                   cache: Path | None = CACHE) -> list[Event]:
    today = today or date.today()
    start, end = today - timedelta(days=1), today + timedelta(days=HORIZON_DAYS)
    payload = None
    if cache and cache.exists() and time.time() - cache.stat().st_mtime < CACHE_SECONDS:
        try:
            cached = json.loads(cache.read_text())
            if cached.get("from") == start.isoformat() and cached.get("universe") == sorted(universe):
                payload = cached["payload"]
        except (ValueError, KeyError):
            payload = None
    if payload is None:
        rows: list = []
        client = SafeClient(transport=transport)
        try:
            for sym in sorted({s.upper() for s in universe} - INDEX_ETFS):
                resp = client.get(URL, params={"from": start.isoformat(), "to": end.isoformat(),
                                               "symbol": sym, "token": key})
                resp.raise_for_status()
                rows += resp.json().get("earningsCalendar") or []
        except Exception as exc:  # network, bad key, rate limit
            audit("earnings.unavailable", {"source": SOURCE, "reason": type(exc).__name__})
            return []
        finally:
            client.close()
        payload = {"earningsCalendar": rows}
        if cache:
            try:
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps({"from": start.isoformat(), "universe": sorted(universe),
                                             "payload": payload}))
            except OSError:
                pass
    return parse(payload, universe)
