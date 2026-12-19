"""Events Calendar (Agent 13): flags scheduled events inside a holding window.

Events come from data_seed/events.csv (each row cites its source and whether
the date is CONFIRMED or ESTIMATED) plus earnings dates from a provider when
one is configured. Unknown is reported as unknown, never guessed."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

SEED = Path(__file__).resolve().parent.parent / "data_seed" / "events.csv"


@dataclass(frozen=True)
class Event:
    day: date
    kind: str          # FOMC | CPI | JOBS | EARNINGS | DIVIDEND | OPEX | ...
    symbol: str        # "*" = market-wide
    status: str        # CONFIRMED | ESTIMATED | TENTATIVE
    source: str
    note: str = ""


def load_events(path: Path = SEED) -> list[Event]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return [Event(date.fromisoformat(r["date"]), r["kind"], r["symbol"], r["status"], r["source"], r.get("note", ""))
                for r in csv.DictReader(fh)]


def monthly_opex(year: int, month: int) -> date:
    """Third Friday of the month (standard monthly options expiration).
    Exchange holidays can move it; treat as ESTIMATED."""
    d = date(year, month, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


class EventCalendar:
    def __init__(self, events: list[Event] | None = None):
        self.events = sorted(events if events is not None else load_events(), key=lambda e: e.day)

    @classmethod
    def for_settings(cls, settings, today: date | None = None) -> "EventCalendar":
        """Seeded events plus Finnhub earnings dates when FINNHUB_API_KEY is set.
        A Finnhub failure leaves earnings UNKNOWN; it never stops the app."""
        events = load_events()
        if getattr(settings, "finnhub_key", None):
            from .data.earnings import fetch_earnings
            events += fetch_earnings(settings.finnhub_key, settings.universe, today=today)
        return cls(events)

    def between(self, start: date, end: date, symbol: str | None = None) -> list[Event]:
        return [e for e in self.events if start <= e.day <= end and (symbol is None or e.symbol in ("*", symbol))]

    def warnings_for(self, symbol: str, start: date, end: date) -> list[str]:
        out = []
        for e in self.between(start, end, symbol):
            out.append(f"{e.kind} on {e.day.isoformat()} ({e.status.lower()}) falls inside the holding window")
        has_earn_source = any(e.kind == "EARNINGS" and e.symbol == symbol for e in self.events)
        if symbol not in ("SPY", "QQQ", "IWM", "DIA") and not has_earn_source:
            out.append(f"Earnings date for {symbol} is UNKNOWN (no earnings source configured yet)")
        return out
