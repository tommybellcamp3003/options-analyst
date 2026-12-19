"""Settings, read from environment variables (or a local .env file that is
git-ignored). Secrets are never written to the repository or the logs."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_UNIVERSE = ["SPY", "QQQ", "IWM", "DIA", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "JPM"]
SECTORS = {"SPY": "index", "QQQ": "index", "IWM": "index", "DIA": "index", "AAPL": "tech", "MSFT": "tech",
           "NVDA": "semis", "AMZN": "consumer", "META": "communication", "GOOGL": "communication",
           "TSLA": "consumer", "JPM": "financials"}


def _load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class Settings:
    tradier_token: str | None = None
    tradier_base_url: str = "https://sandbox.tradier.com"
    risk_free_rate: float = 0.04
    universe: list[str] = field(default_factory=lambda: list(DEFAULT_UNIVERSE))
    starting_paper_equity: float = 100_000.0
    data_provider: str = "auto"  # auto | tradier | yahoo | fixture
    finnhub_key: str | None = None
    rate_source: str = "fixed default"

    @property
    def data_mode(self) -> str:
        choice = self.data_provider
        if choice == "auto":
            if self.tradier_token:
                return "TRADIER_SANDBOX"
            try:
                import yfinance  # noqa: F401
                return "YAHOO_UNOFFICIAL"
            except ImportError:
                return "SYNTHETIC_FIXTURE"
        return {"tradier": "TRADIER_SANDBOX", "yahoo": "YAHOO_UNOFFICIAL"}.get(choice, "SYNTHETIC_FIXTURE")


def load_settings() -> Settings:
    _load_dotenv()
    uni = os.environ.get("OA_UNIVERSE")
    return Settings(
        tradier_token=os.environ.get("TRADIER_SANDBOX_TOKEN") or None,
        tradier_base_url=os.environ.get("TRADIER_BASE_URL", "https://sandbox.tradier.com"),
        risk_free_rate=float(os.environ.get("OA_RISK_FREE_RATE", "0.04")),
        universe=[s.strip().upper() for s in uni.split(",")] if uni else list(DEFAULT_UNIVERSE),
        starting_paper_equity=float(os.environ.get("OA_PAPER_EQUITY", "100000")),
        data_provider=os.environ.get("OA_DATA_PROVIDER", "auto").lower(),
        finnhub_key=os.environ.get("FINNHUB_API_KEY") or None,
    )


def make_provider(settings: Settings):
    from .data.providers import FixtureProvider, TradierSandboxProvider

    mode = settings.data_mode
    if mode == "TRADIER_SANDBOX":
        return TradierSandboxProvider(settings.tradier_token or "", settings.tradier_base_url)
    if mode == "YAHOO_UNOFFICIAL":
        from .data.yahoo import YahooProvider

        return YahooProvider(rate=settings.risk_free_rate)
    return FixtureProvider(r=settings.risk_free_rate)
