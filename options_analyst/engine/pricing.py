"""Financial Calculation Engine: option pricing, Greeks and implied volatility.

Everything here is deterministic, has no network access, and is covered by
known-answer tests (see tests/test_pricing.py).

Conventions (stated once, used everywhere):
- ``T`` is time to expiry in YEARS (calendar days / 365).
- ``r`` is the continuously compounded risk-free rate (0.05 = 5%).
- ``q`` is the continuous dividend yield (0.01 = 1%).
- ``sigma`` is annualized volatility (0.20 = 20%).
- Greeks are per ONE share (multiply by the contract multiplier, usually 100):
    delta, gamma: per $1 move in the underlying
    vega: per 1 volatility POINT (0.01 change in sigma)
    theta: per CALENDAR DAY
    rho: per 1 percentage point (0.01 change in r)

Black-Scholes-Merton is a European model. US equity options are American, so
``american_price`` (Cox-Ross-Rubinstein binomial tree) is provided and the
difference is reported as an early-exercise premium.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from scipy.optimize import brentq


class _Norm:
    """Standard normal via math.erf: same values as scipy.stats.norm, ~50x faster
    per call, which matters for backtests that price millions of options."""

    @staticmethod
    def cdf(x: float) -> float:
        return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

    @staticmethod
    def pdf(x: float) -> float:
        return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


norm = _Norm()

OptionType = Literal["call", "put"]

MIN_T = 1e-9  # guard against division by zero at expiry


@dataclass(frozen=True)
class Greeks:
    price: float
    delta: float
    gamma: float
    vega: float
    theta: float
    rho: float


def _validate(S: float, K: float, T: float, sigma: float) -> None:
    if S <= 0 or K <= 0:
        raise ValueError("Underlying price and strike must be positive")
    if T < 0:
        raise ValueError("Time to expiry cannot be negative (expired contracts are not priced as open)")
    if sigma < 0:
        raise ValueError("Volatility cannot be negative")


def intrinsic(kind: OptionType, S: float, K: float) -> float:
    return max(S - K, 0.0) if kind == "call" else max(K - S, 0.0)


def _d1d2(S: float, K: float, T: float, r: float, q: float, sigma: float) -> tuple[float, float]:
    vs = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma * sigma) * T) / vs
    return d1, d1 - vs


def bs_price(kind: OptionType, S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> float:
    """Black-Scholes-Merton European price with continuous dividend yield."""
    _validate(S, K, T, sigma)
    if T < MIN_T or sigma == 0:
        # At expiry (or zero vol) the value is the discounted forward intrinsic.
        fwd = S * math.exp(-q * T)
        disc_k = K * math.exp(-r * T)
        return max(fwd - disc_k, 0.0) if kind == "call" else max(disc_k - fwd, 0.0)
    d1, d2 = _d1d2(S, K, T, r, q, sigma)
    if kind == "call":
        return S * math.exp(-q * T) * norm.cdf(d1) - K * math.exp(-r * T) * norm.cdf(d2)
    return K * math.exp(-r * T) * norm.cdf(-d2) - S * math.exp(-q * T) * norm.cdf(-d1)


def bs_greeks(kind: OptionType, S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0) -> Greeks:
    """Analytic Black-Scholes-Merton Greeks (units in module docstring)."""
    _validate(S, K, T, sigma)
    price = bs_price(kind, S, K, T, r, sigma, q)
    if T < MIN_T or sigma == 0:
        itm = (S > K) if kind == "call" else (S < K)
        d = (1.0 if itm else 0.0) * (1 if kind == "call" else -1)
        return Greeks(price, d, 0.0, 0.0, 0.0, 0.0)
    d1, d2 = _d1d2(S, K, T, r, q, sigma)
    eqt, ert, sqt = math.exp(-q * T), math.exp(-r * T), math.sqrt(T)
    pdf = norm.pdf(d1)
    gamma = eqt * pdf / (S * sigma * sqt)
    vega = S * eqt * pdf * sqt / 100.0
    if kind == "call":
        delta = eqt * norm.cdf(d1)
        theta_y = -S * eqt * pdf * sigma / (2 * sqt) - r * K * ert * norm.cdf(d2) + q * S * eqt * norm.cdf(d1)
        rho = K * T * ert * norm.cdf(d2) / 100.0
    else:
        delta = -eqt * norm.cdf(-d1)
        theta_y = -S * eqt * pdf * sigma / (2 * sqt) + r * K * ert * norm.cdf(-d2) - q * S * eqt * norm.cdf(-d1)
        rho = -K * T * ert * norm.cdf(-d2) / 100.0
    return Greeks(price, delta, gamma, vega, theta_y / 365.0, rho)


def american_price(
    kind: OptionType, S: float, K: float, T: float, r: float, sigma: float, q: float = 0.0, steps: int = 400
) -> float:
    """Cox-Ross-Rubinstein binomial price allowing early exercise."""
    _validate(S, K, T, sigma)
    if T < MIN_T or sigma == 0:
        return intrinsic(kind, S, K)
    dt = T / steps
    u = math.exp(sigma * math.sqrt(dt))
    d = 1 / u
    p = (math.exp((r - q) * dt) - d) / (u - d)
    if not 0 < p < 1:
        raise ValueError("Binomial tree unstable for these inputs; increase steps")
    disc = math.exp(-r * dt)
    sign = 1 if kind == "call" else -1
    values = [max(sign * (S * u**j * d ** (steps - j) - K), 0.0) for j in range(steps + 1)]
    for i in range(steps - 1, -1, -1):
        for j in range(i + 1):
            cont = disc * (p * values[j + 1] + (1 - p) * values[j])
            exercise = sign * (S * u**j * d ** (i - j) - K)
            values[j] = max(cont, exercise)
    return values[0]


class ImpliedVolError(ValueError):
    pass


def implied_vol(
    kind: OptionType, price: float, S: float, K: float, T: float, r: float, q: float = 0.0,
    lo: float = 1e-4, hi: float = 5.0,
) -> float:
    """Solve for sigma so that bs_price == price. Raises ImpliedVolError if no
    solution exists (e.g. price below intrinsic) instead of inventing a number."""
    _validate(S, K, T, 0.0)
    if T < MIN_T:
        raise ImpliedVolError("Cannot compute IV for an expired contract")
    low_bound = bs_price(kind, S, K, T, r, 0.0, q)
    if price < low_bound - 1e-9:
        raise ImpliedVolError(f"Price {price:.4f} is below the no-arbitrage minimum {low_bound:.4f}")
    f = lambda s: bs_price(kind, S, K, T, r, s, q) - price  # noqa: E731
    if f(lo) > 0:
        return lo
    if f(hi) < 0:
        raise ImpliedVolError("Price implies volatility above 500%; treat as bad data")
    return brentq(f, lo, hi, xtol=1e-8)
