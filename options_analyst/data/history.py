"""Free historical data sources (no paid subscriptions).

- ``FredSeries``: FRED public CSV (e.g. VIXCLS). Verified format 2026-12-05.
- ``StooqHistory``: Stooq daily CSV, a no-key fallback for stock history.
  NOT verified from the build environment (network blocked there); verify on
  first run. Prefer Tradier sandbox history when a token is configured.
- ``HistoryCache``: stores each download as an immutable raw CSV under
  var/raw/ with the ingestion time, and serves later requests from disk.

All requests go through ``safety.SafeClient``.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from pathlib import Path

from ..safety import SafeClient
from .models import Bar, PriceHistory, Provenance
from .providers import MarketDataProvider, ProviderUnavailable


def parse_fred_csv(text: str) -> dict[date, float]:
    out: dict[date, float] = {}
    rows = csv.reader(io.StringIO(text))
    header = next(rows, None)
    if not header or len(header) < 2:
        raise ProviderUnavailable("FRED CSV has no header")
    for r in rows:
        if len(r) < 2 or not r[1].strip() or r[1].strip() == ".":
            continue  # missing observations stay missing
        out[date.fromisoformat(r[0])] = float(r[1])
    return out


def parse_ohlc_csv(text: str) -> list[Bar]:
    rows = csv.DictReader(io.StringIO(text))
    bars = []
    for r in rows:
        r = {k.strip().lower(): v for k, v in r.items() if k}
        if not r.get("close"):
            continue
        bars.append(Bar(day=date.fromisoformat(r["date"]), open=float(r["open"]), high=float(r["high"]),
                        low=float(r["low"]), close=float(r["close"]),
                        volume=int(float(r["volume"])) if r.get("volume") else None))
    if not bars:
        raise ProviderUnavailable("No rows in price CSV (the source may require a key or blocked the request)")
    return sorted(bars, key=lambda b: b.day)


class FredSeries:
    URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"

    def __init__(self, client: SafeClient | None = None):
        self.http = client or SafeClient()

    def fetch(self, series_id: str) -> dict[date, float]:
        r = self.http.get(self.URL, params={"id": series_id})
        if r.status_code != 200:
            raise ProviderUnavailable(f"FRED {series_id} HTTP {r.status_code}")
        return parse_fred_csv(r.text)


class StooqHistory:
    URL = "https://stooq.com/q/d/l/"

    def __init__(self, client: SafeClient | None = None):
        self.http = client or SafeClient()

    def history(self, symbol: str, start: date, end: date) -> PriceHistory:
        r = self.http.get(self.URL, params={"s": f"{symbol.lower()}.us", "i": "d",
                                            "d1": start.strftime("%Y%m%d"), "d2": end.strftime("%Y%m%d")})
        if r.status_code != 200:
            raise ProviderUnavailable(f"Stooq {symbol} HTTP {r.status_code}")
        bars = parse_ohlc_csv(r.text)
        now = datetime.now(timezone.utc)
        return PriceHistory(symbol=symbol, bars=bars,
                            provenance=Provenance(source="stooq", label="HISTORICAL", as_of=now, available_at=now))


class HistoryCache:
    """Disk cache of raw downloads. Raw files are never edited; a refresh
    writes a new file and the newest complete file is used."""

    def __init__(self, root: Path = Path("var/raw")):
        self.root = root

    def _dir(self, kind: str, key: str) -> Path:
        d = self.root / kind / key
        d.mkdir(parents=True, exist_ok=True)
        return d

    def latest(self, kind: str, key: str) -> Path | None:
        files = sorted(self._dir(kind, key).glob("*.csv"))
        return files[-1] if files else None

    def save(self, kind: str, key: str, text: str) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        p = self._dir(kind, key) / f"{stamp}.csv"
        p.write_text(text, encoding="utf-8")
        return p

    # -- convenience ----------------------------------------------------
    def price_history(self, symbol: str, start: date, end: date,
                      sources: list[MarketDataProvider | StooqHistory], refresh: bool = False) -> PriceHistory:
        p = None if refresh else self.latest("prices", symbol)
        if p is None:
            errors = []
            for src in sources:
                try:
                    h = src.history(symbol, start, end)
                    buf = io.StringIO()
                    w = csv.writer(buf)
                    w.writerow(["date", "open", "high", "low", "close", "volume", "source", "label"])
                    for b in h.bars:
                        w.writerow([b.day, b.open, b.high, b.low, b.close, b.volume or "",
                                    h.provenance.source, h.provenance.label])
                    p = self.save("prices", symbol, buf.getvalue())
                    break
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{type(src).__name__}: {exc}")
            if p is None:
                raise ProviderUnavailable(f"No history for {symbol}: {'; '.join(errors)}")
        text = p.read_text(encoding="utf-8")
        first = next(csv.DictReader(io.StringIO(text)))
        bars = [b for b in parse_ohlc_csv(text) if start <= b.day <= end]
        ingested = datetime.strptime(p.stem, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return PriceHistory(symbol=symbol, bars=bars, provenance=Provenance(
            source=first.get("source", "cache"), label=first.get("label", "HISTORICAL"),  # type: ignore[arg-type]
            as_of=ingested, ingested_at=ingested, available_at=ingested))

    def fred(self, series_id: str, client: FredSeries | None = None, refresh: bool = False) -> dict[date, float]:
        p = None if refresh else self.latest("fred", series_id)
        if p is None:
            fs = client or FredSeries()
            r = fs.http.get(fs.URL, params={"id": series_id})
            if r.status_code != 200:
                raise ProviderUnavailable(f"FRED {series_id} HTTP {r.status_code}")
            p = self.save("fred", series_id, r.text)
        return parse_fred_csv(p.read_text(encoding="utf-8"))
