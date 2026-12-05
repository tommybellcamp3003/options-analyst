"""Multi-leg position math: expiry payoff, max profit/loss, breakevens,
pre-expiry scenario values and aggregate Greeks.

Signs: ``quantity`` > 0 is long (bought), < 0 is short (sold). ``premium`` is
the per-share price paid or received (always >= 0). A positive ``net_premium``
means the position costs money (a debit); negative means a credit.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from .pricing import Greeks, american_price, bs_greeks, bs_price, intrinsic

LegKind = Literal["call", "put", "stock"]
UNLIMITED = math.inf


@dataclass(frozen=True)
class Leg:
    kind: LegKind
    quantity: int
    premium: float  # per share; for stock, the entry price
    strike: float | None = None
    expiry: date | None = None
    iv: float | None = None  # annualized, used for pre-expiry pricing

    def __post_init__(self) -> None:
        if self.quantity == 0:
            raise ValueError("Leg quantity cannot be zero")
        if self.premium < 0:
            raise ValueError("Premium must be >= 0 (direction comes from quantity sign)")
        if self.kind != "stock" and (self.strike is None or self.strike <= 0 or self.expiry is None):
            raise ValueError("Option legs need a positive strike and an expiry date")


@dataclass
class Position:
    legs: list[Leg]
    multiplier: int = 100
    label: str = ""
    warnings: list[str] = field(default_factory=list)

    # ---- basic facts -------------------------------------------------
    @property
    def option_legs(self) -> list[Leg]:
        return [l for l in self.legs if l.kind != "stock"]

    @property
    def expiries(self) -> set[date]:
        return {l.expiry for l in self.option_legs if l.expiry}

    @property
    def net_premium(self) -> float:
        """Total cash paid (+) or received (-) to open, in dollars."""
        return sum(l.quantity * l.premium * self._mult(l) for l in self.legs)

    def _mult(self, leg: Leg) -> int:
        return 1 if leg.kind == "stock" else self.multiplier

    # ---- expiry payoff ----------------------------------------------
    def _require_single_expiry(self) -> None:
        if len(self.expiries) > 1:
            raise ValueError(
                "Expiry payoff is only defined when all option legs share one expiry; "
                "use scenario_pnl for calendars/diagonals"
            )

    def pnl_at_expiry(self, S: float) -> float:
        """Profit/loss in dollars if the underlying is at S on expiry day."""
        self._require_single_expiry()
        total = 0.0
        for l in self.legs:
            value = S if l.kind == "stock" else intrinsic(l.kind, S, l.strike)  # type: ignore[arg-type]
            total += l.quantity * (value - l.premium) * self._mult(l)
        return total

    def _upper_slope(self) -> float:
        """d(P/L)/dS for S above every strike (calls and stock contribute)."""
        return sum(l.quantity * self._mult(l) for l in self.legs if l.kind in ("call", "stock"))

    def _kinks(self) -> list[float]:
        return sorted({l.strike for l in self.option_legs})  # type: ignore[misc]

    def max_profit(self) -> float:
        self._require_single_expiry()
        pts = [0.0, *self._kinks()]
        best = max(self.pnl_at_expiry(s) for s in pts)
        return UNLIMITED if self._upper_slope() > 0 else best

    def max_loss(self) -> float:
        """Contractual maximum loss at expiry, returned as a POSITIVE number of
        dollars (inf if undefined risk). Ignores early assignment and gaps
        between legs being closed; see risk.py for operational warnings."""
        self._require_single_expiry()
        pts = [0.0, *self._kinks()]
        worst = min(self.pnl_at_expiry(s) for s in pts)
        if self._upper_slope() < 0:
            return UNLIMITED
        return max(-worst, 0.0)

    def breakevens(self) -> list[float]:
        """Underlying prices at expiry where P/L == 0 (exact, since P/L is
        piecewise linear between strikes)."""
        self._require_single_expiry()
        kinks = self._kinks()
        pts = [0.0, *kinks]
        out: list[float] = []
        for a, b in zip(pts, pts[1:]):
            pa, pb = self.pnl_at_expiry(a), self.pnl_at_expiry(b)
            if pa == 0:
                out.append(a)
            if (pa < 0 < pb) or (pb < 0 < pa):
                out.append(a + (b - a) * (-pa) / (pb - pa))
        last = pts[-1]
        p_last = self.pnl_at_expiry(last)
        if p_last == 0 and last not in out:
            out.append(last)
        slope = self._upper_slope()
        if slope != 0 and p_last != 0 and (p_last < 0) == (slope > 0):
            out.append(last - p_last / slope)
        return [round(x, 4) for x in sorted(set(out))]

    def payoff_curve(self, lo: float, hi: float, n: int = 121) -> list[tuple[float, float]]:
        step = (hi - lo) / (n - 1)
        return [(lo + i * step, self.pnl_at_expiry(lo + i * step)) for i in range(n)]

    # ---- before expiry ----------------------------------------------
    def scenario_pnl(
        self, S: float, on: date, r: float, q: float = 0.0, iv_shift: float = 0.0, american: bool = False
    ) -> float:
        """Modeled (theoretical) P/L if the underlying is S on date ``on``.
        Legs already expired by ``on`` are valued at intrinsic, never as open."""
        total = 0.0
        for l in self.legs:
            if l.kind == "stock":
                total += l.quantity * (S - l.premium)
                continue
            days = (l.expiry - on).days  # type: ignore[operator]
            if days <= 0:
                value = intrinsic(l.kind, S, l.strike)  # type: ignore[arg-type]
            else:
                if l.iv is None:
                    raise ValueError("Leg IV is required for pre-expiry scenarios")
                sigma = max(l.iv + iv_shift, 1e-4)
                fn = american_price if american else bs_price
                value = fn(l.kind, S, l.strike, days / 365.0, r, sigma, q)  # type: ignore[arg-type]
            total += l.quantity * (value - l.premium) * self.multiplier
        return total

    def greeks(self, S: float, on: date, r: float, q: float = 0.0) -> Greeks:
        """Aggregate position Greeks in DOLLAR terms per the pricing module's units
        (delta = share-equivalents, theta = $/day, vega = $/vol point)."""
        agg = dict(price=0.0, delta=0.0, gamma=0.0, vega=0.0, theta=0.0, rho=0.0)
        for l in self.legs:
            if l.kind == "stock":
                agg["delta"] += l.quantity
                agg["price"] += l.quantity * S
                continue
            days = (l.expiry - on).days  # type: ignore[operator]
            if days <= 0:
                continue
            if l.iv is None:
                raise ValueError("Leg IV is required for Greeks")
            g = bs_greeks(l.kind, S, l.strike, days / 365.0, r, l.iv, q)  # type: ignore[arg-type]
            m = l.quantity * self.multiplier
            for k in agg:
                agg[k] += getattr(g, k) * m
        return Greeks(**agg)

    def is_defined_risk(self) -> bool:
        try:
            return math.isfinite(self.max_loss())
        except ValueError:
            # Multi-expiry: treat as undefined unless proven otherwise.
            return False
