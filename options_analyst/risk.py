"""Risk Manager (Agent 11): deterministic, independent veto authority.

Given a proposed hypothetical position and the current paper portfolio, it
returns APPROVED or VETOED with every reason. No other component can
override a veto. Limits are the spec's provisional defaults and are
configurable (owner may only make them stricter via settings)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .engine.payoff import Position


@dataclass(frozen=True)
class RiskLimits:
    normal_risk_per_idea: float = 0.01   # 0.5-1% normal
    absolute_risk_per_idea: float = 0.02  # hard cap 2%
    aggregate_open_risk: float = 0.05
    single_ticker_risk: float = 0.02
    correlated_sector_risk: float = 0.03
    max_spread_pct: float = 0.25          # liquidity: max bid/ask width as % of mid
    min_open_interest: int = 100
    min_dte: int = 14                     # swing holds of 2-8 weeks need time
    max_dte: int = 120
    allow_undefined_risk_selling: bool = False  # spec: prohibited


@dataclass
class OpenRisk:
    ticker: str
    sector: str
    max_loss: float


@dataclass
class RiskDecision:
    approved: bool
    max_loss: float
    risk_fraction: float
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "decision": "APPROVED" if self.approved else "VETOED",
            "max_loss": None if math.isinf(self.max_loss) else round(self.max_loss, 2),
            "risk_fraction": None if math.isinf(self.risk_fraction) else round(self.risk_fraction, 5),
            "reasons": self.reasons, "warnings": self.warnings,
        }


def has_naked_short(pos: Position) -> bool:
    """True if any short option is not covered by a long of the same type and
    expiry (or, for calls, by long stock). Covered = defined-risk vertical."""
    for kind in ("call", "put"):
        for exp in pos.expiries:
            short = -sum(l.quantity for l in pos.option_legs if l.kind == kind and l.expiry == exp and l.quantity < 0)
            long_ = sum(l.quantity for l in pos.option_legs if l.kind == kind and l.expiry == exp and l.quantity > 0)
            if kind == "call":
                long_ += sum(l.quantity for l in pos.legs if l.kind == "stock" and l.quantity > 0) // pos.multiplier
            if short > long_:
                return True
    return False


class RiskManager:
    def __init__(self, limits: RiskLimits | None = None):
        self.limits = limits or RiskLimits()

    def evaluate(
        self, pos: Position, ticker: str, sector: str, equity: float, open_risk: list[OpenRisk],
        dte: int | None = None, spread_pcts: list[float] | None = None, open_interests: list[int] | None = None,
        event_warnings: list[str] | None = None,
    ) -> RiskDecision:
        L = self.limits
        reasons: list[str] = []
        warnings: list[str] = list(event_warnings or [])
        if equity <= 0:
            return RiskDecision(False, math.inf, math.inf, ["Paper equity must be positive"])

        if has_naked_short(pos) and not L.allow_undefined_risk_selling:
            reasons.append("Undefined-risk selling (naked short option) is prohibited")
        try:
            max_loss = pos.max_loss()
        except ValueError as exc:
            max_loss = math.inf
            reasons.append(f"Cannot compute contractual max loss: {exc}")
        if math.isinf(max_loss):
            if "Undefined-risk" not in " ".join(reasons):
                reasons.append("Max loss is unlimited")
            return RiskDecision(False, max_loss, math.inf, reasons, warnings)

        frac = max_loss / equity
        if frac > L.absolute_risk_per_idea:
            reasons.append(f"Risk {frac:.2%} of equity exceeds absolute cap {L.absolute_risk_per_idea:.0%}")
        elif frac > L.normal_risk_per_idea:
            warnings.append(f"Risk {frac:.2%} is above the normal {L.normal_risk_per_idea:.0%} level")

        agg = sum(o.max_loss for o in open_risk) + max_loss
        if agg / equity > L.aggregate_open_risk:
            reasons.append(f"Aggregate open risk would be {agg / equity:.2%} (> {L.aggregate_open_risk:.0%})")
        tick = sum(o.max_loss for o in open_risk if o.ticker == ticker) + max_loss
        if tick / equity > L.single_ticker_risk:
            reasons.append(f"{ticker} risk would be {tick / equity:.2%} (> {L.single_ticker_risk:.0%})")
        sec = sum(o.max_loss for o in open_risk if o.sector == sector) + max_loss
        if sec / equity > L.correlated_sector_risk:
            reasons.append(f"Sector '{sector}' risk would be {sec / equity:.2%} (> {L.correlated_sector_risk:.0%})")

        if dte is not None:
            if dte < L.min_dte:
                reasons.append(f"{dte} days to expiry is below the {L.min_dte}-day minimum for swing holds")
            elif dte > L.max_dte:
                warnings.append(f"{dte} days to expiry exceeds {L.max_dte}; capital tied up longer than the hold")
        for sp in spread_pcts or []:
            if sp > L.max_spread_pct:
                reasons.append(f"Bid/ask spread {sp:.0%} of mid exceeds {L.max_spread_pct:.0%}: too illiquid")
                break
        for oi in open_interests or []:
            if oi < L.min_open_interest:
                warnings.append(f"Open interest {oi} below {L.min_open_interest}")
                break
        if any(l.quantity < 0 for l in pos.option_legs):
            warnings.append("Short legs can be assigned early (American style); max loss assumes held to expiry")
        warnings.append("Stop-loss fills are not guaranteed; contractual max loss is the planning number")
        return RiskDecision(not reasons, max_loss, frac, reasons, warnings)
