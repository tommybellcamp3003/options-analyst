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
    s = load_settings()
    store = Store()
    return s, store, make_provider(s), Registry(store)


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
    a = ap.parse_args(argv)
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

        desk = IntelDesk(s, store, provider, EventCalendar(), scan_fn=lambda: LiveDesk(reg, provider, store).scan())
        if a.cmd == "news":
            _print(desk.news.collect())
        elif a.cmd == "briefing":
            print(desk.editor.build(include_flow=not a.no_flow, include_sentiment=not a.no_sentiment,
                                   scope="week" if a.week else "day", collect_news=a.collect)["markdown"])
        else:
            _print(desk.evaluate_all())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
