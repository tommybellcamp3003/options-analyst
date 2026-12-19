"""Command line: python -m options_analyst.cli <command>

  record                 save today's option chains (run nightly after the close)
  lab                    run the Strategy Lab on all Inventor hypotheses
  holdout --version N    owner-authorized protected holdout for one version
  probation              daily paper-probation step (open/close paper trades)
  request-approval --version N
  approve --version N --note "..."   /   reject --version N --note "..."
  scan                   Setup Scanner (approved strategies only)
  ledger                 print the WINNERS / LOSERS ledger
  news                   collect free news, filings and headlines into the archive
  briefing [--week] [--collect] [--no-flow]
                         build and save the morning briefing (prints Markdown):
                         today's top news, market moves and what to watch;
                         --week covers the past week and the week ahead,
                         --collect fetches fresh news first
  features               check archived sentiment/flow readings against later returns
  daily                  the whole after-close routine in one go: refresh rates, VIX,
                         earnings, short volume and CFTC positioning, record chains, probation, news, briefing.
                         Schedule it once with scripts/schedule_daily_windows.ps1
  journal export         rebuild the Excel trading journal (one workbook per pod + Master.xlsx)
  journal summary [--pod NAME]
  journal list [--pod NAME]
  journal pod NAME [--balance 25000] [--note "..."]
  journal add --ticker NVDA --kind call --strike 150 --expiry 2027-01-15 --entry-price 4.20
              --contracts 2 [--pod Swing] [--date 2026-12-18T10:30] [--delta 0.45] [--iv 38]
              [--stop 2.5] [--target 8] [--setup Breakout] [--grade B+]
  journal close ID --exit-price 6.10 [--date 2026-12-24T15:00] [--followed-plan y|n]
              [--rules "Moved stop; Sized too big"]
"""
from __future__ import annotations

import argparse
import json
import sys

from .config import load_settings, make_provider
from .data.history import HistoryCache, StooqHistory
from .lab.live import LiveDesk
from .lab.pipeline import Lab, LabConfig, load_universe
from .lab.registry import Registry
from .recorder import record_chains
from .store import Store


def _ctx():
    from .data.macro import apply_live_rate

    s = apply_live_rate(load_settings())
    store = Store()
    return s, store, make_provider(s), Registry(store)


def _daily() -> int:
    """Run every after-close step; one failing step never stops the others."""
    from datetime import datetime

    from .data.macro import vix_term_structure

    s, *_ = _ctx()
    steps: dict[str, str] = {"rate": f"{s.risk_free_rate:.4f} ({s.rate_source})"}
    try:
        vt = vix_term_structure()
        steps["vix_term"] = vt.get("shape") or vt.get("note", "")
    except Exception as exc:  # noqa: BLE001
        steps["vix_term"] = f"FAILED: {exc}"
    try:
        from .data.positioning import cftc_positioning, finra_short_volume

        fr, cf = finra_short_volume(s.universe), cftc_positioning()
        steps["finra"] = fr.get("as_of") or fr.get("note", "")
        steps["cftc"] = (cf["rows"][0]["report_date"] if cf.get("rows") else cf.get("note", ""))
    except Exception as exc:  # noqa: BLE001
        steps["positioning"] = f"FAILED: {exc}"
    for cmd in (["record"], ["probation"], ["news"], ["briefing"]):
        try:
            code = main(cmd)
            steps[cmd[0]] = "ok" if code in (0, None) else f"exit {code}"
        except Exception as exc:  # noqa: BLE001
            steps[cmd[0]] = f"FAILED: {type(exc).__name__}: {exc}"
    print(json.dumps({"daily_run": datetime.now().isoformat(timespec="seconds"), "steps": steps}, indent=2))
    return 0 if all(not v.startswith("FAILED") for v in steps.values()) else 1


def _print(x) -> None:
    print(json.dumps(x, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="options_analyst", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("record")
    lab = sub.add_parser("lab")
    lab.add_argument("--symbols", default=None, help="comma list; default = universe")
    lab.add_argument("--random-runs", type=int, default=40)
    ho = sub.add_parser("holdout")
    ho.add_argument("--version", type=int, required=True)
    ho.add_argument("--i-am-the-owner", action="store_true", help="required: confirms owner authorization")
    sub.add_parser("probation")
    ra = sub.add_parser("request-approval")
    ra.add_argument("--version", type=int, required=True)
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("--version", type=int, required=True)
        p.add_argument("--note", required=True)
        p.add_argument("--i-am-the-owner", action="store_true")
    sub.add_parser("scan")
    sub.add_parser("ledger")
    sub.add_parser("news")
    br = sub.add_parser("briefing")
    br.add_argument("--no-flow", action="store_true")
    br.add_argument("--no-sentiment", action="store_true")
    br.add_argument("--week", action="store_true", help="weekly edition: last 7 days of news, next 7 days of events")
    br.add_argument("--collect", action="store_true", help="collect fresh news before building")
    sub.add_parser("features")
    sub.add_parser("daily")
    jr = sub.add_parser("journal")
    jr.add_argument("action", choices=["export", "summary", "list", "pod", "add", "close"])
    jr.add_argument("target", nargs="?", help="pod name (pod) or trade id (close)")
    for flag, dest in (("--pod", "pod"), ("--ticker", "ticker"), ("--kind", "kind"), ("--side", "side"),
                       ("--strike", "strike"), ("--expiry", "expiry"), ("--date", "date"), ("--entry-price", "entry_price"),
                       ("--exit-price", "exit_price"), ("--contracts", "contracts"), ("--fees", "fees"), ("--delta", "delta_entry"),
                       ("--iv", "iv_entry"), ("--stop", "planned_stop"), ("--target", "planned_target"),
                       ("--followed-plan", "followed_plan"), ("--setup", "setup_type"), ("--grade", "app_grade"),
                       ("--rules", "rules_broken"), ("--rule-cost", "rule_cost"), ("--notes", "notes"),
                       ("--balance", "balance"), ("--note", "note")):
        jr.add_argument(flag, dest=dest)
    a = ap.parse_args(argv)
    if a.cmd == "journal":
        return _journal(a)
    if a.cmd == "daily":
        return _daily()
    s, store, provider, reg = _ctx()

    if a.cmd == "record":
        _print(record_chains(provider, s.universe))
    elif a.cmd in ("lab", "holdout"):
        cfg = LabConfig(random_runs=getattr(a, "random_runs", 40))
        syms = a.symbols.split(",") if getattr(a, "symbols", None) else s.universe
        sources = [provider] if s.data_mode == "SYNTHETIC_FIXTURE" else [provider, StooqHistory()]
        data, notes = load_universe([x.strip().upper() for x in syms], sources, HistoryCache(), cfg)
        if notes:
            print("DATA NOTES:\n  " + "\n  ".join(notes), file=sys.stderr)
        labx = Lab(reg, data, cfg)
        if a.cmd == "lab":
            _print(labx.run_all())
        else:
            if not a.i_am_the_owner:
                print("Refused: the protected holdout needs --i-am-the-owner", file=sys.stderr)
                return 2
            _print(labx.run_holdout(a.version, "owner"))
    elif a.cmd == "probation":
        _print(LiveDesk(reg, provider, store).run_probation())
    elif a.cmd == "request-approval":
        _print(LiveDesk(reg, provider, store).request_approval(a.version))
    elif a.cmd in ("approve", "reject"):
        if not a.i_am_the_owner:
            print("Refused: approval decisions need --i-am-the-owner", file=sys.stderr)
            return 2
        LiveDesk(reg, provider, store).owner_decision(a.version, a.cmd == "approve", a.note)
        print(f"Version {a.version} {a.cmd}d")
    elif a.cmd == "scan":
        _print(LiveDesk(reg, provider, store).scan())
    elif a.cmd == "ledger":
        _print(reg.winners_losers())
    elif a.cmd in ("news", "briefing", "features"):
        from .events import EventCalendar
        from .intel.desk import IntelDesk

        desk = IntelDesk(s, store, provider, EventCalendar.for_settings(s), scan_fn=lambda: LiveDesk(reg, provider, store).scan())
        if a.cmd == "news":
            _print(desk.news.collect())
        elif a.cmd == "briefing":
            print(desk.editor.build(include_flow=not a.no_flow, include_sentiment=not a.no_sentiment,
                                   scope="week" if a.week else "day", collect_news=a.collect)["markdown"])
        else:
            _print(desk.evaluate_all())
    return 0


def _journal(a) -> int:
    from datetime import datetime

    from .journal import Journal, JournalError

    s = load_settings()
    j = Journal(Store(), provider=make_provider(s))
    fields = ("pod", "ticker", "kind", "side", "strike", "expiry", "entry_price", "contracts", "fees", "delta_entry",
              "iv_entry", "planned_stop", "planned_target", "followed_plan", "setup_type", "app_grade", "rules_broken",
              "rule_cost", "notes")
    given = {f: getattr(a, f) for f in fields if getattr(a, f) is not None}
    try:
        if a.action == "export":
            _print(j.export())
        elif a.action == "summary":
            out = j.summary(a.pod)
            _print({k: out[k] for k in out if k not in ("daily",)})
        elif a.action == "list":
            _print(j.trades(a.pod))
        elif a.action == "pod":
            if not a.target:
                _print(j.summary(None)["pods"])
                return 0
            _print(j.set_pod(a.target, float(a.balance) if a.balance else None, a.note))
            j.export()
        elif a.action == "add":
            given["entry_at"] = a.date or datetime.now().isoformat(timespec="minutes")
            _print(j.add_trade(given))
        elif a.action == "close":
            if not a.target or a.exit_price is None:
                print("Usage: journal close ID --exit-price 6.10 [--date ...]", file=sys.stderr)
                return 2
            extra = {k: v for k, v in given.items() if k in ("followed_plan", "rules_broken", "rule_cost", "notes", "fees")}
            _print(j.close_trade(int(a.target), a.exit_price, a.date, **extra))
    except JournalError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2
    except KeyError as exc:
        print(f"Not found: {exc.args[0]}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
