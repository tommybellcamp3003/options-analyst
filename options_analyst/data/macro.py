"""Free market-wide inputs that refresh themselves (no key, no account).

- Risk-free rate: US Treasury daily yield curve, 3-month bill (home.treasury.gov).
  Used for option pricing instead of a fixed 4%. OA_RISK_FREE_RATE still overrides.
- VIX term structure: Cboe daily VIX9D, VIX and VIX3M closes (cdn-api.cboe.com).

Each download is saved under var/raw/<kind>/ and reused until it is older than
REFRESH_HOURS, so anything that reads these values triggers a refresh at most
twice a day. A failed download falls back to the last saved copy, then to
"unavailable"; it never stops the app."""
from __future__ import annotations

import csv
import io
import os
import time
from datetime import date, datetime
from pathlib import Path

from ..audit import audit
from ..safety import SafeClient

REFRESH_HOURS = 12
RETRY_AFTER_FAILURE_MIN = 30
RAW = Path("var/raw")
TREASURY_URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all")
CBOE_URL = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/{index}_History.csv"
DEFAULT_RATE = 0.04


def _cached_text(kind: str, key: str, url: str, params: dict | None = None, transport=None,
                 root: Path | None = None, max_age_hours: float = REFRESH_HOURS) -> tuple[str, datetime] | None:
    """Newest saved download if fresh, else download and save. Returns (text, fetched_at)."""
    d = (root or RAW) / kind / key
    files = sorted(d.glob("*.csv")) if d.exists() else []
    newest = files[-1] if files else None
    if newest and time.time() - newest.stat().st_mtime < max_age_hours * 3600:
        return newest.read_text(encoding="utf-8"), datetime.fromtimestamp(newest.stat().st_mtime)
    failed = d / ".last_failure"
    if failed.exists() and time.time() - failed.stat().st_mtime < RETRY_AFTER_FAILURE_MIN * 60:
        # The source was down moments ago: don't make every page load wait on it again.
        return (newest.read_text(encoding="utf-8"), datetime.fromtimestamp(newest.stat().st_mtime)) if newest else None
    client = SafeClient(transport=transport)
    try:
        r = client.get(url, params=params)
        r.raise_for_status()
        text = r.text
        if not text.strip() or text.lstrip().startswith("<"):
            raise ValueError("empty or HTML response")
        d.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        (d / f"{stamp}.csv").write_text(text, encoding="utf-8")
        return text, datetime.now()
    except Exception as exc:  # noqa: BLE001 - a data outage must not break the app
        audit("macro.unavailable", {"kind": kind, "key": key, "reason": f"{type(exc).__name__}: {exc}"[:200]})
        try:
            d.mkdir(parents=True, exist_ok=True)
            failed.touch()
        except OSError:
            pass
        if newest:  # stale copy beats nothing; callers see its date
            return newest.read_text(encoding="utf-8"), datetime.fromtimestamp(newest.stat().st_mtime)
        return None
    finally:
        client.close()


def _mdy(s: str) -> date:
    return datetime.strptime(s.strip(), "%m/%d/%Y").date()


# ------------------------------------------------------------- Treasury rate
def parse_treasury(text: str, column: str = "3 Mo") -> tuple[date, float] | None:
    best = None
    for row in csv.DictReader(io.StringIO(text)):
        v = (row.get(column) or "").strip()
        if not v or not row.get("Date"):
            continue
        try:
            d, rate = _mdy(row["Date"]), float(v) / 100
        except ValueError:
            continue  # "N/A" or a malformed row: skip it
        if best is None or d > best[0]:
            best = (d, rate)
    return best


def treasury_3m(today: date | None = None, transport=None, root: Path | None = None) -> dict | None:
    """Latest 3-month T-bill yield as a decimal, e.g. {'rate': 0.0442, 'as_of': date, ...}."""
    today = today or date.today()
    for year in (today.year, today.year - 1):  # early January the new year's file can be empty
        got = _cached_text("treasury", str(year), TREASURY_URL.format(year=year),
                           {"type": "daily_treasury_yield_curve", "field_tdr_date_value": str(year),
                            "_format": "csv"}, transport, root)
        if got:
            parsed = parse_treasury(got[0])
            if parsed:
                return {"rate": parsed[1], "as_of": parsed[0], "source": "US Treasury daily yield curve (3-month bill)"}
    return None


def live_allowed(data_mode: str) -> bool:
    """No downloads in SYNTHETIC_FIXTURE mode (tests and demo stay offline)."""
    return data_mode != "SYNTHETIC_FIXTURE"


def apply_live_rate(settings, transport=None, root: Path | None = None):
    """Set settings.risk_free_rate from the Treasury 3-month bill unless the
    owner fixed it with OA_RISK_FREE_RATE. Cheap to call often (cached)."""
    if not live_allowed(settings.data_mode) and transport is None:
        settings.rate_source = "fixed default (synthetic demo mode)"
        return settings
    if os.environ.get("OA_RISK_FREE_RATE"):
        settings.rate_source = "fixed by OA_RISK_FREE_RATE"
        return settings
    t = treasury_3m(transport=transport, root=root)
    if t:
        settings.risk_free_rate = round(t["rate"], 5)
        settings.rate_source = f"{t['source']}, {t['as_of'].isoformat()}"
    else:
        settings.rate_source = f"fixed default {DEFAULT_RATE:.0%} (Treasury data unavailable)"
    return settings


# ------------------------------------------------------- VIX term structure
def parse_cboe(text: str) -> dict[date, float]:
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        try:
            out[_mdy(row["DATE"])] = float(row["CLOSE"])
        except (KeyError, ValueError):
            continue
    return out


def cboe_series(index: str, transport=None, root: Path | None = None) -> dict[date, float]:
    got = _cached_text("cboe", index, CBOE_URL.format(index=index), None, transport, root)
    return parse_cboe(got[0]) if got else {}


def vix_term_structure(transport=None, root: Path | None = None) -> dict:
    s = {k: cboe_series(k, transport, root) for k in ("VIX9D", "VIX", "VIX3M")}
    common = set(s["VIX9D"]) & set(s["VIX"]) & set(s["VIX3M"])
    if not common:
        return {"available": False, "note": "DATA UNAVAILABLE: Cboe VIX files could not be downloaded"}
    d = max(common)
    v9, v, v3 = s["VIX9D"][d], s["VIX"][d], s["VIX3M"][d]
    if v > v3:
        shape = "BACKWARDATION"
        reading = ("30-day VIX is above 3-month VIX: the market is paying up for near-term protection. "
                   "This usually happens during sell-offs; expect bigger daily swings.")
    elif v9 > v:
        shape = "SHORT_TERM_SPIKE"
        reading = ("9-day VIX is above 30-day VIX: worry is focused on the next week or so, "
                   "often an event like CPI, the Fed or earnings.")
    else:
        shape = "CONTANGO"
        reading = ("Short-term VIX is below longer-term VIX, the normal calm shape. "
                   "Option prices are not signalling near-term stress.")
    return {"available": True, "as_of": d.isoformat(), "vix9d": v9, "vix": v, "vix3m": v3,
            "vix_to_vix3m": round(v / v3, 3), "shape": shape, "reading": reading,
            "source": "Cboe daily index history (VIX9D, VIX, VIX3M)"}
