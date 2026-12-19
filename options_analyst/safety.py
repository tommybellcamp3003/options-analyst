"""Paper-only enforcement (spec section 2 and 28).

This module is the ONLY place the system makes outbound HTTP requests to
market-data providers. It enforces, in code:

1. Read-only: only GET requests are allowed.
2. Host allowlist: only explicitly allowed hosts (Tradier *sandbox*, never
   the production brokerage host).
3. Path allowlist: only market-data paths; anything touching accounts,
   orders, trading or watchlist mutation is blocked.
4. No live-trading credentials: a key labelled as a live/production key is
   refused at startup.

There is deliberately no order-placement code anywhere in this repository.
A test (tests/test_safety.py) scans the source tree to keep it that way.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

import httpx

from .audit import audit


class BlockedRequest(PermissionError):
    """Raised when code attempts a request the paper-only policy forbids."""


# host -> allowed path prefixes (read-only market data only)
ALLOWED: dict[str, tuple[str, ...]] = {
    "sandbox.tradier.com": ("/v1/markets/",),
    "fred.stlouisfed.org": ("/graph/fredgraph.csv",),   # free macro series (VIX, rates)
    "stooq.com": ("/q/d/l/",),                          # free daily stock history CSV (fallback)
    # Phase 3 free intelligence sources (read-only public feeds)
    "www.federalreserve.gov": ("/feeds/",),
    "www.bls.gov": ("/feed/",),
    "www.sec.gov": ("/files/company_tickers.json", "/news/pressreleases.rss"),
    "data.sec.gov": ("/submissions/",),
    "api.stocktwits.com": ("/api/2/streams/symbol/",),
    "www.cnbc.com": ("/id/",),
    "rss.nytimes.com": ("/services/xml/rss/",),
    # Earnings dates (free key). Calendar endpoint only.
    "finnhub.io": ("/api/v1/calendar/earnings",),
    # Free official files: Treasury yield curve (risk-free rate) and Cboe VIX history.
    "home.treasury.gov": ("/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/",),
    "cdn-api.cboe.com": ("/api/global/us_indices/daily_prices/",),
    # Free positioning data: FINRA daily short volume, CFTC weekly futures positioning.
    "cdn.finra.org": ("/equity/regsho/daily/",),
    "publicreporting.cftc.gov": ("/resource/gpe5-46if.json",),
}

# Defence in depth: even on an allowed host these fragments are always blocked.
FORBIDDEN_PATH = re.compile(r"/(orders?|accounts?|trading|positions|oauth|user)(/|$)", re.I)
PRODUCTION_BROKER_HOSTS = {"api.tradier.com", "stream.tradier.com"}


def check_url(method: str, url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    if method.upper() != "GET":
        raise BlockedRequest(f"Only GET is allowed (got {method}); this system never sends orders")
    if parsed.scheme != "https":
        raise BlockedRequest("Only HTTPS requests are allowed")
    if host in PRODUCTION_BROKER_HOSTS:
        raise BlockedRequest(f"{host} is a production brokerage host; only the sandbox is permitted")
    if host not in ALLOWED:
        raise BlockedRequest(f"Host {host!r} is not on the read-only allowlist")
    if FORBIDDEN_PATH.search(path):
        raise BlockedRequest(f"Path {path!r} touches accounts/orders and is blocked")
    if not any(path.startswith(p) for p in ALLOWED[host]):
        raise BlockedRequest(f"Path {path!r} is not an allowed market-data path")


class SafeClient:
    """A thin httpx wrapper that checks every request against the policy."""

    def __init__(self, headers: dict[str, str] | None = None, timeout: float = 15.0,
                 transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(headers=headers or {}, timeout=timeout, transport=transport,
                                    event_hooks={"request": [self._hook]})

    @staticmethod
    def _hook(request: httpx.Request) -> None:
        # Runs on every request, including redirects, so a redirect cannot escape the allowlist.
        try:
            check_url(request.method, str(request.url))
        except BlockedRequest as exc:
            audit("safety.blocked", {"method": request.method, "url": str(request.url), "reason": str(exc)})
            raise

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        check_url("GET", url)
        return self._client.get(url, params=params)

    def close(self) -> None:
        self._client.close()


def assert_sandbox_credentials(base_url: str, token: str | None) -> None:
    """Refuse configurations that point at a production brokerage."""
    host = (urlparse(base_url).hostname or "").lower()
    if host in PRODUCTION_BROKER_HOSTS:
        raise BlockedRequest("TRADIER_BASE_URL points at production; set it to https://sandbox.tradier.com")
    if token and token.lower().startswith(("live", "prod")):
        raise BlockedRequest("Credential looks like a live-trading token; only sandbox tokens are accepted")
