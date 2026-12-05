"""Known-answer and property tests for the calculation engine."""
import math
from datetime import date, timedelta

import pytest

from options_analyst.engine import (
    ImpliedVolError, Leg, Position, UNLIMITED, american_price, bs_greeks, bs_price, implied_vol,
)
from options_analyst.engine.stats import expected_move, historical_vol, max_drawdown, size_by_risk

# Hull, Options Futures & Other Derivatives, Example 15.6: S=42 K=40 r=10% sigma=20% T=0.5
HULL = dict(S=42.0, K=40.0, T=0.5, r=0.10, sigma=0.20)


def test_hull_known_answers():
    assert bs_price("call", **HULL) == pytest.approx(4.76, abs=0.005)
    assert bs_price("put", **HULL) == pytest.approx(0.81, abs=0.005)


def test_put_call_parity_with_dividends():
    S, K, T, r, q, s = 100, 105, 0.4, 0.04, 0.015, 0.3
    c, p = bs_price("call", S, K, T, r, s, q), bs_price("put", S, K, T, r, s, q)
    assert c - p == pytest.approx(S * math.exp(-q * T) - K * math.exp(-r * T), abs=1e-10)


@pytest.mark.parametrize("kind", ["call", "put"])
def test_greeks_match_finite_differences(kind):
    S, K, T, r, q, s = 100, 100, 0.25, 0.03, 0.01, 0.25
    g = bs_greeks(kind, S, K, T, r, s, q)
    h = 0.01
    f = lambda **kw: bs_price(kind, **{**dict(S=S, K=K, T=T, r=r, sigma=s, q=q), **kw})
    assert g.delta == pytest.approx((f(S=S + h) - f(S=S - h)) / (2 * h), rel=1e-5)
    assert g.gamma == pytest.approx((f(S=S + h) - 2 * f() + f(S=S - h)) / h**2, rel=1e-3)
    assert g.vega == pytest.approx((f(sigma=s + 1e-4) - f(sigma=s - 1e-4)) / 2e-4 / 100, rel=1e-5)
    assert g.rho == pytest.approx((f(r=r + 1e-4) - f(r=r - 1e-4)) / 2e-4 / 100, rel=1e-5)
    one_day = 1 / 365
    assert g.theta == pytest.approx(f(T=T - one_day) - f(), rel=2e-2)


def test_implied_vol_round_trip():
    for kind in ("call", "put"):
        p = bs_price(kind, 100, 95, 0.3, 0.04, 0.37, 0.01)
        assert implied_vol(kind, p, 100, 95, 0.3, 0.04, 0.01) == pytest.approx(0.37, abs=1e-6)


def test_implied_vol_rejects_impossible_price():
    with pytest.raises(ImpliedVolError):
        implied_vol("call", 1.0, 100, 90, 0.5, 0.03)  # below intrinsic of ~11


def test_american_put_early_exercise_premium():
    euro = bs_price("put", 100, 110, 1.0, 0.08, 0.2)
    amer = american_price("put", 100, 110, 1.0, 0.08, 0.2)
    assert amer > euro
    assert amer >= 10.0  # never below intrinsic


def test_american_call_no_dividend_equals_european():
    euro = bs_price("call", 100, 100, 0.5, 0.05, 0.25)
    assert american_price("call", 100, 100, 0.5, 0.05, 0.25, steps=800) == pytest.approx(euro, abs=0.01)


def test_negative_time_rejected():
    with pytest.raises(ValueError):
        bs_price("call", 100, 100, -0.1, 0.05, 0.2)


# ---------------- multi-leg payoff ----------------
EXP = date(2027, 1, 15)


def test_long_call():
    pos = Position([Leg("call", 1, 3.50, 100, EXP)])
    assert pos.net_premium == pytest.approx(350)
    assert pos.max_loss() == pytest.approx(350)
    assert pos.max_profit() == UNLIMITED
    assert pos.breakevens() == [103.5]
    assert pos.pnl_at_expiry(110) == pytest.approx(650)


def test_long_put():
    pos = Position([Leg("put", 2, 2.00, 50, EXP)])
    assert pos.max_loss() == pytest.approx(400)
    assert pos.max_profit() == pytest.approx((50 - 2) * 200)
    assert pos.breakevens() == [48.0]


def test_bull_call_debit_spread():
    pos = Position([Leg("call", 1, 5.00, 100, EXP), Leg("call", -1, 2.00, 110, EXP)])
    assert pos.net_premium == pytest.approx(300)
    assert pos.max_loss() == pytest.approx(300)
    assert pos.max_profit() == pytest.approx(700)
    assert pos.breakevens() == [103.0]


def test_bear_put_debit_spread():
    pos = Position([Leg("put", 1, 6.00, 100, EXP), Leg("put", -1, 2.50, 90, EXP)])
    assert pos.max_loss() == pytest.approx(350)
    assert pos.max_profit() == pytest.approx(650)
    assert pos.breakevens() == [96.5]


def test_bull_put_credit_spread():
    pos = Position([Leg("put", -1, 3.00, 100, EXP), Leg("put", 1, 1.00, 95, EXP)])
    assert pos.net_premium == pytest.approx(-200)
    assert pos.max_profit() == pytest.approx(200)
    assert pos.max_loss() == pytest.approx(300)
    assert pos.breakevens() == [98.0]


def test_bear_call_credit_spread():
    pos = Position([Leg("call", -1, 2.50, 105, EXP), Leg("call", 1, 1.00, 110, EXP)])
    assert pos.max_profit() == pytest.approx(150)
    assert pos.max_loss() == pytest.approx(350)
    assert pos.breakevens() == [106.5]


def test_naked_short_call_is_unlimited():
    pos = Position([Leg("call", -1, 2.0, 100, EXP)])
    assert pos.max_loss() == UNLIMITED
    assert not pos.is_defined_risk()


def test_multi_expiry_payoff_refused():
    pos = Position([Leg("call", -1, 2, 100, EXP, 0.3), Leg("call", 1, 4, 100, EXP + timedelta(days=30), 0.3)])
    with pytest.raises(ValueError):
        pos.max_loss()
    # but scenario pricing works
    assert isinstance(pos.scenario_pnl(100, EXP - timedelta(days=5), 0.04), float)


def test_scenario_after_expiry_uses_intrinsic():
    pos = Position([Leg("call", 1, 3.0, 100, EXP, 0.3)])
    assert pos.scenario_pnl(105, EXP + timedelta(days=3), 0.04) == pytest.approx(200)


def test_position_greeks_scale_by_multiplier():
    pos = Position([Leg("call", 2, 3.0, 100, EXP, 0.3)])
    on = EXP - timedelta(days=30)
    single = bs_greeks("call", 100, 100, 30 / 365, 0.04, 0.3)
    assert pos.greeks(100, on, 0.04).delta == pytest.approx(single.delta * 200)


# ---------------- stats ----------------

def test_historical_vol_constant_returns_zero():
    closes = [100 * 1.01**i for i in range(30)]
    assert historical_vol(closes) == pytest.approx(0, abs=1e-10)


def test_expected_move():
    assert expected_move(100, 0.2, 365) == pytest.approx(20)


def test_size_by_risk():
    assert size_by_risk(10_000, 0.01, 300) == 0  # $100 budget, $300 per spread
    assert size_by_risk(100_000, 0.01, 300) == 3
    with pytest.raises(ValueError):
        size_by_risk(10_000, 0.01, math.inf)


def test_max_drawdown():
    assert max_drawdown([100, 120, 90, 130, 117]) == pytest.approx(0.25)
