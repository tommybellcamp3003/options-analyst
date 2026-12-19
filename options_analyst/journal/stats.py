"""Journal arithmetic. Pure functions over plain dicts, no I/O.

Conventions (also written on each workbook's Summary sheet):
- P/L $  = (exit - entry) x contracts x 100 for a bought option, the reverse
  for a sold one, minus fees.
- P/L %  = (exit - entry) / entry (reversed for a sold option), before fees.
- A trade counts in the week/month/day it was CLOSED. Open trades are listed
  but are not in any total.
- Win rate = winners / all closed trades. A trade at exactly $0 is not a winner.
- Biggest drawdown = the worst drop from a high in the account balance,
  measured after each closed trade, starting from the period's opening balance.
- Cost of a broken rule = the amount entered for that trade; if none was
  entered, the loss on a losing trade where a rule was broken (a winning
  trade that broke a rule costs $0). Split evenly when one trade broke several rules.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Callable, Iterable

MULTIPLIER = 100


def _sign(t: dict) -> int:
    return -1 if t.get("side") == "short" else 1


def is_closed(t: dict) -> bool:
    return t.get("exit_price") is not None and t.get("exit_at") is not None


def pnl(t: dict) -> float | None:
    if not is_closed(t):
        return None
    gross = (t["exit_price"] - t["entry_price"]) * t["contracts"] * MULTIPLIER * _sign(t)
    return round(gross - (t.get("fees") or 0.0), 2)


def pnl_pct(t: dict) -> float | None:
    if not is_closed(t) or not t["entry_price"]:
        return None
    return round((t["exit_price"] - t["entry_price"]) / t["entry_price"] * _sign(t), 4)


def held_days(t: dict) -> float | None:
    if not is_closed(t):
        return None
    return round((t["exit_at"] - t["entry_at"]).total_seconds() / 86400, 2)


def held_text(t: dict) -> str:
    if not is_closed(t):
        return "open"
    d = (t["exit_at"] - t["entry_at"]).total_seconds() / 86400
    if d < 1:
        mins = round(d * 1440)
        return f"{mins} min" if mins < 60 else f"{mins / 60:.1f} hours"
    n = f"{d:.1f}".removesuffix(".0")
    return "1 day" if n == "1" else f"{n} days"


def rules(t: dict) -> list[str]:
    return [r for r in (t.get("rules_broken") or []) if r and r.strip()]


def rule_cost(t: dict) -> float:
    if not rules(t) or not is_closed(t):
        return 0.0
    if t.get("rule_cost") is not None:
        return round(abs(t["rule_cost"]), 2)
    p = pnl(t) or 0.0
    return round(-p, 2) if p < 0 else 0.0


def enrich(t: dict) -> dict:
    """The trade plus every derived column."""
    return t | {"pnl": pnl(t), "pnl_pct": pnl_pct(t), "held_days": held_days(t), "held": held_text(t),
                "status": "closed" if is_closed(t) else "open", "rule_cost_effective": rule_cost(t),
                "rules_broken": rules(t)}


# ----------------------------------------------------------------- periods
def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def week_key(dt: datetime) -> str:
    return week_start(dt.date()).isoformat()


def month_key(dt: datetime) -> str:
    return dt.strftime("%Y-%m")


def day_key(dt: datetime) -> str:
    return dt.date().isoformat()


GRADE_POINTS = {"A+": 4.3, "A": 4.0, "A-": 3.7, "B+": 3.3, "B": 3.0, "B-": 2.7, "C+": 2.3, "C": 2.0, "C-": 1.7,
                "D+": 1.3, "D": 1.0, "D-": 0.7, "F": 0.0}


def _grade_avg(ts: list[dict]) -> str | None:
    pts = [GRADE_POINTS[g] for g in ((t.get("app_grade") or "").strip().upper() for t in ts) if g in GRADE_POINTS]
    if not pts:
        return None
    avg = sum(pts) / len(pts)
    return min(GRADE_POINTS, key=lambda g: abs(GRADE_POINTS[g] - avg))


def closed_sorted(trades: Iterable[dict]) -> list[dict]:
    return sorted((t for t in trades if is_closed(t)), key=lambda t: (t["exit_at"], t.get("id") or 0))


def drawdown(start_balance: float, closed: list[dict]) -> dict:
    """Worst peak-to-trough drop of the balance after each closed trade."""
    bal = peak = start_balance
    worst = {"drop": 0.0, "drop_pct": 0.0, "high": start_balance, "low": start_balance}
    for t in closed:
        bal += pnl(t) or 0.0
        if bal > peak:
            peak = bal
        drop = peak - bal
        if drop > worst["drop"]:
            worst = {"drop": round(drop, 2), "drop_pct": round(drop / peak, 4) if peak > 0 else None,
                     "high": round(peak, 2), "low": round(bal, 2)}
    return worst


def setup_table(closed: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in closed:
        groups[(t.get("setup_type") or "").strip() or "(none)"].append(t)
    out = []
    for name, ts in groups.items():
        ps = [pnl(t) or 0.0 for t in ts]
        w = sum(p > 0 for p in ps)
        out.append({"setup": name, "trades": len(ts), "winners": w, "win_rate": round(w / len(ts), 4),
                    "total_pnl": round(sum(ps), 2), "avg_pnl": round(sum(ps) / len(ts), 2), "avg_grade": _grade_avg(ts)})
    return sorted(out, key=lambda r: -r["total_pnl"])


def rule_table(closed: list[dict]) -> list[dict]:
    times: dict[str, int] = defaultdict(int)
    cost: dict[str, float] = defaultdict(float)
    for t in closed:
        rs = rules(t)
        for r in rs:
            times[r] += 1
            cost[r] += rule_cost(t) / len(rs)
    return sorted(({"rule": r, "times": times[r], "cost": round(cost[r], 2)} for r in times), key=lambda r: -r["cost"])


def period_stats(start_balance: float, closed: list[dict]) -> dict:
    ps = [pnl(t) or 0.0 for t in closed]
    wins = [p for p in ps if p > 0]
    losses = [p for p in ps if p < 0]
    avg_w = round(sum(wins) / len(wins), 2) if wins else None
    avg_l = round(sum(losses) / len(losses), 2) if losses else None
    total = round(sum(ps), 2)
    setups = setup_table(closed)
    rt = rule_table(closed)
    return {
        "trades": len(closed), "winners": len(wins), "losers": len(losses),
        "win_rate": round(len(wins) / len(closed), 4) if closed else None,
        "total_pnl": total, "starting_balance": round(start_balance, 2), "ending_balance": round(start_balance + total, 2),
        "return_pct": round(total / start_balance, 4) if start_balance else None,
        "avg_winner": avg_w, "avg_loser": avg_l,
        "win_loss_ratio": round(avg_w / abs(avg_l), 2) if avg_w and avg_l else None,
        "drawdown": drawdown(start_balance, closed),
        "best_setup": setups[0]["setup"] if setups and setups[0]["total_pnl"] > 0 else None,
        "worst_setup": setups[-1]["setup"] if setups and setups[-1]["total_pnl"] < 0 else None,
        "plan_followed": sum(t.get("followed_plan") is True for t in closed),
        "plan_answered": sum(t.get("followed_plan") is not None for t in closed),
        "rules_broken": sum(r["times"] for r in rt),
        "rules_cost": round(sum(rule_cost(t) for t in closed), 2),
        "setups": setups, "rules": rt,
    }


def by_period(start_balance: float, trades: Iterable[dict], key: Callable[[datetime], str]) -> list[dict]:
    """Stats for each period (oldest first); each period opens at the
    balance the previous one closed at."""
    closed = closed_sorted(trades)
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in closed:
        groups[key(t["exit_at"])].append(t)
    out, bal = [], start_balance
    for k in sorted(groups):
        s = period_stats(bal, groups[k])
        out.append({"period": k} | s)
        bal = s["ending_balance"]
    return out


def summary(start_balance: float, trades: list[dict]) -> dict:
    closed = closed_sorted(trades)
    return {"all_time": period_stats(start_balance, closed),
            "open_trades": sum(not is_closed(t) for t in trades),
            "weekly": by_period(start_balance, trades, week_key),
            "monthly": by_period(start_balance, trades, month_key),
            "daily": by_period(start_balance, trades, day_key)}
