"""Editor (morning briefing) and Why Explainer.

Both are assembled by fixed rules from data already collected; no language
model writes the numbers. Every line is marked as either
  FACT     - a measured value or a primary-source item, with its source, or
  REPORTED - a media headline (someone else's claim), or
  READING  - this program's rule-based interpretation, which can be wrong.

The briefing never recommends a trade. Trade ideas only come from strategies
the owner approved in the Strategy Lab, and the scanner section shows those.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from ..audit import audit
from ..regime import detect_regime
from . import digest
from .archive import IntelArchive, now

OUT_DIR = Path("var/briefings")


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+.1%}"


class Editor:
    def __init__(self, archive: IntelArchive, provider, calendar, universe: list[str], data_mode: str,
                 sentiment=None, flow=None, scan_fn=None, out_dir: Path = OUT_DIR, collect_fn=None):
        self.archive, self.provider, self.calendar = archive, provider, calendar
        self.universe, self.data_mode = universe, data_mode
        self.sentiment, self.flow, self.scan_fn = sentiment, flow, scan_fn
        self.out_dir = out_dir
        self.collect_fn = collect_fn

    # ------------------------------------------------------------ pieces
    def _regime(self, today: date) -> dict:
        try:
            h = self.provider.history("SPY", today - timedelta(days=420), today)
            vt = self._vix_term()
            rg = detect_regime([b.close for b in h.bars], h.bars[-1].day, vix=vt.get("vix") if vt.get("available") else None)
            return {"labels": rg.labels, "metrics": rg.metrics, "notes": rg.notes, "data_label": h.provenance.label,
                    "vix_term": vt}
        except Exception as exc:  # noqa: BLE001
            return {"labels": ["UNCERTAIN"], "error": f"DATA UNAVAILABLE: {exc}"}

    def _vix_term(self) -> dict:
        from ..data.macro import live_allowed, vix_term_structure

        if not live_allowed(self.data_mode):
            return {"available": False}
        try:
            return vix_term_structure()
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "note": f"DATA UNAVAILABLE: {exc}"}

    def _positioning(self) -> dict:
        from ..data.macro import live_allowed

        if not live_allowed(self.data_mode):
            return {}
        try:
            from ..data.positioning import cftc_positioning, finra_short_volume

            return {"finra": finra_short_volume(self.universe), "cftc": cftc_positioning()}
        except Exception as exc:  # noqa: BLE001
            return {"error": f"DATA UNAVAILABLE: {exc}"}

    def _news(self, hours: int = 48) -> dict:
        items = self.archive.recent_news(now() - timedelta(hours=hours), limit=400)
        pick = lambda kind, n: [{k: i[k] for k in ("title", "source", "url", "tickers", "tone")} |  # noqa: E731
                                {"published_at": i["published_at"].isoformat() if i["published_at"] else None}
                                for i in items if i["kind"] == kind][:n]
        return {"official": pick("official", 10), "filings": pick("filing", 15), "media": pick("media", 12),
                "total": len(items), "hours": hours}

    def _digest(self, scope: str, today: date, sentiment: dict, flow: dict) -> dict:
        hours = digest.news_hours(scope, today)
        items = self.archive.recent_news(now() - timedelta(hours=hours), limit=600)
        by_ticker = digest.stories_by_ticker(items, self.universe)
        mv = digest.movers(self.provider, self.universe, today, 5 if scope == "week" else 1)
        end = digest.watch_end(scope, today)
        return {"scope": scope, "news_hours": hours, "news_total": len(items),
                "top_stories": digest.top_stories(items, self.universe, 15 if scope == "week" else 8),
                "by_ticker": by_ticker, "movers": mv, "watch_until": end.isoformat(),
                "watch": digest.watch_ahead(self.calendar, today, end, self.universe),
                "flags": digest.flags(mv["rows"], by_ticker, sentiment, flow, self.calendar, self.universe, today)}

    def build(self, include_flow: bool = True, include_sentiment: bool = True, scope: str = "day",
              collect_news: bool = False) -> dict:
        if scope not in digest.SCOPES:
            raise ValueError(f"scope must be one of {digest.SCOPES}")
        today = date.today()
        collect_note = None
        if collect_news and self.collect_fn:
            try:
                rep = self.collect_fn()
                collect_note = f"Collected news just now: {rep.get('new_items', 0)} new item(s)."
            except Exception as exc:  # noqa: BLE001
                collect_note = f"News collection failed ({exc}); using what was already archived."
        data = {"created_at": now().isoformat(), "data_mode": self.data_mode, "scope": scope,
                "collect_note": collect_note, "regime": self._regime(today), "positioning": self._positioning(),
                "events": [e.__dict__ | {"day": e.day.isoformat()} for e in self.calendar.between(today, today + timedelta(days=14))],
                "news": self._news(digest.news_hours(scope, today))}
        data["sentiment"] = {s: self.sentiment.read(s) for s in self.universe} if include_sentiment and self.sentiment else {}
        data["flow"] = {s: self.flow.read(s, today) for s in self.universe} if include_flow and self.flow else {}
        data["digest"] = self._digest(scope, today, data["sentiment"], data["flow"])
        data["scan"] = self.scan_fn() if self.scan_fn else None
        md = render_markdown(data)
        bid = self.archive.save_briefing(md, data)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / f"{today.isoformat()}-{scope}-{bid}.md").write_text(md, encoding="utf-8")
        audit("intel.briefing", {"id": bid, "scope": scope, "news": data["news"]["total"]})
        return {"id": bid, "markdown": md, "data": data}

    # ------------------------------------------------------- why explainer
    def explain(self, sym: str, days: int = 5) -> dict:
        today = date.today()
        facts, reported, readings = [], [], []
        try:
            h = self.provider.history(sym, today - timedelta(days=30), today)
            c = [b.close for b in h.bars]
            if len(c) > days:
                facts.append(f"FACT: {sym} closed at {c[-1]:.2f}, {_pct(c[-1] / c[-2] - 1)} on the day and "
                             f"{_pct(c[-1] / c[-1 - days] - 1)} over {days} trading days ({h.provenance.label}).")
        except Exception as exc:  # noqa: BLE001
            facts.append(f"FACT: price history UNAVAILABLE ({exc}).")
        for n in self.archive.recent_news(now() - timedelta(days=days + 2), sym, limit=60)[:15]:
            line = f"{n['title']} [{n['source']}]"
            (facts if n["kind"] in ("official", "filing") else reported).append(
                ("FACT: " if n["kind"] in ("official", "filing") else "REPORTED: ") + line)
        for e in self.calendar.between(today - timedelta(days=days), today + timedelta(days=14), sym):
            facts.append(f"FACT: {e.kind} {'was' if e.day < today else 'is'} scheduled {e.day.isoformat()} ({e.status.lower()}).")
        if self.sentiment:
            s = self.sentiment.read(sym, archive_it=False)
            readings.append(f"READING: crowd/news sentiment {s['score'] if s['score'] is not None else 'n/a'} "
                            f"({s['band']}, confidence {s['confidence']}).")
        if self.flow:
            f = self.flow.read(sym, today)
            if not f.get("error"):
                readings.append(f"READING: put/call volume ratio {f['pc_volume_ratio']}, {f['unusual_count']} unusual contracts. "
                                + f["intent_note"])
        if not reported and not any(x.startswith("FACT: ") and "[" in x for x in facts):
            readings.append("READING: no archived headline explains this move. Run the News Scout, or the move may be "
                            "market-wide or noise.")
        return {"symbol": sym, "facts": facts, "reported": reported, "readings": readings,
                "caveat": "These things happened around the move. Timing alone does not prove what caused it."}


def _link(s: dict) -> str:
    title = s["title"].replace("[", "(").replace("]", ")")
    url = s.get("url") or ""
    return f"[{title}]({url})" if url.startswith(("http://", "https://")) else title


def _label(kind: str) -> str:
    return "FACT" if kind in ("official", "filing") else "REPORTED"


def _window(hours: int) -> str:
    return "last 7 days" if hours >= 168 else f"last {hours}h"


def render_digest(g: dict) -> list[str]:
    week = g["scope"] == "week"
    L = [f"## Top stories ({_window(g['news_hours'])})"]
    L += [f"- {_label(s['kind'])}: {_link(s)} - {s['source']}"
          + (f" ({', '.join(s['tickers'])})" if s["tickers"] else "") for s in g["top_stories"]] \
        or ["- No news archived for this window. Press Collect news (or run `cli news`) first."]
    mv = g["movers"]
    L += ["", f"## Market moves ({'5 trading days' if week else 'last trading day'})"]
    rows = sorted(mv["rows"], key=lambda r: (r["symbol"] not in digest.INDEXES, -abs(r["change"])))
    if rows:
        L += ["| Ticker | Close | Change | vs usual swing |", "|---|---|---|---|"]
        L += [f"| {r['symbol']} | {r['close']} | {r['change']:+.1%} | "
              f"{'n/a' if r['z'] is None else str(abs(r['z'])) + 'x'} |" for r in rows]
        L.append(f"- FACT: prices from {rows[0]['data_label']}. \"vs usual swing\" compares the move with the "
                 "ticker's own daily moves over the past month; 2x or more is unusual.")
    L += [f"- Price data UNAVAILABLE for {e}" for e in mv["errors"][:5]]
    L += ["", f"## What to watch ({'next 7 days' if week else 'today and next trading day'}, through {g['watch_until']})"]
    if g["watch"]:
        for e in g["watch"]:
            who = "market-wide" if e["symbol"] == "*" else e["symbol"]
            L.append(f"- **{e['day']}{' (TODAY)' if e['when'] else ''} {e['kind']}** ({who}, {e['status'].lower()}): "
                     + e["what_to_watch"])
    else:
        L.append("- No scheduled Fed, CPI, jobs, expiration or earnings events on file for this window.")
    L += ["", "## Worth a look today (rule-based readings)"]
    L += [f"- READING: {f}" for f in g["flags"]] or ["- READING: nothing unusual in your watchlist by these rules."]
    L.append("- These are prompts to look closer, not signals. They have not been shown to predict returns.")
    if g["by_ticker"]:
        L += ["", "## News by ticker"]
        for sym, v in sorted(g["by_ticker"].items(), key=lambda kv: -kv[1]["count"]):
            L.append(f"- **{sym}** ({v['count']}): " + "; ".join(f"{_label(h['kind'])}: {_link(h)}" for h in v["headlines"]))
    return L + [""]


def render_markdown(d: dict) -> str:
    week = d.get("scope") == "week"
    title = "Weekly briefing" if week else "Morning briefing"
    L = [f"# {title} - {d['created_at'][:10]}", "",
         f"_Data mode: {d['data_mode']}. FACT = measured or primary source; REPORTED = media headline; "
         "READING = this program's rule-based interpretation. Nothing here is a trade recommendation._", ""]
    if d.get("collect_note"):
        L += [f"_{d['collect_note']}_", ""]
    if d.get("digest"):
        L += render_digest(d["digest"])
    r = d["regime"]
    L += ["## Market regime (SPY)", f"- FACT: labels {', '.join(r['labels'])}" + (f" ({r.get('data_label')})" if r.get("data_label") else "")]
    if r.get("metrics"):
        m = r["metrics"]
        L.append(f"- FACT: price {m.get('price')}, 50d avg {m.get('sma_fast')}, 200d avg {m.get('sma_slow')}, "
                 f"20d realized vol {m.get('realized_vol_20d')}, drawdown from 1y high {m.get('drawdown_from_1y_high')}")
    L += [f"- {r['error']}"] if r.get("error") else []
    vt = r.get("vix_term") or {}
    if vt.get("available"):
        L.append(f"- FACT: VIX term structure {vt['as_of']}: 9-day {vt['vix9d']}, 30-day {vt['vix']}, "
                 f"3-month {vt['vix3m']} ({vt['shape'].replace('_', ' ').lower()}) [Cboe]")
        L.append(f"- READING: {vt['reading']}")
    L += render_positioning(d.get("positioning") or {})
    L += ["", "## Scheduled events (next 14 days)"]
    L += [f"- FACT: {e['day']} {e['kind']} {e['symbol'] if e['symbol'] != '*' else '(market-wide)'} - {e['status'].lower()}"
          for e in d["events"]] or ["- None on file."]
    if any(e["kind"] in ("FOMC", "CPI", "JOBS") for e in d["events"]):
        L.append("- READING: a macro release falls inside a typical 2-8 week hold; expect wider moves around it.")
    n = d["news"]
    L += ["", f"## Official releases ({_window(n.get('hours', 48))})"] + ([f"- FACT: {i['title']} [{i['source']}]" for i in n["official"]] or ["- None collected."])
    L += ["", "## Company filings (SEC EDGAR)"] + ([f"- FACT: {i['title']}" for i in n["filings"]] or ["- None collected (needs OA_SEC_USER_AGENT)."])
    L += ["", "## Headlines (media, reported)"] + ([f"- REPORTED: {i['title']} [{i['source']}]" for i in n["media"]] or ["- None collected."])
    if d["sentiment"]:
        L += ["", "## Sentiment gauge (descriptive, not validated)", "| Ticker | Score | Band | Confidence | Chatter spike |", "|---|---|---|---|---|"]
        for s, v in d["sentiment"].items():
            sp = v["chatter"]["spike"]
            L.append(f"| {s} | {v['score'] if v['score'] is not None else 'n/a'} | {v['band']} | {v['confidence']} | "
                     f"{'n/a' if sp is None else 'yes' if sp else 'no'} |")
    if d["flow"]:
        L += ["", "## Options activity (14-60 day expiries)", "| Ticker | Volume | Put/Call vol | Put/Call OI | Unusual | vs baseline |",
              "|---|---|---|---|---|---|"]
        for s, v in d["flow"].items():
            if v.get("error"):
                L.append(f"| {s} | {v['error']} | | | | |")
            else:
                L.append(f"| {s} | {v['total_volume']:,} | {v['pc_volume_ratio']} | {v['pc_oi_ratio']} | {v['unusual_count']} | "
                         f"{v.get('volume_vs_baseline', 'n/a')} |")
        L.append("- " + next(iter(d["flow"].values()))["intent_note"])
    L += ["", "## Approved-strategy scanner"]
    sc = d.get("scan")
    if not sc:
        L.append("- Scanner not run.")
    elif not isinstance(sc.get("ideas"), list):
        L.append("- NO QUALIFYING SETUPS from owner-approved strategies today.")
    else:
        for i in sc["ideas"]:
            L.append(f"- FACT: {i['symbol']} {i['structure']} exp {i['expiry']} (strategy v{i['strategy_version']}, "
                     f"max loss {i['max_loss']}, risk check: {i['risk'].get('decision')})")
    if isinstance(sc, dict) and sc.get("experimental"):
        L.append(f"- {len(sc['experimental'])} experimental signal(s) from strategies still in paper probation (research only).")
    L += ["", "## Risks and data limitations",
          "- Sentiment and flow readings have NOT been shown to predict returns; they do not change any strategy.",
          "- Media headlines may be wrong, late or opinion. Official and filing items are primary sources.",
          "- Yahoo data is unofficial and delayed. Free chains do not show trade direction."
          if d["data_mode"] == "YAHOO_UNOFFICIAL" else f"- Data mode is {d['data_mode']}; check labels before trusting numbers."]
    return "\n".join(L) + "\n"


def render_positioning(pos: dict) -> list[str]:
    if not pos:
        return []
    L = ["", "## Positioning (FINRA short volume, CFTC futures)"]
    f, c = pos.get("finra") or {}, pos.get("cftc") or {}
    if pos.get("error"):
        L.append(f"- {pos['error']}")
    if c.get("available"):
        for r in c["rows"]:
            ch = r.get("lev_funds_net_change_1w")
            L.append(f"- FACT: {r['contract']} ({r['report_date']}): hedge funds net {r['lev_funds_net']:+,} contracts"
                     + (f" ({ch:+,} on the week)" if ch is not None else "")
                     + f", asset managers net {r['asset_mgr_net']:+,} [CFTC]")
        top = c["rows"][0]
        L.append(f"- READING ({top['contract']}): {top['reading']}")
    elif c:
        L.append(f"- {c.get('note', 'CFTC data unavailable')}")
    if f.get("available"):
        odd = [r for r in f["rows"] if r["flag"] != "NORMAL"]
        L.append(f"- FACT: FINRA short volume {f['as_of']}: "
                 + ", ".join(f"{r['symbol']} {r['short_ratio']:.0%}" for r in f["rows"]))
        for r in odd:
            word = "above" if r["flag"] == "UNUSUAL_HIGH" else "below"
            L.append(f"- READING: {r['symbol']} short volume is {abs(r['change_vs_avg']):.0%} points {word} its 10-day "
                     f"average ({r['avg_10d']:.0%}); worth a look, not a signal by itself.")
    elif f:
        L.append(f"- {f.get('note', 'FINRA data unavailable')}")
    return L
