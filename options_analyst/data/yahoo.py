"""Yahoo Finance provider via the open-source ``yfinance`` library.

No signup or key. IMPORTANT caveats (shown on the dashboard too):
- Unofficial: Yahoo does not publish or support this API. It can change or
  rate-limit without notice, so failures are reported, never papered over.
- Yahoo's terms allow personal, non-commercial use only.
- Option quotes are delayed; Yahoo's implied volatility can be stale or
  wrong on illiquid strikes. Greeks are computed here with our tested engine
  from Yahoo's IV; the Data Quality Controller flags impossible values.
- Yahoo is a data-only service with no trading capability. yfinance manages
  Yahoo's cookie handshake itself, so its requests do not pass through
  safety.SafeClient; the "no order code" repository test still applies.
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone

from ..engine.pricing import bs_greeks
from .models import Bar, OptionQuote, PriceHistory, Provenance, Quote
from .providers import MarketDataProvider, ProviderUnavailable

NY_CLOSE = time(21, 0)  # 4pm New York in UTC (approx; DST shifts by 1h)


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _int(x) -> int | None:
    v = _num(x)
    return None if v is None else int(v)


class YahooProvider(MarketDataProvider):
    name = "yahoo_finance_unofficial"

    def __init__(self, rate: float = 0.04, yf_module=None):
        if yf_module is None:
            try:
                import yfinance as yf_module  # type: ignore[no-redef]
            except ImportError as exc:
                raise ProviderUnavailable("yfinance is not installed: pip install yfinance") from exc
        self.yf = yf_module
        self.rate = rate

    def _t(self, symbol: str):
        return self.yf.Ticker(symbol)

    @staticmethod
    def _prov(as_of: datetime, label: str = "DELAYED") -> Provenance:
        as_of = min(as_of, datetime.now(timezone.utc))
        return Provenance(source=YahooProvider.name, label=label, as_of=as_of, available_at=as_of,  # type: ignore[arg-type]
                          delayed_minutes=15)

    def history(self, symbol: str, start: date, end: date) -> PriceHistory:
        df = self._t(symbol).history(start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                                     interval="1d", auto_adjust=False, actions=False)
        if df is None or len(df) == 0:
            raise ProviderUnavailable(f"Yahoo returned no history for {symbol}")
        bars = []
        for idx, row in df.iterrows():
            o, h, l, c = (_num(row.get(k)) for k in ("Open", "High", "Low", "Close"))
            if None in (o, h, l, c):
                continue  # missing stays missing
            bars.append(Bar(day=idx.date(), open=o, high=h, low=l, close=c, volume=_int(row.get("Volume"))))
        if not bars:
            raise ProviderUnavailable(f"Yahoo history for {symbol} had no complete rows")
        last = datetime.combine(bars[-1].day, NY_CLOSE, tzinfo=timezone.utc)
        return PriceHistory(symbol=symbol, bars=bars, provenance=self._prov(last, "HISTORICAL"))

    def quote(self, symbol: str) -> Quote:
        h = self.history(symbol, date.today() - timedelta(days=10), date.today())
        last = h.bars[-1]
        prev = h.bars[-2].close if len(h.bars) > 1 else None
        return Quote(symbol=symbol, last=last.close, bid=None, ask=None, prev_close=prev, volume=last.volume,
                     provenance=self._prov(datetime.combine(last.day, NY_CLOSE, tzinfo=timezone.utc)))

    def news(self, symbol: str) -> list:
        """Raw yfinance headline list (shape varies by yfinance version; see intel.news.parse_yahoo_news)."""
        return list(getattr(self._t(symbol), "news", None) or [])

    def expirations(self, symbol: str) -> list[date]:
        return [date.fromisoformat(s) for s in (self._t(symbol).options or [])]

    def chain(self, symbol: str, expiry: date) -> list[OptionQuote]:
        t = self._t(symbol)
        oc = t.option_chain(expiry.isoformat())
        S = self.quote(symbol).last
        today = date.today()
        T = max((expiry - today).days, 0) / 365
        out: list[OptionQuote] = []
        for kind, df in (("call", oc.calls), ("put", oc.puts)):
            for _, r in df.iterrows():
                ts = r.get("lastTradeDate")
                as_of = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else datetime.now(timezone.utc)
                if as_of.tzinfo is None:
                    as_of = as_of.replace(tzinfo=timezone.utc)
                iv = _num(r.get("impliedVolatility"))
                K = float(r["strike"])
                greeks = None
                if iv and 0 < iv < 5 and S and T > 0:
                    greeks = bs_greeks(kind, S, K, T, self.rate, iv)  # type: ignore[arg-type]
                out.append(OptionQuote(
                    occ_symbol=str(r["contractSymbol"]), underlying=symbol, kind=kind, strike=K, expiry=expiry,
                    bid=_num(r.get("bid")), ask=_num(r.get("ask")), last=_num(r.get("lastPrice")),
                    volume=_int(r.get("volume")), open_interest=_int(r.get("openInterest")), iv=iv,
                    delta=greeks.delta if greeks else None, gamma=greeks.gamma if greeks else None,
                    theta=greeks.theta if greeks else None, vega=greeks.vega if greeks else None,
                    provenance=self._prov(as_of),
                ))
        return out
