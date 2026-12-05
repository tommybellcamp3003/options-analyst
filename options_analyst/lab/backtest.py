"""Backtester (Agent 02): deterministic, event-driven daily simulation.

- Signal on day i (close), entry at day i+1 close: no same-bar look-ahead.
- Contracts: standard monthly expiry nearest the target DTE (must be 21-75
  days out); strikes on listed-style increments chosen by modeled delta.
- Fills: buy at ask, sell at bid (never midpoint), plus a per-contract fee.
- Exits checked daily at the close: profit target, stop, max hold, DTE floor,
  or end of the evaluation window (marked ``window_end`` so a window's
  results never use prices from after the window: purge/embargo).
- One open position per symbol per strategy. Same inputs + same code = same
  output (no randomness here).

Data label is carried through: results on ``SYNTHETIC_FIXTURE`` or
``MODELED_ESTIMATE`` data are never treated as market evidence.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date

from ..regime import detect_regime
from .modeled import ModelAssumptions, ModeledChain, monthly_expiry_near, strike_step
from .strategies import StrategySpec


@dataclass
class SeriesData:
    symbol: str
    days: list[date]
    closes: list[float]
    label: str               # source data label (HISTORICAL, SYNTHETIC_FIXTURE, ...)
    vix: dict[date, float] | None = None  # only for index ETFs, optional


@dataclass
class Trade:
    symbol: str
    signal_day: date
    entry_day: date
    exit_day: date
    expiry: date
    structure: str
    strikes: tuple[float, ...]
    entry_cost: float          # $ per spread, + debit / - credit, incl. fees
    exit_value: float          # $ received (+) or paid (-) to close, net of fees
    pnl: float
    max_loss: float
    ret_on_risk: float
    exit_reason: str
    underlying_entry: float
    underlying_exit: float
    regime: str

    @property
    def hold_days(self) -> int:
        return (self.exit_day - self.entry_day).days

    @property
    def underlying_move(self) -> float:
        return self.underlying_exit / self.underlying_entry - 1


@dataclass
class BacktestResult:
    spec_hash: str
    window: tuple[date, date]
    data_label: str
    trades: list[Trade] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"spec_hash": self.spec_hash, "window": [d.isoformat() for d in self.window],
                "data_label": self.data_label, "skipped": self.skipped,
                "trades": [asdict(t) | {"hold_days": t.hold_days} for t in self.trades]}


class RegimeSeries:
    """Point-in-time regime labels from a market proxy, cached by date."""

    def __init__(self, proxy: SeriesData | None):
        self.p = proxy
        self._cache: dict[date, list[str]] = {}
        self._idx = {d: i for i, d in enumerate(proxy.days)} if proxy else {}

    def labels(self, d: date) -> list[str]:
        if self.p is None:
            return ["UNCERTAIN"]
        if d not in self._cache:
            i = self._idx.get(d)
            if i is None:
                # nearest earlier day (proxy may lack this date)
                earlier = [k for k in self._idx if k <= d]
                if not earlier:
                    self._cache[d] = ["UNCERTAIN"]
                    return self._cache[d]
                i = self._idx[max(earlier)]
            self._cache[d] = detect_regime(self.p.closes[max(0, i - 260): i + 1]).labels
        return self._cache[d]


def _legs(spec: StrategySpec, chain: ModeledChain, i: int, expiry: date):
    """Return [(kind, strike, qty)] for the structure, or None if unpriceable."""
    S = chain.closes[i]
    step = strike_step(S)
    w = spec.width_steps * step
    st = spec.structure
    if st in ("long_call", "bull_call_debit"):
        k = chain.strike_for_delta(i, "call", expiry, spec.long_delta, step)
        if k is None:
            return None
        return [("call", k, 1)] if st == "long_call" else [("call", k, 1), ("call", k + w, -1)]
    if st in ("long_put", "bear_put_debit"):
        k = chain.strike_for_delta(i, "put", expiry, spec.long_delta, step)
        if k is None:
            return None
        return [("put", k, 1)] if st == "long_put" else [("put", k, 1), ("put", k - w, -1)]
    if st == "bull_put_credit":
        k = chain.strike_for_delta(i, "put", expiry, spec.long_delta, step)
        return None if k is None or k - w <= 0 else [("put", k, -1), ("put", k - w, 1)]
    if st == "bear_call_credit":
        k = chain.strike_for_delta(i, "call", expiry, spec.long_delta, step)
        return None if k is None else [("call", k, -1), ("call", k + w, 1)]
    raise ValueError(st)


def _open_cost(chain, i, legs, expiry) -> float | None:
    """$ paid (+) or received (-) to open one unit, buys at ask / sells at bid."""
    total = 0.0
    for kind, k, q in legs:
        mq = chain.quote(i, kind, k, expiry)
        if mq is None:
            return None
        total += q * (mq.ask if q > 0 else mq.bid) * 100
    return total + chain.a.fee_per_contract * len(legs)


def _close_value(chain, i, legs, expiry) -> float | None:
    """$ received (+) or paid (-) to close: sell longs at bid, buy shorts at ask."""
    total = 0.0
    for kind, k, q in legs:
        mq = chain.quote(i, kind, k, expiry)
        if mq is None:
            return None
        total += q * (mq.bid if q > 0 else mq.ask) * 100
    expired = chain.days[i] >= expiry
    return total - (0 if expired else chain.a.fee_per_contract * len(legs))


def _max_loss_profit(spec: StrategySpec, legs, cost: float) -> tuple[float, float]:
    strikes = [k for _, k, _ in legs]
    width = (max(strikes) - min(strikes)) * 100
    if spec.structure in ("long_call", "long_put"):
        return cost, math.inf
    if cost > 0:  # debit spread
        return cost, width - cost
    return width + cost, -cost  # credit spread: cost is negative


def run_backtest(spec: StrategySpec, data: dict[str, SeriesData], start: date, end: date,
                 assumptions: ModelAssumptions = ModelAssumptions(), regime: RegimeSeries | None = None,
                 symbols: list[str] | None = None) -> BacktestResult:
    labels = sorted({data[s].label for s in data})
    res = BacktestResult(spec.rule_hash, (start, end), "+".join(labels) + "|MODELED_ESTIMATE")
    skipped: dict[str, int] = {}
    regime = regime or RegimeSeries(data.get("SPY"))

    def skip(reason: str):
        skipped[reason] = skipped.get(reason, 0) + 1

    for sym in symbols or list(spec.universe):
        sd = data.get(sym)
        if sd is None:
            skip("no_data")
            continue
        chain = ModeledChain(sd.days, sd.closes, sd.vix, assumptions.for_symbol(sym))
        days, closes = sd.days, sd.closes
        n = len(days)
        i = 0
        while i < n - 1:
            d = days[i]
            if d < start or d > end:
                i += 1
                continue
            if not spec.signal_at(closes, i):
                i += 1
                continue
            e = i + 1  # act next session
            if days[e] > end:
                break
            reg = regime.labels(days[i])
            if spec.regimes and not set(spec.regimes) & set(reg):
                skip("regime_filter")
                i += 1
                continue
            expiry = monthly_expiry_near(days[e], spec.target_dte)
            dte = (expiry - days[e]).days
            if not 21 <= dte <= 75:
                skip("no_suitable_expiry")
                i += 1
                continue
            legs = _legs(spec, chain, e, expiry)
            cost = _open_cost(chain, e, legs, expiry) if legs else None
            if legs is None or cost is None:
                skip("insufficient_history_for_iv")
                i += 1
                continue
            max_loss, max_profit = _max_loss_profit(spec, legs, cost)
            if max_loss <= 0 or (math.isfinite(max_profit) and max_profit <= 0):
                skip("no_edge_after_costs_at_entry")
                i += 1
                continue
            # walk forward day by day
            j, reason, value = e, "window_end", None
            while j + 1 < n:
                j += 1
                v = _close_value(chain, j, legs, expiry)
                if v is None:
                    continue
                pnl = v - cost
                held = (days[j] - days[e]).days
                if days[j] > end:
                    j -= 1
                    value = _close_value(chain, j, legs, expiry)
                    reason = "window_end"
                    break
                if days[j] >= expiry:
                    value, reason = v, "expiry"
                    break
                target = spec.exits.profit_take * (max_profit if math.isfinite(max_profit) else cost)
                if pnl >= target:
                    value, reason = v, "profit_target"
                    break
                if pnl <= -spec.exits.stop_loss * max_loss:
                    value, reason = v, "stop_loss"
                    break
                if held >= spec.exits.max_hold_days:
                    value, reason = v, "max_hold"
                    break
                if (expiry - days[j]).days <= spec.exits.exit_dte:
                    value, reason = v, "dte_exit"
                    break
            else:
                value = _close_value(chain, j, legs, expiry)
                reason = "data_end"
            if value is None or j <= e:
                skip("unpriceable_exit")
                i = e + 1
                continue
            pnl = value - cost
            res.trades.append(Trade(
                symbol=sym, signal_day=days[i], entry_day=days[e], exit_day=days[j], expiry=expiry,
                structure=spec.structure, strikes=tuple(k for _, k, _ in legs), entry_cost=round(cost, 2),
                exit_value=round(value, 2), pnl=round(pnl, 2), max_loss=round(max_loss, 2),
                ret_on_risk=pnl / max_loss, exit_reason=reason, underlying_entry=closes[e],
                underlying_exit=closes[j], regime="+".join(reg),
            ))
            i = j + 1  # one position per symbol at a time
    res.trades.sort(key=lambda t: (t.exit_day, t.symbol))
    res.skipped = skipped
    return res
