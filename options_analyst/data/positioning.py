"""Free positioning data (no key, no account), descriptive only.

- FINRA Reg SHO daily short-sale volume (cdn.finra.org): share of each stock's
  off-exchange volume reported as short sales. Today vs. its 10-day average.
  Note: this counts market-maker hedging too, so a high ratio is NOT the same
  as short interest; only unusual changes are worth noticing.
- CFTC Traders in Financial Futures (publicreporting.cftc.gov): weekly net
  positions of leveraged funds (hedge funds) and asset managers in the
  S&P 500, Nasdaq-100, Russell 2000 and Dow futures. Released Fridays for the
  prior Tuesday.

FINRA files never change once published, so each day is downloaded once and
kept (only the universe rows are saved). CFTC is refreshed every 12 hours."""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path

from ..audit import audit
from ..safety import SafeClient

RAW = Path("var/raw")
FINRA_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{ymd}.txt"
CFTC_URL = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
CFTC_CONTRACTS = {"SPY": ("13874A", "E-mini S&P 500"), "QQQ": ("209742", "E-mini Nasdaq-100"),
                  "IWM": ("239742", "E-mini Russell 2000"), "DIA": ("124603", "Dow futures ($5)")}
REFRESH_HOURS = 12
FINRA_DAYS = 10


# ------------------------------------------------------------------ FINRA
def parse_finra(text: str, symbols: set[str]) -> dict[str, dict]:
    out = {}
    lines = text.splitlines()
    if not lines or not lines[0].startswith("Date|Symbol"):
        raise ValueError("not a FINRA short volume file")
    for line in lines[1:]:
        p = line.split("|")
        if len(p) < 5 or p[1] not in symbols:
            continue
        total = float(p[4])
        if total > 0:
            out[p[1]] = {"short": float(p[2]), "total": total, "ratio": round(float(p[2]) / total, 4)}
    return out


def _finra_day(d: date, symbols: set[str], client: SafeClient, root: Path) -> dict | None:
    """One day's rows for the symbols. Cached forever; missing days (holidays,
    not yet published) are remembered for 12 hours so they aren't re-asked."""
    f = root / "finra" / f"{d:%Y%m%d}.json"
    miss = root / "finra" / f"{d:%Y%m%d}.missing"
    cached = {"symbols": [], "rows": {}}
    if f.exists():
        try:
            cached = json.loads(f.read_text())
        except ValueError:
            cached = {"symbols": [], "rows": {}}
        if symbols <= set(cached["symbols"]):
            return {k: v for k, v in cached["rows"].items() if k in symbols}
    if miss.exists() and time.time() - miss.stat().st_mtime < REFRESH_HOURS * 3600:
        return None
    r = client.get(FINRA_URL.format(ymd=f"{d:%Y%m%d}"))
    f.parent.mkdir(parents=True, exist_ok=True)
    if r.status_code != 200 or not r.text.startswith("Date|Symbol"):
        miss.write_text(str(r.status_code))
        return None
    rows = parse_finra(r.text, symbols)
    merged_rows = {**cached["rows"], **rows}  # keep symbols cached by earlier calls
    f.write_text(json.dumps({"symbols": sorted(set(cached["symbols"]) | symbols), "rows": merged_rows}))
    return rows


def finra_short_volume(symbols: list[str], today: date | None = None, transport=None,
                       root: Path | None = None) -> dict:
    root = root or RAW
    want = {s.upper() for s in symbols}
    today = today or date.today()
    days: list[tuple[date, dict]] = []
    client = SafeClient(transport=transport)
    try:
        d = today
        while len(days) < FINRA_DAYS + 1 and (today - d).days < 25:
            if d.weekday() < 5:
                try:
                    rows = _finra_day(d, want, client, root)
                except Exception as exc:  # noqa: BLE001 - one bad day must not drop the others
                    audit("positioning.unavailable", {"source": "finra", "day": d.isoformat(),
                                                      "reason": f"{type(exc).__name__}: {exc}"[:200]})
                    rows = None
                if rows:
                    days.append((d, rows))
            d -= timedelta(days=1)
    finally:
        client.close()
    if not days:
        return {"available": False, "note": "DATA UNAVAILABLE: FINRA short volume files could not be downloaded"}
    latest_day, latest = days[0]
    rows = []
    for sym in sorted(want):
        if sym not in latest:
            continue
        hist = [r[sym]["ratio"] for _, r in days[1:] if sym in r]
        avg = round(sum(hist) / len(hist), 4) if hist else None
        diff = round(latest[sym]["ratio"] - avg, 4) if avg is not None else None
        flag = "UNUSUAL_HIGH" if diff is not None and diff > 0.10 else "UNUSUAL_LOW" if diff is not None and diff < -0.10 else "NORMAL"
        rows.append({"symbol": sym, "short_ratio": latest[sym]["ratio"], "avg_10d": avg, "change_vs_avg": diff,
                     "flag": flag, "short_volume": latest[sym]["short"], "total_volume": latest[sym]["total"]})
    return {"available": True, "as_of": latest_day.isoformat(), "days_in_average": len(days) - 1, "rows": rows,
            "source": "FINRA Reg SHO daily short sale volume (consolidated)",
            "note": "About half of all volume is normally reported short because market makers short to fill buyers. "
                    "Only a jump of 10+ points versus the 10-day average is flagged."}


# ------------------------------------------------------------------- CFTC
def _num(r: dict, k: str) -> float:
    try:
        return float(r.get(k) or 0)
    except ValueError:
        return 0.0


def summarize_cftc(rows: list[dict]) -> dict | None:
    """rows newest first, one contract. Net = long - short."""
    if not rows:
        return None
    nets_lev = [_num(r, "lev_money_positions_long") - _num(r, "lev_money_positions_short") for r in rows]
    nets_am = [_num(r, "asset_mgr_positions_long") - _num(r, "asset_mgr_positions_short") for r in rows]
    lev, am = nets_lev[0], nets_am[0]
    lo, hi = min(nets_lev), max(nets_lev)
    pct = round((lev - lo) / (hi - lo), 2) if hi > lo else None
    if pct is None:
        reading = "Not enough history yet."
    elif pct >= 0.8:
        reading = ("Hedge funds are more long (or less short) than in almost any week of the past year; "
                   "crowded positioning can unwind fast on bad news.")
    elif pct <= 0.2:
        reading = ("Hedge funds are more short (or less long) than in almost any week of the past year; "
                   "short covering can fuel sharp rallies.")
    else:
        reading = "Hedge fund positioning is in its normal range for the past year."
    return {"report_date": rows[0]["report_date_as_yyyy_mm_dd"][:10], "weeks": len(rows),
            "lev_funds_net": int(lev), "lev_funds_net_change_1w": int(lev - nets_lev[1]) if len(nets_lev) > 1 else None,
            "asset_mgr_net": int(am), "asset_mgr_net_change_1w": int(am - nets_am[1]) if len(nets_am) > 1 else None,
            "lev_funds_percentile_1y": pct, "open_interest": int(_num(rows[0], "open_interest_all")), "reading": reading}


def cftc_positioning(transport=None, root: Path | None = None) -> dict:
    root = root or RAW
    f = root / "cftc" / "tff.json"
    data = None
    if f.exists() and time.time() - f.stat().st_mtime < REFRESH_HOURS * 3600:
        data = json.loads(f.read_text())
    if data is None:
        client = SafeClient(transport=transport)
        try:
            data = {}
            for sym, (code, _) in CFTC_CONTRACTS.items():
                r = client.get(CFTC_URL, params={"cftc_contract_market_code": code,
                                                 "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": "52"})
                r.raise_for_status()
                rows = r.json()
                if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
                    raise ValueError("unexpected CFTC response shape")
                data[sym] = rows
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(data))
        except Exception as exc:  # noqa: BLE001
            audit("positioning.unavailable", {"source": "cftc", "reason": f"{type(exc).__name__}: {exc}"[:200]})
            data = json.loads(f.read_text()) if f.exists() else None
        finally:
            client.close()
    if not data:
        return {"available": False, "note": "DATA UNAVAILABLE: CFTC report could not be downloaded"}
    out = []
    for sym, (code, name) in CFTC_CONTRACTS.items():
        rows = data.get(sym) if isinstance(data, dict) else None
        try:
            s = summarize_cftc(rows if isinstance(rows, list) else [])
        except (KeyError, TypeError, AttributeError):
            s = None
        if s:
            out.append({"symbol": sym, "contract": name} | s)
    return {"available": bool(out), "rows": out,
            "source": "CFTC Traders in Financial Futures (futures only), weekly",
            "note": "Leveraged funds = hedge funds and CTAs; asset managers = pensions and mutual funds. "
                    "Reported Friday for the prior Tuesday."}


def safe_positioning(universe: list[str]) -> dict:
    """Both sources, each isolated: one failing never hides the other."""
    out = {}
    for key, fn in (("finra", lambda: finra_short_volume(universe)), ("cftc", cftc_positioning)):
        try:
            out[key] = fn()
        except Exception as exc:  # noqa: BLE001
            out[key] = {"available": False, "note": f"DATA UNAVAILABLE: {type(exc).__name__}: {exc}"}
    return out
