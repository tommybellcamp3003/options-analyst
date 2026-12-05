"""Scorecard metrics (spec §19) computed from a list of trades.

Equity curve convention: each trade risks a fixed ``risk_fraction`` of
current equity (its contractual max loss), and its result is booked on its
exit date. This makes strategies with different structures comparable on a
risk basis. It is a simplification: concurrent trades are not netted for
buying power (the Risk Manager's 5% aggregate cap is checked separately).
"""
from __future__ import annotations

import math
import statistics as st
from collections.abc import Sequence
from datetime import date

from .backtest import Trade


def equity_curve(trades: Sequence[Trade], risk_fraction: float = 0.01, start_equity: float = 1.0) -> list[tuple[date, float]]:
    eq = start_equity
    curve = []
    for t in sorted(trades, key=lambda t: t.exit_day):
        eq *= 1 + risk_fraction * max(t.ret_on_risk, -1.0)
        curve.append((t.exit_day, eq))
    return curve


def _max_dd(values: Sequence[float]) -> float:
    peak, mdd = -math.inf, 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, (peak - v) / peak)
    return mdd


def max_consecutive_losses(trades: Sequence[Trade]) -> int:
    best = cur = 0
    for t in sorted(trades, key=lambda t: t.exit_day):
        cur = cur + 1 if t.pnl < 0 else 0
        best = max(best, cur)
    return best


def summarize(trades: Sequence[Trade], start: date, end: date, risk_fraction: float = 0.01) -> dict:
    n = len(trades)
    years = max((end - start).days / 365.25, 1e-9)
    out: dict = {"trades": n, "years": round(years, 2), "trades_per_year": round(n / years, 1)}
    if n == 0:
        return out | {"note": "no trades"}
    r = [t.ret_on_risk for t in trades]
    wins = [x for x in r if x > 0]
    losses = [x for x in r if x <= 0]
    gross_win = sum(t.pnl for t in trades if t.pnl > 0)
    gross_loss = -sum(t.pnl for t in trades if t.pnl < 0)
    curve = equity_curve(trades, risk_fraction)
    final = curve[-1][1]
    cagr = final ** (1 / years) - 1 if final > 0 else -1.0
    mdd = _max_dd([1.0] + [v for _, v in curve])
    mean, sd = st.fmean(r), (st.stdev(r) if n > 1 else 0.0)
    downside = [x for x in r if x < 0]
    dsd = math.sqrt(sum(x * x for x in downside) / n) if downside else 0.0
    tpy = n / years
    top = sorted((t.pnl for t in trades), reverse=True)
    k = max(1, n // 20)
    out |= {
        "win_rate": round(len(wins) / n, 4),
        "avg_win_ror": round(st.fmean(wins), 4) if wins else None,
        "avg_loss_ror": round(st.fmean(losses), 4) if losses else None,
        "expectancy_ror": round(mean, 4),          # mean return on risk per trade
        "expectancy_usd": round(st.fmean(t.pnl for t in trades), 2),
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss > 0 else None,
        "sharpe_per_trade": round(mean / sd, 4) if sd > 0 else None,
        "sharpe_annualized": round(mean / sd * math.sqrt(tpy), 3) if sd > 0 else None,
        "sortino_annualized": round(mean / dsd * math.sqrt(tpy), 3) if dsd > 0 else None,
        "total_return": round(final - 1, 4),
        "cagr": round(cagr, 4),
        "max_drawdown": round(mdd, 4),
        "calmar": round(cagr / mdd, 3) if mdd > 0 else None,
        "max_consecutive_losses": max_consecutive_losses(trades),
        "avg_hold_days": round(st.fmean(t.hold_days for t in trades), 1),
        "expectancy_without_top5pct": round(st.fmean(sorted(r)[: n - k]), 4) if n > k else None,
        "top5pct_share_of_profit": round(sum(top[:k]) / gross_win, 3) if gross_win > 0 else None,
        "underlying_hit_rate": round(st.fmean(
            1.0 if (t.underlying_move > 0) == (t.structure in ("long_call", "bull_call_debit", "bull_put_credit")) else 0.0
            for t in trades), 4),
        "exit_reasons": {x: sum(1 for t in trades if t.exit_reason == x) for x in sorted({t.exit_reason for t in trades})},
        "risk_fraction_assumed": risk_fraction,
    }
    return out


def by_group(trades: Sequence[Trade], key) -> dict[str, dict]:
    groups: dict[str, list[Trade]] = {}
    for t in trades:
        groups.setdefault(key(t), []).append(t)
    return {g: {"trades": len(v), "expectancy_ror": round(st.fmean(x.ret_on_risk for x in v), 4),
                "win_rate": round(sum(x.pnl > 0 for x in v) / len(v), 3)} for g, v in sorted(groups.items())}
