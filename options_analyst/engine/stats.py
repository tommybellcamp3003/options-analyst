"""Small, tested statistical helpers used across the system."""
from __future__ import annotations

import math
from collections.abc import Sequence

TRADING_DAYS = 252


def log_returns(closes: Sequence[float]) -> list[float]:
    if any(c <= 0 for c in closes):
        raise ValueError("Prices must be positive")
    return [math.log(b / a) for a, b in zip(closes, closes[1:])]


def historical_vol(closes: Sequence[float], window: int | None = None) -> float:
    """Annualized close-to-close volatility (sample std of log returns * sqrt(252))."""
    rets = log_returns(closes)
    if window:
        rets = rets[-window:]
    n = len(rets)
    if n < 2:
        raise ValueError("Need at least 3 prices to estimate volatility")
    mean = sum(rets) / n
    var = sum((x - mean) ** 2 for x in rets) / (n - 1)
    return math.sqrt(var) * math.sqrt(TRADING_DAYS)


def expected_move(S: float, iv: float, days: int) -> float:
    """One-standard-deviation move implied by IV over ``days`` calendar days.
    This is a model estimate, not a probability of profit."""
    return S * iv * math.sqrt(days / 365.0)


def size_by_risk(equity: float, risk_fraction: float, max_loss_per_unit: float) -> int:
    """Largest whole number of units whose contractual max loss fits within
    equity * risk_fraction. Returns 0 if even one unit does not fit."""
    if max_loss_per_unit <= 0 or not math.isfinite(max_loss_per_unit):
        raise ValueError("Sizing requires a finite, positive max loss per unit")
    return max(int(math.floor(equity * risk_fraction / max_loss_per_unit + 1e-9)), 0)


def sma(values: Sequence[float], n: int) -> float:
    if len(values) < n:
        raise ValueError(f"Need {n} values for SMA({n})")
    return sum(values[-n:]) / n


def max_drawdown(equity_curve: Sequence[float]) -> float:
    """Largest peak-to-trough decline as a positive fraction (0.2 = 20%)."""
    peak, mdd = -math.inf, 0.0
    for v in equity_curve:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd
