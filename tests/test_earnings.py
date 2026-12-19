from datetime import date

import httpx
import pytest

from options_analyst.data.earnings import fetch_earnings, parse
from options_analyst.safety import BlockedRequest, check_url

TODAY = date(2026, 12, 19)


def _transport(calls):
    def handler(request: httpx.Request) -> httpx.Response:
        sym = request.url.params["symbol"]
        calls.append(sym)
        rows = {"AAPL": [{"symbol": "AAPL", "date": "2027-01-27", "hour": "amc"}]}.get(sym, [])
        return httpx.Response(200, json={"earningsCalendar": rows})
    return httpx.MockTransport(handler)


def test_fetch_one_call_per_stock_skips_etfs():
    calls = []
    ev = fetch_earnings("k", ["SPY", "AAPL", "MSFT"], today=TODAY, transport=_transport(calls), cache=None)
    assert sorted(calls) == ["AAPL", "MSFT"]
    assert [(e.symbol, e.day, e.status, e.note) for e in ev] == [
        ("AAPL", date(2027, 1, 27), "ESTIMATED", "after market close")]


def test_failure_returns_empty_so_earnings_stay_unknown():
    t = httpx.MockTransport(lambda r: httpx.Response(401, json={"error": "Invalid API key"}))
    assert fetch_earnings("bad", ["AAPL"], today=TODAY, transport=t, cache=None) == []


def test_cache_reused(tmp_path):
    calls = []
    cache = tmp_path / "e.json"
    fetch_earnings("k", ["AAPL"], today=TODAY, transport=_transport(calls), cache=cache)
    fetch_earnings("k", ["AAPL"], today=TODAY, transport=_transport(calls), cache=cache)
    assert calls == ["AAPL"]


def test_parse_ignores_other_symbols_and_bad_dates():
    p = {"earningsCalendar": [{"symbol": "XYZ", "date": "2027-01-01"}, {"symbol": "AAPL", "date": "soon"}]}
    assert parse(p, ["AAPL"]) == []


def test_only_calendar_path_allowed_on_finnhub():
    check_url("GET", "https://finnhub.io/api/v1/calendar/earnings")
    with pytest.raises(BlockedRequest):
        check_url("GET", "https://finnhub.io/api/v1/quote")
