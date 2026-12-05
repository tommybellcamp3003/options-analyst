"""Data Quality Controller (spec 9B). Checks records and returns issues.
Any ERROR-level issue quarantines the record: downstream signals must not
use it. Missing data stays missing; nothing here fills gaps."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from .models import OptionQuote, PriceHistory, Quote

Severity = Literal["WARN", "ERROR"]


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    detail: str


@dataclass
class QualityReport:
    subject: str
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not any(i.severity == "ERROR" for i in self.issues)

    def as_dict(self) -> dict:
        return {"subject": self.subject, "ok": self.ok, "issues": [i.__dict__ for i in self.issues]}


def _ts_checks(as_of: datetime, now: datetime, max_age: timedelta) -> list[Issue]:
    issues = []
    if as_of > now + timedelta(minutes=1):
        issues.append(Issue("FUTURE_TIMESTAMP", "ERROR", f"as_of {as_of.isoformat()} is in the future (look-ahead)"))
    elif now - as_of > max_age:
        issues.append(Issue("STALE", "WARN", f"data is {now - as_of} old"))
    return issues


def check_quote(q: Quote, now: datetime | None = None, max_age: timedelta = timedelta(days=4)) -> QualityReport:
    now = now or datetime.now(timezone.utc)
    issues = _ts_checks(q.provenance.as_of, now, max_age)
    if q.last is None:
        issues.append(Issue("MISSING_PRICE", "ERROR", "no last price"))
    elif q.last <= 0:
        issues.append(Issue("IMPOSSIBLE_PRICE", "ERROR", f"last={q.last}"))
    if q.bid is not None and q.ask is not None and q.bid > q.ask:
        issues.append(Issue("CROSSED_MARKET", "ERROR", f"bid {q.bid} > ask {q.ask}"))
    return QualityReport(q.symbol, issues)


def check_option(o: OptionQuote, today: date, now: datetime | None = None,
                 max_spread_pct: float = 0.25, max_age: timedelta = timedelta(days=4)) -> QualityReport:
    now = now or datetime.now(timezone.utc)
    issues = _ts_checks(o.provenance.as_of, now, max_age)
    if o.expiry < today:
        issues.append(Issue("EXPIRED_CONTRACT", "ERROR", f"expired {o.expiry}"))
    if o.bid is None or o.ask is None:
        issues.append(Issue("MISSING_QUOTE", "ERROR", "bid or ask missing"))
    else:
        if o.bid < 0 or o.ask < 0:
            issues.append(Issue("IMPOSSIBLE_PRICE", "ERROR", "negative bid/ask"))
        if o.bid > o.ask:
            issues.append(Issue("CROSSED_MARKET", "ERROR", f"bid {o.bid} > ask {o.ask}"))
        if o.ask == 0:
            issues.append(Issue("NO_OFFER", "ERROR", "ask is zero"))
        sp = o.spread_pct
        if sp is not None and sp > max_spread_pct:
            issues.append(Issue("WIDE_SPREAD", "WARN", f"spread {sp:.0%} of mid"))
    if o.iv is None:
        issues.append(Issue("MISSING_IV", "WARN", "no implied volatility from provider"))
    elif not 0 < o.iv < 5:
        issues.append(Issue("IMPOSSIBLE_IV", "ERROR", f"iv={o.iv}"))
    if o.delta is not None and not -1.0001 <= o.delta <= 1.0001:
        issues.append(Issue("IMPOSSIBLE_DELTA", "ERROR", f"delta={o.delta}"))
    if o.open_interest is not None and o.open_interest < 0:
        issues.append(Issue("IMPOSSIBLE_OI", "ERROR", f"open_interest={o.open_interest}"))
    if o.multiplier != 100:
        issues.append(Issue("NONSTANDARD_MULTIPLIER", "WARN", f"multiplier {o.multiplier}: possible corporate action"))
    return QualityReport(o.occ_symbol, issues)


def check_history(h: PriceHistory, max_jump: float = 0.35) -> QualityReport:
    issues: list[Issue] = []
    seen = set()
    prev = None
    for b in h.bars:
        if b.day in seen:
            issues.append(Issue("DUPLICATE_BAR", "ERROR", str(b.day)))
        seen.add(b.day)
        if min(b.open, b.high, b.low, b.close) <= 0:
            issues.append(Issue("IMPOSSIBLE_PRICE", "ERROR", str(b.day)))
        if b.high < max(b.open, b.close) - 1e-9 or b.low > min(b.open, b.close) + 1e-9:
            issues.append(Issue("BAD_OHLC", "ERROR", f"{b.day}: high/low inconsistent"))
        if prev and prev.day >= b.day:
            issues.append(Issue("OUT_OF_ORDER", "ERROR", f"{prev.day} then {b.day}"))
        if prev and abs(b.close / prev.close - 1) > max_jump:
            issues.append(Issue("PRICE_JUMP", "WARN", f"{b.day}: {b.close / prev.close - 1:+.0%} (split?)"))
        prev = b
    if len(h.bars) == 0:
        issues.append(Issue("NO_DATA", "ERROR", "empty history"))
    return QualityReport(h.symbol, issues)
