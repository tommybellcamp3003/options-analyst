"""Market-data provider interface and implementations.

- ``TradierSandboxProvider``: real read-only data from Tradier's sandbox
  (delayed). Requires TRADIER_SANDBOX_TOKEN. All requests go through
  ``safety.SafeClient``.
- ``FixtureProvider``: deterministic SYNTHETIC data for tests and demos.
  Every record is labelled ``SYNTHETIC_FIXTURE`` and the dashboard shows a
  banner; it must never be mistaken for market data.
"""
from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone

from ..engine.pricing import bs_greeks
from ..safety import SafeClient, assert_sandbox_credentials
from .models import Bar, OptionQuote, PriceHistory, Provenance, Quote


class ProviderUnavailable(RuntimeError):
    pass


class MarketDataProvider(ABC):
    name: str

    @abstractmethod
    def quote(self, symbol: str) -> Quote: ...

    @abstractmethod
    def expirations(self, symbol: str) -> list[date]: ...

    @abstractmethod
    def chain(self, symbol: str, expiry: date) -> list[OptionQuote]: ...

    @abstractmethod
    def history(self, symbol: str, start: date, end: date) -> PriceHistory: ...


# --------------------------------------------------------------------------
def _ms(ts: int | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts / 1000, tz=timezone.utc)


def _listify(x):
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


class TradierSandboxProvider(MarketDataProvider):
    name = "tradier_sandbox"
    DELAY_MIN = 15  # sandbox market data is delayed

    def __init__(self, token: str, base_url: str = "https://sandbox.tradier.com", transport=None):
        if not token:
            raise ProviderUnavailable("TRADIER_SANDBOX_TOKEN is not set")
        assert_sandbox_credentials(base_url, token)
        self.base = base_url.rstrip("/")
        self.http = SafeClient(
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}, transport=transport
        )

    def _get(self, path: str, **params) -> dict:
        r = self.http.get(f"{self.base}{path}", params=params)
        if r.status_code != 200:
            raise ProviderUnavailable(f"Tradier {path} returned HTTP {r.status_code}")
        return r.json()

    def _prov(self, as_of: datetime | None) -> Provenance:
        as_of = as_of or datetime.now(timezone.utc)
        return Provenance(source=self.name, label="DELAYED", as_of=as_of, available_at=as_of,
                          delayed_minutes=self.DELAY_MIN)

    def quote(self, symbol: str) -> Quote:
        js = self._get("/v1/markets/quotes", symbols=symbol)
        q = _listify((js.get("quotes") or {}).get("quote"))
        if not q:
            raise ProviderUnavailable(f"No quote for {symbol}")
        q = q[0]
        return Quote(symbol=q["symbol"], last=q.get("last"), bid=q.get("bid"), ask=q.get("ask"),
                     prev_close=q.get("prevclose"), volume=q.get("volume"),
                     provenance=self._prov(_ms(q.get("trade_date"))))

    def expirations(self, symbol: str) -> list[date]:
        js = self._get("/v1/markets/options/expirations", symbol=symbol)
        return [date.fromisoformat(d) for d in _listify((js.get("expirations") or {}).get("date"))]

    def chain(self, symbol: str, expiry: date) -> list[OptionQuote]:
        js = self._get("/v1/markets/options/chains", symbol=symbol, expiration=expiry.isoformat(), greeks="true")
        out = []
        for o in _listify((js.get("options") or {}).get("option")):
            g = o.get("greeks") or {}
            ts = _ms(max(o.get("bid_date") or 0, o.get("ask_date") or 0, o.get("trade_date") or 0))
            out.append(OptionQuote(
                occ_symbol=o["symbol"], underlying=o.get("underlying", symbol), kind=o["option_type"],
                strike=float(o["strike"]), expiry=date.fromisoformat(o["expiration_date"]),
                bid=o.get("bid"), ask=o.get("ask"), last=o.get("last"), volume=o.get("volume"),
                open_interest=o.get("open_interest"), iv=g.get("mid_iv"), delta=g.get("delta"),
                gamma=g.get("gamma"), theta=g.get("theta"), vega=g.get("vega"),
                multiplier=int(o.get("contract_size") or 100), provenance=self._prov(ts),
            ))
        return out

    def history(self, symbol: str, start: date, end: date) -> PriceHistory:
        js = self._get("/v1/markets/history", symbol=symbol, interval="daily",
                       start=start.isoformat(), end=end.isoformat())
        days = _listify((js.get("history") or {}).get("day"))
        bars = [Bar(day=date.fromisoformat(d["date"]), open=d["open"], high=d["high"], low=d["low"],
                    close=d["close"], volume=d.get("volume")) for d in days]
        last = datetime.combine(bars[-1].day, datetime.min.time(), tzinfo=timezone.utc) if bars else None
        return PriceHistory(symbol=symbol, bars=bars, provenance=self._prov(last))


# --------------------------------------------------------------------------
class FixtureProvider(MarketDataProvider):
    """SYNTHETIC data. Deterministic for a given seed. Not market data."""

    name = "synthetic_fixture"

    BASE_PRICES = {"SPY": 600.0, "QQQ": 520.0, "IWM": 230.0, "DIA": 440.0, "AAPL": 230.0, "MSFT": 450.0,
                   "NVDA": 140.0, "AMZN": 210.0, "META": 600.0, "GOOGL": 180.0, "TSLA": 330.0, "JPM": 250.0}

    def __init__(self, seed: int = 7, today: date | None = None, r: float = 0.04):
        self.seed, self.today, self.r = seed, today or date.today(), r
        self._cache: dict = {}

    ANCHOR = date(2015, 1, 2)  # fixed start so every request sees the same synthetic path

    def _prov(self, as_of: datetime | None = None) -> Provenance:
        if as_of is None:
            # Stamp as of the last synthetic close, never in the future.
            close = datetime.combine(self._last_session(), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=21)
            as_of = min(close, datetime.now(timezone.utc))
        return Provenance(source=self.name, label="SYNTHETIC_FIXTURE", as_of=as_of, available_at=as_of)

    def _last_session(self) -> date:
        d = self.today
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        return d

    def _path(self, symbol: str) -> list[Bar]:
        key = (symbol, self.today)
        if key in self._cache:
            return self._cache[key]
        rng = random.Random(f"{self.seed}:{symbol}")
        price = self.BASE_PRICES.get(symbol, 100.0) * 0.5
        vol = rng.uniform(0.15, 0.40)
        bars, d = [], self.ANCHOR
        while d <= self.today:
            if d.weekday() < 5:
                ret = rng.gauss(0.0003, vol / math.sqrt(252))
                o = price
                price *= math.exp(ret)
                hi, lo = max(o, price) * (1 + abs(rng.gauss(0, 0.004))), min(o, price) * (1 - abs(rng.gauss(0, 0.004)))
                bars.append(Bar(day=d, open=round(o, 2), high=round(hi, 2), low=round(lo, 2),
                                close=round(price, 2), volume=rng.randint(1_000_000, 9_000_000)))
            d += timedelta(days=1)
        self._cache[key] = bars
        return bars

    def history(self, symbol: str, start: date, end: date) -> PriceHistory:
        bars = [b for b in self._path(symbol) if start <= b.day <= min(end, self.today)]
        return PriceHistory(symbol=symbol, bars=bars, provenance=self._prov())

    def _spot(self, symbol: str) -> float:
        return self._path(symbol)[-1].close

    def quote(self, symbol: str) -> Quote:
        s = self._spot(symbol)
        return Quote(symbol=symbol, last=s, bid=round(s - 0.01, 2), ask=round(s + 0.01, 2), provenance=self._prov())

    def expirations(self, symbol: str) -> list[date]:
        # Weekly Fridays out to ~90 days.
        d = self.today + timedelta(days=(4 - self.today.weekday()) % 7 or 7)
        out = []
        while (d - self.today).days <= 90:
            out.append(d)
            d += timedelta(days=7)
        return out

    def chain(self, symbol: str, expiry: date) -> list[OptionQuote]:
        S = self._spot(symbol)
        T = max((expiry - self.today).days, 1) / 365
        step = 1 if S < 150 else 5
        center = round(S / step) * step
        out = []
        for i in range(-10, 11):
            K = center + i * step
            iv = 0.25 + 0.10 * abs(math.log(K / S))  # simple synthetic smile
            for kind in ("call", "put"):
                g = bs_greeks(kind, S, K, T, self.r, iv)
                half = max(0.02, g.price * 0.03)
                bid = round(max(g.price - half, 0.0), 2)
                out.append(OptionQuote(
                    occ_symbol=f"{symbol}{expiry:%y%m%d}{kind[0].upper()}{int(K*1000):08d}", underlying=symbol,
                    kind=kind, strike=K, expiry=expiry, bid=bid, ask=round(g.price + half, 2),
                    volume=500, open_interest=2000, iv=iv, delta=g.delta, gamma=g.gamma,
                    theta=g.theta, vega=g.vega, provenance=self._prov(),
                ))
        return out
