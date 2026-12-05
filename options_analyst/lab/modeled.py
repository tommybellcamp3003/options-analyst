"""Modeled (ESTIMATED) historical option prices from free underlying history.

This is free route (1) chosen by the owner. It is NOT historical market data:
prices come from Black-Scholes with an implied-volatility *estimate* and a
bid/ask spread *estimate*. Every output is labelled ``MODELED_ESTIMATE``.

What it can and cannot tell us
- It CAN test Layer 1 of the research model (does the signal predict the
  underlying's direction/magnitude over 2-8 weeks?) and give a rough, cost-
  aware view of how an options structure would have expressed that.
- It CANNOT reveal real skew, IV crush, liquidity gaps or actual fills. A
  strategy that only works because of the pricing model is not evidence.
  Therefore modeled results can never approve a strategy; real recorded
  chains (route 2) and paper probation (route 4) are mandatory.

IV estimate at date t uses only information available at t:
- if a VIX-style index level is supplied (index ETFs): iv = VIX_t / 100 * scale
- otherwise: iv = max(HV20_t, HV60_t) * iv_hv_ratio  (implied usually > realized)
- plus a simple linear put skew: + skew * max(ln(S/K), 0) for K < S.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date

from ..engine.pricing import bs_greeks
from ..engine.stats import historical_vol

LABEL = "MODELED_ESTIMATE"
INDEX_ETFS = {"SPY", "QQQ", "IWM", "DIA"}


@dataclass(frozen=True)
class ModelAssumptions:
    iv_hv_ratio: float = 1.10
    vix_scale: float = 1.0
    skew: float = 0.15            # extra vol per unit of log-moneyness on the downside
    min_iv: float = 0.08
    max_iv: float = 2.0
    # Bid/ask model (half the width). Provisional; to be CALIBRATED against the
    # real spreads captured by the nightly recorder.
    half_spread_pct: float = 0.015   # single stocks: fraction of model price
    min_half_spread: float = 0.025   # single stocks: dollars per share
    etf_half_spread_pct: float = 0.005
    etf_min_half_spread: float = 0.01
    fee_per_contract: float = 0.65
    rate: float = 0.03
    dividend_yield: float = 0.0

    def stressed(self, factor: float) -> "ModelAssumptions":
        """Cost stress test: multiply spreads and fees by ``factor``."""
        return replace(self, half_spread_pct=self.half_spread_pct * factor, min_half_spread=self.min_half_spread * factor,
                       etf_half_spread_pct=self.etf_half_spread_pct * factor,
                       etf_min_half_spread=self.etf_min_half_spread * factor, fee_per_contract=self.fee_per_contract * factor)

    def for_symbol(self, symbol: str) -> "ModelAssumptions":
        if symbol in INDEX_ETFS:
            return replace(self, half_spread_pct=self.etf_half_spread_pct, min_half_spread=self.etf_min_half_spread)
        return self


@dataclass(frozen=True)
class ModeledQuote:
    kind: str
    strike: float
    expiry: date
    as_of: date
    iv: float
    bid: float
    ask: float
    mid: float
    delta: float
    label: str = LABEL


class ModeledChain:
    """Prices options on day t from closes[0..t] (strictly point-in-time)."""

    def __init__(self, days: list[date], closes: list[float], vix: dict[date, float] | None = None,
                 assumptions: ModelAssumptions = ModelAssumptions()):
        if len(days) != len(closes):
            raise ValueError("days and closes must align")
        self.days, self.closes, self.vix, self.a = days, closes, vix or {}, assumptions
        self._idx = {d: i for i, d in enumerate(days)}
        self._atm_cache: dict[int, float | None] = {}

    def atm_iv(self, i: int) -> float | None:
        """IV estimate at index i, or None when history is insufficient (never guessed)."""
        if i in self._atm_cache:
            return self._atm_cache[i]
        d = self.days[i]
        iv: float | None
        if d in self.vix:
            iv = self.vix[d] / 100 * self.a.vix_scale
        elif i >= 61:
            window = self.closes[max(0, i - 60): i + 1]
            iv = max(historical_vol(window, 20), historical_vol(window, 60)) * self.a.iv_hv_ratio
        else:
            iv = None
        if iv is not None:
            iv = min(max(iv, self.a.min_iv), self.a.max_iv)
        self._atm_cache[i] = iv
        return iv

    def quote(self, i: int, kind: str, strike: float, expiry: date) -> ModeledQuote | None:
        base = self.atm_iv(i)
        if base is None:
            return None
        S, d = self.closes[i], self.days[i]
        days_left = (expiry - d).days
        if days_left <= 0:
            v = max(S - strike, 0.0) if kind == "call" else max(strike - S, 0.0)
            return ModeledQuote(kind, strike, expiry, d, base, v, v, v, 0.0)
        iv = base + self.a.skew * max(math.log(S / strike), 0.0)
        g = bs_greeks(kind, S, strike, days_left / 365, self.a.rate, iv, self.a.dividend_yield)  # type: ignore[arg-type]
        half = max(self.a.min_half_spread, g.price * self.a.half_spread_pct)
        return ModeledQuote(kind, strike, expiry, d, iv, round(max(g.price - half, 0.0), 4),
                            round(g.price + half, 4), g.price, g.delta)

    def strike_for_delta(self, i: int, kind: str, expiry: date, target_delta: float, step: float) -> float | None:
        """Listed-style strike (multiple of ``step``) whose modeled |delta| is closest to target."""
        S = self.closes[i]
        center = round(S / step) * step
        # |delta| is monotonic in strike, so the error is unimodal: walk from ATM
        # in the direction that reduces error and stop when it starts rising.
        def err(K: float) -> float | None:
            q = self.quote(i, kind, K, expiry)
            return None if q is None else abs(abs(q.delta) - target_delta)

        e0 = err(center)
        if e0 is None:
            return None
        best, best_err = center, e0
        for direction in (1, -1):
            K = center
            for _ in range(80):
                K = K + direction * step
                if K <= 0:
                    break
                e = err(K)
                if e is None or e > best_err:
                    break
                best, best_err = K, e
        return best


def strike_step(price: float) -> float:
    """Approximate listed strike spacing for 2-8 week expiries."""
    if price < 25:
        return 0.5
    if price < 100:
        return 1.0
    if price < 250:
        return 2.5
    return 5.0


def monthly_expiry_near(d: date, target_days: int) -> date:
    """Third-Friday expiry closest to d + target_days (standard monthlies)."""
    from datetime import timedelta

    from ..events import monthly_opex

    t = d + timedelta(days=target_days)
    cands = []
    for dm in (-1, 0, 1):
        y, m = t.year, t.month + dm
        if m == 0:
            y, m = y - 1, 12
        elif m == 13:
            y, m = y + 1, 1
        e = monthly_opex(y, m)
        if e > d:
            cands.append(e)
    return min(cands, key=lambda e: abs((e - t).days))
