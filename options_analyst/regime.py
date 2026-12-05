"""Basic Regime Detector (Agent 12, Phase 1 version).

Fixed, transparent rules on point-in-time daily closes of a market proxy
(SPY by default). Every threshold is a named parameter; nothing is fitted.
These rules are a starting point and have NOT been validated as predictive.
The Strategy Lab (Phase 2) must test whether conditioning on them adds
out-of-sample value before any strategy relies on them.

Labels can overlap (e.g. bearish trending + high volatility). If inputs are
insufficient the label is UNCERTAIN rather than a guess.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .engine.stats import historical_vol, max_drawdown, sma


@dataclass(frozen=True)
class RegimeRules:
    fast: int = 50
    slow: int = 200
    trend_band: float = 0.02         # price must be >2% beyond slow SMA to call a trend
    vol_window: int = 20
    high_vol: float = 0.25           # 20d realized vol above 25% = high volatility
    low_vol: float = 0.12
    fear_drawdown: float = 0.10      # >10% below 1y high and high vol = high fear
    vix_fear: float = 30.0


@dataclass
class Regime:
    as_of: date | None
    labels: list[str]
    metrics: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def primary(self) -> str:
        return self.labels[0] if self.labels else "UNCERTAIN"


def detect_regime(closes: list[float], as_of: date | None = None, vix: float | None = None,
                  rules: RegimeRules = RegimeRules()) -> Regime:
    """``closes`` must contain only data available on/before ``as_of``."""
    if len(closes) < rules.slow + 1:
        return Regime(as_of, ["UNCERTAIN"], notes=[f"Need {rules.slow + 1} daily closes, have {len(closes)}"])
    px = closes[-1]
    f, s = sma(closes, rules.fast), sma(closes, rules.slow)
    rv = historical_vol(closes, rules.vol_window)
    dd = max_drawdown([max(closes[-252:])] + [px])
    m = {"price": px, "sma_fast": round(f, 2), "sma_slow": round(s, 2), "realized_vol_20d": round(rv, 4),
         "drawdown_from_1y_high": round(dd, 4), "dist_from_slow": round(px / s - 1, 4)}
    labels: list[str] = []
    if vix is not None:
        m["vix"] = vix
    if dd > rules.fear_drawdown and (rv > rules.high_vol or (vix or 0) > rules.vix_fear):
        labels.append("HIGH_FEAR")
    if px > s * (1 + rules.trend_band) and f > s:
        labels.append("BULLISH_TRENDING")
    elif px < s * (1 - rules.trend_band) and f < s:
        labels.append("BEARISH_TRENDING")
    else:
        labels.append("RANGE_BOUND")
    if rv > rules.high_vol:
        labels.append("HIGH_VOLATILITY")
    elif rv < rules.low_vol:
        labels.append("LOW_VOLATILITY")
    notes = ["Rule-based labels; not yet validated as predictive (Phase 2 will test)."]
    if vix is None:
        notes.append("VIX not supplied; fear label uses realized volatility only.")
    return Regime(as_of, labels, m, notes)
