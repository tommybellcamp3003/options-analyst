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
from .archive import IntelArchive, now

OUT_DIR = Path("var/briefings")


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+.1%}"


class Editor:
    def __init__(self, archive: IntelArchive, provider, calendar, universe: list[str], data_mode: str,
                 sentiment=None, flow=None, scan_fn=None, out_dir: Path = OUT_DIR):
        self.archive, self.provider, self.calendar = archive, provider, calendar
        self.universe, self.data_mode = universe, data_mode
        self.sentiment, self.flow, self.scan_fn = sentiment, flow, scan_fn
        self.out_dir = out_dir

    # ------------------------------------------------------------ pieces
    def _regime(self, today: date) -> dict:
        try:
            h = self.provider.history("SPY", today - timedelta(days=420), today)
            rg = detect_regime([b.close for b in h.bars], h.bars[-1].day)
            return {"labels": rg.labels, "metrics": rg.metrics, "notes": rg.notes, "data_label": h.provenance.label}
        except Exception as exc:  # noqa: BLE001
            return {"labels": ["UNCERTAIN"], "error": f"DATA UNAVAILABLE: {exc}"}

    def _news(self, hours: int = 48) -> dict:
        items = self.archive.recent_news(now() - timedelta(hours=hours), limit=400)
        pick = lambda kind, n: [{k: i[k] for k in ("title", "source", "url", "tickers", "tone")} |  # noqa: E731
                                {"published_at": i["published_at"].isoformat() if i["published_at"] else None}
                                for i in items if i["kind"] == kind][:n]
        return {"official": pick("official", 10), "filings": pick("filing", 15), "media": pick("media", 12),
                "total": len(items)}

    def build(self, include_flow: bool = True, include_sentiment: bool = True) -> dict:
        today = date.today()
        data = {"created_at": now().isoformat(), "data_mode": self.data_mode, "regime": self._regime(today),
                "events": [e.__dict__ | {"day": e.day.isoformat()} for e in self.calendar.between(today, today + timedelta(days=14))],
                "news": self._news()}
        data["sentiment"] = {s: self.sentiment.read(s) for s in self.universe} if include_sentiment and self.sentiment else {}
        data["flow"] = {s: self.flow.read(s, today) for s in self.universe} if include_flow and self.flow else {}
        data["scan"] = self.scan_fn() if self.scan_fn else None
        md = render_markdown(data)
        bid = self.archive.save_briefing(md, data)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / f"{today.isoformat()}-{bid}.md").write_text(md, encoding="utf-8")
        audit("intel.briefing", {"id": bid, "news": data["news"]["total"]})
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


def render_markdown(d: dict) -> str:
    L = [f"# Morning briefing - {d['created_at'][:10]}", "",
         f"_Data mode: {d['data_mode']}. FACT = measured or primary source; REPORTED = media headline; "
         "READING = this program's rule-based interpretation. Nothing here is a trade recommendation._", ""]
    r = d["regime"]
    L += ["## Market regime (SPY)", f"- FACT: labels {', '.join(r['labels'])}" + (f" ({r.get('data_label')})" if r.get("data_label") else "")]
    if r.get("metrics"):
        m = r["metrics"]
        L.append(f"- FACT: price {m.get('price')}, 50d avg {m.get('sma_fast')}, 200d avg {m.get('sma_slow')}, "
                 f"20d realized vol {m.get('realized_vol_20d')}, drawdown from 1y high {m.get('drawdown_from_1y_high')}")
    L += [f"- {r['error']}"] if r.get("error") else []
    L += ["", "## Scheduled events (next 14 days)"]
    L += [f"- FACT: {e['day']} {e['kind']} {e['symbol'] if e['symbol'] != '*' else '(market-wide)'} - {e['status'].lower()}"
          for e in d["events"]] or ["- None on file."]
    if any(e["kind"] in ("FOMC", "CPI", "JOBS") for e in d["events"]):
        L.append("- READING: a macro release falls inside a typical 2-8 week hold; expect wider moves around it.")
    n = d["news"]
    L += ["", "## Official releases (last 48h)"] + ([f"- FACT: {i['title']} [{i['source']}]" for i in n["official"]] or ["- None collected."])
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
