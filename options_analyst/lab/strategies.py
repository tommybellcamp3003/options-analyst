"""Strategy specifications and signals.

A strategy VERSION is a frozen, fully explicit rule set (spec §16, §20): every
signal, threshold, contract rule and exit is a field here. Its hash identifies
it, so a renamed copy of a failed rule is recognised as the same rule.

Signals are computed from closes[0..i] only (point-in-time). A signal on day i
is acted on at day i+1's close: never on the same bar that produced it.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

Direction = Literal["bullish", "bearish"]
Structure = Literal["long_call", "long_put", "bull_call_debit", "bear_put_debit", "bull_put_credit", "bear_call_credit"]

STRUCTURE_DIRECTION: dict[str, Direction] = {
    "long_call": "bullish", "bull_call_debit": "bullish", "bull_put_credit": "bullish",
    "long_put": "bearish", "bear_put_debit": "bearish", "bear_call_credit": "bearish",
}


# ---------------------------------------------------------------- signals
def sma_at(c: list[float], i: int, n: int) -> float | None:
    if i + 1 < n:
        return None
    return sum(c[i + 1 - n: i + 1]) / n


def rsi_at(c: list[float], i: int, n: int) -> float | None:
    """Cutler's RSI (simple averages) over n changes ending at i."""
    if i < n:
        return None
    gains = losses = 0.0
    for k in range(i - n + 1, i + 1):
        d = c[k] - c[k - 1]
        if d > 0:
            gains += d
        else:
            losses -= d
    if losses == 0:
        return 100.0
    rs = gains / losses
    return 100 - 100 / (1 + rs)


def sig_breakout(c, i, p) -> bool:
    """Close at a new N-day high while above the long-term average."""
    n, trend = int(p["lookback"]), int(p.get("trend_sma", 200))
    s = sma_at(c, i, trend)
    if s is None or i < n:
        return False
    return c[i] > max(c[i - n:i]) and c[i] > s


def sig_pullback(c, i, p) -> bool:
    """Short-term oversold (RSI) inside a long-term uptrend."""
    s = sma_at(c, i, int(p.get("trend_sma", 200)))
    r = rsi_at(c, i, int(p["rsi_len"]))
    return s is not None and r is not None and c[i] > s and r < float(p["rsi_max"])


def sig_breakdown(c, i, p) -> bool:
    """Close at a new N-day low while below the long-term average."""
    n, trend = int(p["lookback"]), int(p.get("trend_sma", 200))
    s = sma_at(c, i, trend)
    if s is None or i < n:
        return False
    return c[i] < min(c[i - n:i]) and c[i] < s


def sig_rally_fade(c, i, p) -> bool:
    """Short-term overbought (RSI) inside a long-term downtrend."""
    s = sma_at(c, i, int(p.get("trend_sma", 200)))
    r = rsi_at(c, i, int(p["rsi_len"]))
    return s is not None and r is not None and c[i] < s and r > float(p["rsi_min"])


def sig_random(c, i, p) -> bool:
    """Benchmark only: deterministic pseudo-random entries at probability p."""
    h = hashlib.sha256(f"{p['seed']}:{i}:{c[i]:.4f}".encode()).digest()
    return int.from_bytes(h[:4], "big") / 2**32 < float(p["prob"]) and i >= 200


SIGNALS = {"random": sig_random, "breakout": sig_breakout, "pullback": sig_pullback, "breakdown": sig_breakdown, "rally_fade": sig_rally_fade}


# ------------------------------------------------------------------ spec
@dataclass(frozen=True)
class Exits:
    profit_take: float = 0.5      # close when P/L >= this fraction of max profit (debit: of debit paid)
    stop_loss: float = 0.5        # close when loss >= this fraction of max loss
    max_hold_days: int = 40       # calendar days; swing window 14-56
    exit_dte: int = 7             # close when this many days remain to expiry


@dataclass(frozen=True)
class StrategySpec:
    family: str
    version: int
    name: str
    hypothesis: str
    rationale: str
    signal: str
    params: dict
    structure: Structure
    target_dte: int = 45
    long_delta: float = 0.50       # |delta| of the bought leg (debit) or sold leg (credit)
    width_steps: int = 2           # spread width in listed strike steps
    exits: Exits = field(default_factory=Exits)
    regimes: tuple[str, ...] = ()  # empty = any regime; else entry requires one of these labels
    universe: tuple[str, ...] = ("SPY", "QQQ", "IWM", "DIA", "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "TSLA", "JPM")
    param_grid: dict = field(default_factory=dict)  # registered allowed ranges for the Refiner/selection

    @property
    def direction(self) -> Direction:
        return STRUCTURE_DIRECTION[self.structure]

    def rule_dict(self) -> dict:
        """Only the executable rule content (not names or prose) - used for duplicate detection."""
        d = asdict(self)
        for k in ("family", "version", "name", "hypothesis", "rationale", "param_grid"):
            d.pop(k)
        return d

    @property
    def rule_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.rule_dict(), sort_keys=True, default=str).encode()).hexdigest()[:16]

    def with_params(self, params: dict, version: int | None = None) -> "StrategySpec":
        return replace(self, params=dict(params), version=version or self.version)

    def signal_at(self, closes: list[float], i: int) -> bool:
        return SIGNALS[self.signal](closes, i, self.params)

    def to_json(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_json(d: dict) -> "StrategySpec":
        d = dict(d)
        d["exits"] = Exits(**d["exits"])
        d["regimes"] = tuple(d.get("regimes", ()))
        d["universe"] = tuple(d.get("universe", ()))
        return StrategySpec(**d)


def grid_points(grid: dict) -> list[dict]:
    """Cartesian product of a parameter grid, in a fixed order."""
    keys = sorted(grid)
    pts: list[dict] = [{}]
    for k in keys:
        pts = [{**p, k: v} for p in pts for v in grid[k]]
    return pts


# ------------------------------------------------------------ Inventor
def inventor_library() -> list[StrategySpec]:
    """Agent 01 (Inventor), Phase 2 version: a curated set of classic,
    economically motivated swing hypotheses with pre-registered parameter
    ranges. These are hypotheses to TEST, not recommendations; most published
    rules like these fail after costs, and the lab is built to show that."""
    return [
        StrategySpec(
            family="TREND-BREAKOUT-CALLDEBIT", version=1, name="Trend breakout, bull call spread",
            hypothesis="Stocks closing at a 50-day high while above their 200-day average keep drifting up over the next 2-8 weeks.",
            rationale="Time-series momentum / underreaction to news (Moskowitz, Ooi & Pedersen 2012; Jegadeesh & Titman 1993).",
            signal="breakout", params={"lookback": 50, "trend_sma": 200}, structure="bull_call_debit",
            target_dte=45, long_delta=0.55, width_steps=3,
            param_grid={"lookback": [20, 50, 100], "trend_sma": [100, 200]},
        ),
        StrategySpec(
            family="UPTREND-PULLBACK-PUTCREDIT", version=1, name="Uptrend pullback, bull put credit spread",
            hypothesis="Short-term oversold dips inside long-term uptrends tend to recover within weeks.",
            rationale="Short-horizon reversal from liquidity provision (Lehmann 1990; Nagel 2012) conditioned on trend.",
            signal="pullback", params={"rsi_len": 3, "rsi_max": 15, "trend_sma": 200}, structure="bull_put_credit",
            target_dte=40, long_delta=0.30, width_steps=2,
            param_grid={"rsi_len": [2, 3, 5], "rsi_max": [10, 15, 25]},
        ),
        StrategySpec(
            family="UPTREND-PULLBACK-CALLDEBIT", version=1, name="Uptrend pullback, bull call spread",
            hypothesis="Same pullback effect as the credit version, expressed with a defined-cost debit spread.",
            rationale="Tests whether the structure, not the signal, drives results (two-layer model, spec §13).",
            signal="pullback", params={"rsi_len": 3, "rsi_max": 15, "trend_sma": 200}, structure="bull_call_debit",
            target_dte=40, long_delta=0.50, width_steps=2,
            param_grid={"rsi_len": [2, 3, 5], "rsi_max": [10, 15, 25]},
        ),
        StrategySpec(
            family="DOWNTREND-BREAKDOWN-PUTDEBIT", version=1, name="Downtrend breakdown, bear put spread",
            hypothesis="Stocks closing at a 50-day low while below their 200-day average keep falling over 2-8 weeks.",
            rationale="Momentum on the downside; negative news diffuses slowly (Hong, Lim & Stein 2000).",
            signal="breakdown", params={"lookback": 50, "trend_sma": 200}, structure="bear_put_debit",
            target_dte=45, long_delta=0.55, width_steps=3,
            param_grid={"lookback": [20, 50, 100], "trend_sma": [100, 200]},
        ),
        StrategySpec(
            family="DOWNTREND-RALLY-CALLCREDIT", version=1, name="Downtrend rally fade, bear call credit spread",
            hypothesis="Short-term overbought rallies inside long-term downtrends tend to fade within weeks.",
            rationale="Mirror of the pullback effect; tests symmetry of short-horizon reversal.",
            signal="rally_fade", params={"rsi_len": 3, "rsi_min": 85, "trend_sma": 200}, structure="bear_call_credit",
            target_dte=40, long_delta=0.30, width_steps=2,
            param_grid={"rsi_len": [2, 3, 5], "rsi_min": [75, 85, 90]},
        ),
    ]
