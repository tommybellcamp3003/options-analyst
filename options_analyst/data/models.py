"""Typed market-data records. Every record carries its source and three
timestamps so freshness and look-ahead can be checked:

- ``as_of``: when the market observation happened (provider timestamp)
- ``ingested_at``: when this system received it
- ``available_at``: when the information became publicly available (used by
  backtests to prevent look-ahead; equals ``as_of`` for delayed market data)
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

DataLabel = Literal["LIVE_SANDBOX", "DELAYED", "HISTORICAL", "SYNTHETIC_FIXTURE"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Provenance(BaseModel):
    source: str
    label: DataLabel
    as_of: datetime
    ingested_at: datetime = Field(default_factory=utcnow)
    available_at: datetime | None = None
    delayed_minutes: int | None = None


class Quote(BaseModel):
    symbol: str
    last: float | None
    bid: float | None
    ask: float | None
    prev_close: float | None = None
    volume: int | None = None
    provenance: Provenance


class OptionQuote(BaseModel):
    occ_symbol: str
    underlying: str
    kind: Literal["call", "put"]
    strike: float
    expiry: date
    bid: float | None
    ask: float | None
    last: float | None = None
    volume: int | None = None
    open_interest: int | None = None
    iv: float | None = None
    delta: float | None = None
    gamma: float | None = None
    theta: float | None = None
    vega: float | None = None
    multiplier: int = 100
    provenance: Provenance

    @property
    def mid(self) -> float | None:
        if self.bid is None or self.ask is None:
            return None
        return (self.bid + self.ask) / 2

    @property
    def spread_pct(self) -> float | None:
        m = self.mid
        if not m:
            return None
        return (self.ask - self.bid) / m  # type: ignore[operator]


class Bar(BaseModel):
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: int | None = None


class PriceHistory(BaseModel):
    symbol: str
    bars: list[Bar]
    provenance: Provenance
