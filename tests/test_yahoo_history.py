"""Yahoo provider and free-history parsers, tested offline with fakes
(no network). Live verification happens on the owner's machine."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from options_analyst.data.history import HistoryCache, parse_fred_csv, parse_ohlc_csv
from options_analyst.data.providers import FixtureProvider, ProviderUnavailable
from options_analyst.data.quality import check_option
from options_analyst.data.yahoo import YahooProvider


class FakeTicker:
    def __init__(self, sym):
        self.sym = sym
        self.options = ("2027-01-15",)

    def history(self, start, end, **kw):
        days = pd.bdate_range(date.today() - timedelta(days=9), date.today())
        n = len(days)
        return pd.DataFrame({"Open": [100.0] * n, "High": [101.0] * n, "Low": [99.0] * n,
                             "Close": [100.0 + i for i in range(n)], "Volume": [1e6] * n}, index=days)

    def option_chain(self, exp):
        ts = pd.Timestamp(datetime.now(timezone.utc) - timedelta(hours=1))
        row = lambda k, iv: {"contractSymbol": f"{self.sym}270115C{int(k*1000):08d}", "strike": k, "bid": 5.0,  # noqa: E731
                             "ask": 5.2, "lastPrice": 5.1, "volume": 10, "openInterest": 500,
                             "impliedVolatility": iv, "lastTradeDate": ts}
        calls = pd.DataFrame([row(100, 0.22), row(110, float("nan"))])
        puts = pd.DataFrame([row(95, 0.25)])
        return SimpleNamespace(calls=calls, puts=puts)


FAKE_YF = SimpleNamespace(Ticker=FakeTicker)


def test_yahoo_history_and_quote():
    p = YahooProvider(yf_module=FAKE_YF)
    h = p.history("SPY", date.today() - timedelta(days=9), date.today())
    assert h.bars and h.provenance.source == "yahoo_finance_unofficial"
    q = p.quote("SPY")
    assert q.last == h.bars[-1].close and q.provenance.as_of <= datetime.now(timezone.utc)


def test_yahoo_chain_computes_greeks_and_keeps_missing_iv_missing():
    p = YahooProvider(yf_module=FAKE_YF)
    ch = p.chain("SPY", date(2027, 1, 15))
    assert len(ch) == 3
    good = next(o for o in ch if o.strike == 100)
    assert good.delta is not None and 0 < good.delta < 1
    missing = next(o for o in ch if o.strike == 110)
    assert missing.iv is None and missing.delta is None
    assert "MISSING_IV" in [i.code for i in check_option(missing, date.today()).issues]


def test_yahoo_missing_library_is_reported(monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "yfinance":
            raise ImportError("nope")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(ProviderUnavailable):
        YahooProvider()


def test_parse_fred_skips_missing():
    d = parse_fred_csv("observation_date,VIXCLS\n2026-12-01,19.26\n2026-12-02,\n2026-12-03,18.46\n")
    assert d == {date(2026, 12, 1): 19.26, date(2026, 12, 3): 18.46}


def test_parse_ohlc_rejects_empty():
    with pytest.raises(ProviderUnavailable):
        parse_ohlc_csv("No data")


def test_history_cache_is_raw_and_reused(tmp_path):
    cache = HistoryCache(tmp_path)
    src = FixtureProvider(today=date(2026, 12, 4))
    h1 = cache.price_history("SPY", date(2020, 1, 1), date(2026, 12, 4), [src])
    h2 = cache.price_history("SPY", date(2021, 1, 1), date(2021, 12, 31), [])  # served from disk
    assert h1.provenance.label == "SYNTHETIC_FIXTURE" == h2.provenance.label
    assert h2.bars[0].day.year == 2021
    assert len(list((tmp_path / "prices" / "SPY").glob("*.csv"))) == 1


class CountingTicker(FakeTicker):
    calls = 0

    def history(self, start, end, **kw):
        CountingTicker.calls += 1
        return super().history(start, end, **kw)

    def option_chain(self, exp):
        CountingTicker.calls += 1
        return super().option_chain(exp)


def test_yahoo_cache_reuses_answers_and_expires():
    CountingTicker.calls = 0
    now = [0.0]
    p = YahooProvider(yf_module=SimpleNamespace(Ticker=CountingTicker), cache_seconds=300, clock=lambda: now[0])
    today = date.today()
    p.history("SPY", today - timedelta(days=420), today)
    p.quote("SPY")                                   # served from the cached 420-day window
    p.history("SPY", today - timedelta(days=30), today)
    for _ in range(3):
        p.chain("SPY", date(2027, 1, 15))            # chain fetched once; its spot price comes from cache
    p.expirations("SPY"), p.expirations("SPY")
    assert CountingTicker.calls == 2 and p.fetches == 3
    now[0] = 301.0                                   # after the TTL a fresh answer is fetched
    p.quote("SPY")
    assert CountingTicker.calls == 3


def test_yahoo_cache_can_be_turned_off():
    CountingTicker.calls = 0
    p = YahooProvider(yf_module=SimpleNamespace(Ticker=CountingTicker), cache_seconds=0)
    p.quote("SPY"), p.quote("SPY")
    assert CountingTicker.calls == 2


def test_yahoo_requests_are_spaced_out(monkeypatch):
    import time
    monkeypatch.setenv("OA_YAHOO_MIN_INTERVAL", "0.05")
    p = YahooProvider(yf_module=SimpleNamespace(Ticker=CountingTicker), cache_seconds=0)
    t0 = time.monotonic()
    for _ in range(4):
        p.expirations("SPY")
    assert time.monotonic() - t0 >= 0.15
