"""Paper-only enforcement tests (spec 2, 28, 33: brokerage endpoint restrictions)."""
import re
from pathlib import Path

import httpx
import pytest

from options_analyst.data.providers import TradierSandboxProvider
from options_analyst.safety import BlockedRequest, SafeClient, assert_sandbox_credentials, check_url

OK = "https://sandbox.tradier.com/v1/markets/quotes"


def test_market_data_get_allowed():
    check_url("GET", OK)


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_non_get_blocked(method):
    with pytest.raises(BlockedRequest):
        check_url(method, OK)


@pytest.mark.parametrize("url", [
    "https://sandbox.tradier.com/v1/accounts/VA000/orders",
    "https://sandbox.tradier.com/v1/accounts/VA000/positions",
    "https://sandbox.tradier.com/v1/user/profile",
    "https://sandbox.tradier.com/v1/markets/../accounts/x/orders",
    "https://api.tradier.com/v1/markets/quotes",          # production host
    "https://example.com/v1/markets/quotes",              # not allowlisted
    "http://sandbox.tradier.com/v1/markets/quotes",       # not https
])
def test_dangerous_urls_blocked(url):
    with pytest.raises(BlockedRequest):
        check_url("GET", url)


def test_production_config_refused():
    with pytest.raises(BlockedRequest):
        assert_sandbox_credentials("https://api.tradier.com", "abc")
    with pytest.raises(BlockedRequest):
        TradierSandboxProvider("tok", base_url="https://api.tradier.com")


def test_redirect_to_order_endpoint_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "a.jsonl"))

    def handler(request: httpx.Request):
        if request.url.path.startswith("/v1/markets"):
            return httpx.Response(302, headers={"Location": "https://sandbox.tradier.com/v1/accounts/X/orders"})
        return httpx.Response(200, json={})

    c = SafeClient(transport=httpx.MockTransport(handler))
    c._client.follow_redirects = True
    with pytest.raises(BlockedRequest):
        c.get(OK)
    assert "safety.blocked" in (tmp_path / "a.jsonl").read_text()


def test_no_order_placement_code_in_repository():
    """Guard against anyone adding order-sending code later."""
    root = Path(__file__).resolve().parent.parent / "options_analyst"
    pattern = re.compile(r"(\.post|\.put|\.delete|\.patch)\(|/orders|place_order|submit_order", re.I)
    offenders = []
    for f in root.rglob("*.py"):
        if f.name == "safety.py":
            continue  # the guard itself names the forbidden fragments
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if pattern.search(line) and "app.post" not in line:
                offenders.append(f"{f.name}:{i}: {line.strip()}")
    assert offenders == []


def test_tradier_adapter_parses_and_stamps(monkeypatch, tmp_path):
    monkeypatch.setenv("OA_AUDIT_LOG", str(tmp_path / "a.jsonl"))
    payload = {"options": {"option": [{
        "symbol": "SPY270115C00600000", "underlying": "SPY", "option_type": "call", "strike": 600,
        "expiration_date": "2027-01-15", "bid": 10.0, "ask": 10.4, "volume": 100, "open_interest": 5000,
        "contract_size": 100, "bid_date": 1764900000000, "ask_date": 1764900000000,
        "greeks": {"delta": 0.52, "gamma": 0.01, "theta": -0.2, "vega": 0.8, "mid_iv": 0.18}}]}}
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=payload)

    p = TradierSandboxProvider("sandbox-token", transport=httpx.MockTransport(handler))
    from datetime import date
    ch = p.chain("SPY", date(2027, 1, 15))
    assert ch[0].iv == 0.18 and ch[0].provenance.label == "DELAYED"
    assert seen[0].method == "GET" and seen[0].url.host == "sandbox.tradier.com"
    assert seen[0].headers["Authorization"] == "Bearer sandbox-token"
