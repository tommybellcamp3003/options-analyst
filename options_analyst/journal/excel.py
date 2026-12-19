"""Excel workbooks for the journal (openpyxl). Values are written, not
formulas, so every viewer shows the same numbers the dashboard shows."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import stats

TEAL = "0F766E"
HEAD_FILL = PatternFill("solid", fgColor=TEAL)
SUB_FILL = PatternFill("solid", fgColor="E6F2F0")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=16, color=TEAL)
THIN = Border(bottom=Side(style="thin", color="D9DEE3"))
MONEY = '"$"#,##0.00;[Red]-"$"#,##0.00'
PRICE = '#,##0.00'
PCT = '0.0%;[Red]-0.0%'
DATE = "yyyy-mm-dd"
DATETIME = "yyyy-mm-dd hh:mm"

NOTES = [
    "P/L $ = (exit - entry) x contracts x 100 for a bought option (reversed for a sold one), minus fees.",
    "P/L % = (exit - entry) / entry, before fees.",
    "Trades count in the day, week and month they were closed. Open trades are listed but not totalled.",
    "Win rate = winners / all closed trades. A $0 trade is not a winner.",
    "Biggest drawdown = worst drop from a high in the balance, checked after each closed trade.",
    "Cost of a broken rule = the amount entered for that trade, otherwise the loss on a losing trade that broke a rule.",
    "This file is rebuilt by Options Analyst after every change. Edit trades in the app, not here.",
]


def _table(ws, row: int, headers: list[str], rows: list[list], fmts: dict[int, str] | None = None,
           widths: dict[int, float] | None = None, title: str | None = None) -> int:
    """Writes an optional section title, a header row and data rows. Returns the next free row."""
    if title:
        ws.cell(row=row, column=1, value=title).font = Font(bold=True, size=12, color=TEAL)
        row += 1
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    head = row
    for r in rows:
        row += 1
        for c, v in enumerate(r, 1):
            cell = ws.cell(row=row, column=c, value=v)
            cell.border = THIN
            if fmts and c in fmts and isinstance(v, (int, float, datetime)) and not isinstance(v, bool):
                cell.number_format = fmts[c]
    if not rows:
        row += 1
        ws.cell(row=row, column=1, value="No closed trades yet").font = Font(italic=True, color="7A8796")
    for c, w in (widths or {}).items():
        ws.column_dimensions[get_column_letter(c)].width = max(ws.column_dimensions[get_column_letter(c)].width or 0, w)
    return row + 2 if title else row + 1


def _yn(v) -> str | None:
    return None if v is None else ("Y" if v else "N")


# ------------------------------------------------------------------ sheets
TRADE_HEAD = ["#", "Date", "Ticker", "Call / Put", "Side", "Strike", "Expiration", "Entry price", "Exit date",
              "Exit price", "# Contracts", "Fees $", "P/L $", "P/L %", "Delta at entry", "IV at entry", "Planned stop",
              "Planned target", "Followed plan? Y/N", "Setup type", "App grade", "Time held", "Days held",
              "Rules broken", "Cost of broken rules $", "Status", "Notes"]
TRADE_FMT = {2: DATETIME, 6: PRICE, 7: DATE, 8: PRICE, 9: DATETIME, 10: PRICE, 12: MONEY, 13: MONEY, 14: PCT,
             15: "0.00", 16: "0.0%", 17: PRICE, 18: PRICE, 23: "0.0", 25: MONEY}


def trade_log(ws, trades: list[dict], with_pod: bool) -> None:
    head = (["Pod"] if with_pod else []) + TRADE_HEAD
    off = 1 if with_pod else 0
    fmts = {k + off: v for k, v in TRADE_FMT.items()}
    rows = []
    for t in sorted(trades, key=lambda t: (t["entry_at"], t["id"])):
        rows.append(([t["pod"]] if with_pod else []) + [
            t["id"], t["entry_at"], t["ticker"], t["kind"].upper(), t["side"], t["strike"], t["expiry"],
            t["entry_price"], t.get("exit_at"), t.get("exit_price"), t["contracts"], t.get("fees") or 0.0,
            t["pnl"], t["pnl_pct"], t.get("delta_entry"), t.get("iv_entry"), t.get("planned_stop"),
            t.get("planned_target"), _yn(t.get("followed_plan")), t.get("setup_type"), t.get("app_grade"), t["held"],
            t["held_days"], "; ".join(t["rules_broken"]) or None, t["rule_cost_effective"] if t["rules_broken"] else None, t["status"],
            t.get("notes") or None])
    widths = {i + 1: w for i, w in enumerate(([12] if with_pod else []) + [5, 16, 8, 7, 7, 8, 11, 9, 16, 9, 8, 8, 11,
                                                                           8, 8, 8, 9, 9, 9, 16, 7, 11, 7, 24, 11, 8, 30])}
    end = _table(ws, 1, head, rows, fmts, widths)
    ws.row_dimensions[1].height = 32
    ws.freeze_panes = ws.cell(row=2, column=4 + off)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(head))}{max(end - 1, 2)}"
    closed = [t for t in trades if t["status"] == "closed"]
    tr = end + 1
    ws.cell(row=tr, column=1, value="Totals (closed trades)").font = BOLD
    for label, val, fmt in (("Trades", len(closed), None), ("Winners", sum((t["pnl"] or 0) > 0 for t in closed), None),
                            ("Total P/L $", round(sum(t["pnl"] or 0 for t in closed), 2), MONEY),
                            ("Plan followed", f"{sum(t.get('followed_plan') is True for t in closed)} / "
                                              f"{sum(t.get('followed_plan') is not None for t in closed)}", None),
                            ("Open trades", len(trades) - len(closed), None)):
        tr += 1
        ws.cell(row=tr, column=1, value=label)
        c = ws.cell(row=tr, column=2, value=val)
        if fmt:
            c.number_format = fmt


PERIOD_HEAD = ["Trades", "Winners", "Losers", "Win rate", "Total P/L $", "Starting balance $", "Ending balance $",
               "Return %", "Average winner $", "Average loser $", "Avg winner ÷ avg loser (want > 1.0)",
               "Biggest drawdown $", "Drawdown %", "Drawdown high $", "Low after it $", "Best setup", "Worst setup",
               "Plan followed", "Rules broken (times)", "Cost of broken rules $"]
PERIOD_FMT = {5: PCT, 6: MONEY, 7: MONEY, 8: MONEY, 9: PCT, 10: MONEY, 11: MONEY, 12: "0.00", 13: MONEY, 14: PCT,
              15: MONEY, 16: MONEY, 21: MONEY}


def _period_row(p: dict) -> list:
    d = p["drawdown"]
    return [p["trades"], p["winners"], p["losers"], p["win_rate"], p["total_pnl"], p["starting_balance"],
            p["ending_balance"], p["return_pct"], p["avg_winner"], p["avg_loser"], p["win_loss_ratio"], d["drop"] or 0.0,
            d["drop_pct"] or 0.0, d["high"], d["low"], p["best_setup"], p["worst_setup"],
            f"{p['plan_followed']} / {p['plan_answered']}", p["rules_broken"], p["rules_cost"]]


def period_sheet(ws, periods: list[dict], label: str, label_fn=lambda k: k) -> None:
    rows = [[label_fn(p["period"])] + _period_row(p) for p in periods]
    widths = {1: 15} | {i: 12 for i in range(2, 22)} | {17: 16, 18: 16}
    _table(ws, 1, [label] + PERIOD_HEAD, rows, PERIOD_FMT, widths)
    ws.row_dimensions[1].height = 45
    ws.freeze_panes = "B2"


def _week_label(k: str) -> str:
    return f"Week of {k}"


def _month_label(k: str) -> str:
    return datetime.strptime(k, "%Y-%m").strftime("%B %Y")


def setups_sheet(ws, summ: dict) -> None:
    head = ["Period", "Which", "Setup type", "Trades", "Winners", "Win rate", "Total P/L $", "Average P/L $",
            "Avg app grade"]
    fmt = {6: PCT, 7: MONEY, 8: MONEY}
    rows = [["All time", "", s["setup"], s["trades"], s["winners"], s["win_rate"], s["total_pnl"], s["avg_pnl"],
             s["avg_grade"]] for s in summ["all_time"]["setups"]]
    for kind, periods, lab in (("Month", summ["monthly"], _month_label), ("Week", summ["weekly"], _week_label)):
        for p in reversed(periods):
            rows += [[kind, lab(p["period"]), s["setup"], s["trades"], s["winners"], s["win_rate"], s["total_pnl"],
                      s["avg_pnl"], s["avg_grade"]] for s in p["setups"]]
    end = _table(ws, 1, head, rows, fmt, {1: 10, 2: 18, 3: 22, 4: 9, 5: 9, 6: 10, 7: 13, 8: 13, 9: 10})
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:I{max(end - 1, 2)}"


def rules_sheet(ws, summ: dict) -> None:
    head = ["Period", "Which", "Rule broken", "Times", "Cost $"]
    rows = [["All time", "", r["rule"], r["times"], r["cost"]] for r in summ["all_time"]["rules"]]
    for kind, periods, lab in (("Month", summ["monthly"], _month_label), ("Week", summ["weekly"], _week_label)):
        for p in reversed(periods):
            rows += [[kind, lab(p["period"]), r["rule"], r["times"], r["cost"]] for r in p["rules"]]
    end = _table(ws, 1, head, rows, {5: MONEY}, {1: 10, 2: 18, 3: 34, 4: 8, 5: 12})
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:E{max(end - 1, 2)}"


def _kv(ws, row: int, pairs: list[tuple[str, object, str | None]]) -> int:
    for k, v, f in pairs:
        ws.cell(row=row, column=1, value=k).font = Font(color="5D6B7A")
        c = ws.cell(row=row, column=2, value=v)
        c.font, c.alignment = BOLD, Alignment(horizontal="right")
        if f and isinstance(v, (int, float)):
            c.number_format = f
        row += 1
    return row


def summary_sheet(ws, title: str, summ: dict) -> int:
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 20
    for col in "CDEFGHIJK":
        ws.column_dimensions[col].width = 14
    ws["A1"] = title
    ws["A1"].font = TITLE
    ws["A2"] = f"Built {datetime.now():%Y-%m-%d %H:%M} by Options Analyst"
    ws["A2"].font = Font(italic=True, color="7A8796")
    a = summ["all_time"]
    d = a["drawdown"]
    row = _kv(ws, 4, [
        ("Starting balance", summ["starting_balance"], MONEY), ("Current balance (closed trades)", summ["current_balance"], MONEY),
        ("Total P/L", a["total_pnl"], MONEY), ("Return", a["return_pct"], PCT), ("Closed trades", a["trades"], None),
        ("Open trades", summ["open_trades"], None), ("Win rate", a["win_rate"], PCT), ("Average winner", a["avg_winner"], MONEY),
        ("Average loser", a["avg_loser"], MONEY), ("Avg winner ÷ avg loser (want > 1.0)", a["win_loss_ratio"], "0.00"),
        ("Biggest drawdown", d["drop"], MONEY), ("Biggest drawdown %", d["drop_pct"], PCT),
        ("Best setup", a["best_setup"], None), ("Worst setup", a["worst_setup"], None),
        ("Plan followed", f"{a['plan_followed']} / {a['plan_answered']}", None),
        ("Rules broken (times)", a["rules_broken"], None), ("Cost of broken rules", a["rules_cost"], MONEY)])
    for lab, per, fn in (("This week", summ["weekly"], _week_label), ("This month", summ["monthly"], _month_label)):
        if per:
            p = per[-1]
            row = _table(ws, row + 1, ["Latest " + lab.split()[1], "Trades", "Win rate", "Total P/L $", "Ending balance $",
                                       "Biggest drawdown $", "Cost of broken rules $"],
                         [[fn(p["period"]), p["trades"], p["win_rate"], p["total_pnl"], p["ending_balance"],
                           p["drawdown"]["drop"], p["rules_cost"]]], {3: PCT, 4: MONEY, 5: MONEY, 6: MONEY, 7: MONEY})
    return row + 1


def _notes(ws, row: int) -> None:
    ws.cell(row=row, column=1, value="How the numbers work").font = Font(bold=True, size=12, color=TEAL)
    for n in NOTES:
        row += 1
        ws.cell(row=row, column=1, value="• " + n)


def daily_sheet(ws, journal, pods: list[str], start_balance: float) -> None:
    per_pod = {p: {d["period"]: d for d in stats.by_period(journal.starting_balance(p), journal.raw_trades(p), stats.day_key)}
               for p in pods}
    days = sorted({k for m in per_pod.values() for k in m})
    multi = len(pods) > 1
    head = ["Date", "Day", "Trades", "Winners"] + ([f"{p} P/L $" for p in pods] if multi else []) + ["Total P/L $", "Running balance $"]
    rows, bal = [], start_balance
    for k in days:
        ds = [per_pod[p].get(k) for p in pods]
        tot = round(sum(d["total_pnl"] for d in ds if d), 2)
        bal = round(bal + tot, 2)
        dt = datetime.fromisoformat(k)
        rows.append([dt, dt.strftime("%A"), sum(d["trades"] for d in ds if d), sum(d["winners"] for d in ds if d)]
                    + ([d["total_pnl"] if d else 0.0 for d in ds] if multi else []) + [tot, bal])
    n = len(head)
    fmts = {1: DATE} | {c: MONEY for c in range(5, n + 1)}
    _table(ws, 1, head, rows, fmts, {1: 12, 2: 11, 3: 8, 4: 9} | {c: 14 for c in range(5, n + 1)})
    ws.freeze_panes = "B2"


# --------------------------------------------------------------- workbooks
def write_pod(journal, pod: str, path: Path) -> Path:
    summ = journal.summary(pod)
    trades = journal.trades(pod)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    p = journal.pod(pod) or {}
    row = summary_sheet(ws, f"Trading Journal: {pod} pod", summ)
    if p.get("note"):
        ws.cell(row=3, column=1, value=p["note"]).font = Font(italic=True)
    _notes(ws, row)
    trade_log(wb.create_sheet("Trade Log"), trades, with_pod=False)
    daily_sheet(wb.create_sheet("Daily"), journal, [pod], summ["starting_balance"])
    period_sheet(wb.create_sheet("Weekly"), list(reversed(summ["weekly"])), "Week", _week_label)
    period_sheet(wb.create_sheet("Monthly"), list(reversed(summ["monthly"])), "Month", _month_label)
    setups_sheet(wb.create_sheet("Setups"), summ)
    rules_sheet(wb.create_sheet("Rules Broken"), summ)
    return _save(wb, path)


def write_master(journal, path: Path) -> Path:
    summ = journal.summary(None)
    pods = [p["name"] for p in journal.pods()]
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    row = summary_sheet(ws, "Trading Journal: Master (all pods)", summ)
    row = _table(ws, row, ["Pod", "Starting balance $", "Balance $", "Total P/L $", "Closed trades", "Open trades",
                           "Win rate", "Biggest drawdown $", "Cost of broken rules $"],
                 [[p["pod"], p["starting_balance"], p["balance"], p["total_pnl"], p["trades"], p["open_trades"],
                   p["win_rate"], p["drawdown"]["drop"], p["rules_cost"]] for p in summ["pods"]],
                 {2: MONEY, 3: MONEY, 4: MONEY, 7: PCT, 8: MONEY, 9: MONEY}, title="Pods")
    _notes(ws, row + 1)
    daily_sheet(wb.create_sheet("Daily P&L"), journal, pods, summ["starting_balance"])
    trade_log(wb.create_sheet("Trade Log"), journal.trades(None), with_pod=True)
    period_sheet(wb.create_sheet("Weekly"), list(reversed(summ["weekly"])), "Week", _week_label)
    period_sheet(wb.create_sheet("Monthly"), list(reversed(summ["monthly"])), "Month", _month_label)
    setups_sheet(wb.create_sheet("Setups"), summ)
    rules_sheet(wb.create_sheet("Rules Broken"), summ)
    return _save(wb, path)


def _save(wb: Workbook, path: Path) -> Path:
    """Write to a temporary file first so an open or half-written workbook is never left behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(path)
    return path
