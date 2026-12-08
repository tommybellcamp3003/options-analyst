"""News Scout (spec Agent: News Scout) - free public sources only.

Sources and how they are labelled:
  * official  - Federal Reserve, BLS and SEC press feeds: primary facts.
  * filing    - SEC EDGAR company filings (8-K, 10-Q, Form 4 ...): primary facts.
  * media     - headline RSS feeds and Yahoo's per-ticker news list: REPORTED
                headlines, which can be wrong, late or opinion.

Only headlines, links and timestamps are stored. Article bodies are never
scraped and paywalls are never bypassed. Every item records when WE first
saw it (``observed_at``) as well as when the source says it was published,
so later research cannot accidentally use news before it was known.

Text inside a headline is data. Nothing in a feed can change what this
program does.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from defusedxml import ElementTree as SafeET

from ..audit import audit
from ..safety import SafeClient
from .archive import IntelArchive, now
from .text import norm_key, tag_tickers, tone

SEED = Path(__file__).resolve().parents[2] / "data_seed" / "news_feeds.json"
# Some public feeds (notably bls.gov) answer "403 Access Denied" to the default
# python-httpx User-Agent. A standard browser string is accepted. SEC requests
# keep their own contact User-Agent, which the SEC requires.
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")
FEED_HEADERS = {"User-Agent": BROWSER_UA, "Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"}
MAX_ITEM_AGE_DAYS = 14  # feed items published longer ago than this are skipped, not archived
SEC_FORMS = {"8-K": "material event", "10-Q": "quarterly report", "10-K": "annual report", "4": "insider transaction",
             "S-1": "registration", "SC 13D": "activist stake", "SC 13G": "large passive stake", "DEF 14A": "proxy"}


def load_feed_config(path: Path = SEED) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _when(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        d = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_rss(xml_text: str) -> list[dict]:
    """RSS 2.0 or Atom -> [{title, url, published_at}]. Uses defusedxml (no entity attacks)."""
    root = SafeET.fromstring(xml_text)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        if title:
            out.append({"title": title, "url": (it.findtext("link") or "").strip() or None,
                        "published_at": _when(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))})
    atom = "{http://www.w3.org/2005/Atom}"
    for it in root.iter(f"{atom}entry"):
        title = (it.findtext(f"{atom}title") or "").strip()
        link = it.find(f"{atom}link")
        if title:
            out.append({"title": title, "url": link.get("href") if link is not None else None,
                        "published_at": _when(it.findtext(f"{atom}updated") or it.findtext(f"{atom}published"))})
    return out


def parse_yahoo_news(items: list) -> list[dict]:
    """yfinance ``Ticker.news`` has two shapes (old flat, new nested under 'content'); accept both."""
    out = []
    for raw in items or []:
        c = raw.get("content") if isinstance(raw, dict) and isinstance(raw.get("content"), dict) else raw
        if not isinstance(c, dict):
            continue
        title = (c.get("title") or "").strip()
        if not title:
            continue
        url = c.get("link") or (c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url")
        pub = c.get("pubDate") or c.get("displayTime")
        ts = c.get("providerPublishTime")
        published = datetime.fromtimestamp(ts, timezone.utc) if isinstance(ts, (int, float)) else _when(pub)
        publisher = c.get("publisher") or (c.get("provider") or {}).get("displayName")
        out.append({"title": title, "url": url, "published_at": published, "publisher": publisher})
    return out


@dataclass
class CollectReport:
    started_at: str
    new_items: int = 0
    seen_before: int = 0
    sources: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__


class SecEdgar:
    """SEC EDGAR JSON API. The SEC requires a User-Agent that names the
    requester with a contact (OA_SEC_USER_AGENT, e.g. "Options Analyst you@example.com").
    Without it, EDGAR is skipped and that is reported, never faked."""

    def __init__(self, user_agent: str | None, client: SafeClient | None = None):
        self.user_agent = user_agent
        self.client = client or (SafeClient(headers={"User-Agent": user_agent}) if user_agent else None)
        self._ciks: dict[str, int] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.user_agent and self.client)

    def cik(self, ticker: str) -> int | None:
        if self._ciks is None:
            data = self.client.get("https://www.sec.gov/files/company_tickers.json").json()
            self._ciks = {v["ticker"].upper(): int(v["cik_str"]) for v in data.values()}
        return self._ciks.get(ticker.upper())

    def recent_filings(self, ticker: str, days: int = 30) -> list[dict]:
        cik = self.cik(ticker)
        if cik is None:
            return []  # ETFs such as SPY are not operating companies with this feed
        sub = self.client.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
        return parse_sec_submissions(sub, ticker, days)


def parse_sec_submissions(sub: dict, ticker: str, days: int = 30, today: datetime | None = None) -> list[dict]:
    r = (sub.get("filings") or {}).get("recent") or {}
    forms, dates = r.get("form", []), r.get("filingDate", [])
    accs, docs = r.get("accessionNumber", []), r.get("primaryDocument", [])
    cik = int(sub.get("cik", 0) or 0)
    cutoff = (today or now()).date() - timedelta(days=days)
    out = []
    for i, form in enumerate(forms):
        if form not in SEC_FORMS:
            continue
        d = datetime.fromisoformat(dates[i]).replace(tzinfo=timezone.utc)
        if d.date() < cutoff:
            continue
        acc = accs[i].replace("-", "") if i < len(accs) else ""
        url = (f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{docs[i]}" if acc and i < len(docs) else None)
        out.append({"ticker": ticker, "form": form, "title": f"{ticker} filed Form {form} ({SEC_FORMS[form]})",
                    "published_at": d, "url": url})
    return out


class NewsScout:
    def __init__(self, archive: IntelArchive, client: SafeClient | None = None, yahoo=None,
                 sec: SecEdgar | None = None, config: dict | None = None, universe: list[str] | None = None):
        self.archive = archive
        self.client = client or SafeClient(headers=FEED_HEADERS)
        self.yahoo = yahoo
        self.config = config or load_feed_config()
        self.companies: dict[str, list[str]] = self.config["companies"]
        self.universe = universe or list(self.companies)
        ua = os.environ.get("OA_SEC_USER_AGENT")
        self.sec = sec if sec is not None else SecEdgar(ua)
        # Feeds can go dead and keep serving years-old items; without this they
        # would be archived as if first seen today and show up in briefings.
        self.max_age_days: int | None = MAX_ITEM_AGE_DAYS

    def _fresh(self, published_at: datetime | None) -> bool:
        if self.max_age_days is None or published_at is None:
            return True
        return published_at >= now() - timedelta(days=self.max_age_days)

    def _store(self, title: str, url: str | None, published_at, source: str, kind: str, scope: str,
               tickers: list[str] | None = None, extra: dict | None = None) -> bool:
        tg = sorted(set((tickers or []) + tag_tickers(title, self.companies)))
        t = tone(title)
        return self.archive.add_news({
            "key": norm_key(title), "source": source, "kind": kind, "scope": scope, "title": title[:1000], "url": url,
            "published_at": published_at, "observed_at": now(), "tickers": tg, "tone": t["score"] if t["hits"] else None,
            "tone_hits": t["hits"], "extra": {"tone_words": t["positive"] + t["negative"], **(extra or {})}})

    def _tally(self, rep: CollectReport, name: str, results: list[bool] | None, error: str | None = None) -> None:
        results = results or []
        rep.new_items += sum(results)
        rep.seen_before += len(results) - sum(results)
        rep.sources.append({"source": name, "items": len(results), "new": sum(results), "error": error})

    def collect(self) -> dict:
        rep = CollectReport(started_at=now().isoformat())
        for f in self.config["feeds"]:
            if f.get("needs_sec_user_agent") and not self.sec.enabled:
                self._tally(rep, f["name"], None, "SKIPPED: set OA_SEC_USER_AGENT (SEC requires a contact in the User-Agent)")
                continue
            try:
                client = self.sec.client if f.get("needs_sec_user_agent") else self.client
                items = [i for i in parse_rss(client.get(f["url"]).text) if self._fresh(i["published_at"])]
                self._tally(rep, f["name"], [self._store(i["title"], i["url"], i["published_at"], f["name"], f["kind"],
                                                         f["scope"]) for i in items[:60]])
            except Exception as exc:  # noqa: BLE001
                self._tally(rep, f["name"], None, f"UNAVAILABLE: {exc}")
        if self.yahoo is not None:
            for sym in self.universe:
                try:
                    items = [i for i in parse_yahoo_news(self.yahoo.news(sym)) if self._fresh(i["published_at"])]
                    self._tally(rep, f"Yahoo Finance news ({sym})", [
                        self._store(i["title"], i["url"], i["published_at"], f"Yahoo/{i['publisher'] or 'unknown'}",
                                    "media", "company", [sym]) for i in items[:25]])
                except Exception as exc:  # noqa: BLE001
                    self._tally(rep, f"Yahoo Finance news ({sym})", None, f"UNAVAILABLE: {exc}")
        if self.sec.enabled:
            for sym in self.universe:
                try:
                    fl = self.sec.recent_filings(sym)
                    self._tally(rep, f"SEC EDGAR ({sym})", [
                        self._store(x["title"] + f" on {x['published_at'].date()}", x["url"], x["published_at"],
                                    "SEC EDGAR", "filing", "company", [sym], {"form": x["form"]}) for x in fl])
                except Exception as exc:  # noqa: BLE001
                    self._tally(rep, f"SEC EDGAR ({sym})", None, f"UNAVAILABLE: {exc}")
        else:
            self._tally(rep, "SEC EDGAR filings", None, "SKIPPED: set OA_SEC_USER_AGENT to enable company filings")
        audit("intel.news.collect", {"new": rep.new_items, "seen_before": rep.seen_before,
                                     "errors": sum(1 for s in rep.sources if s["error"])})
        return rep.as_dict()


def insider_filing_count(archive: IntelArchive, ticker: str, days: int = 30) -> int | None:
    """Count of Form 4 filings seen in the window. None if EDGAR was never collected."""
    items = [n for n in archive.recent_news(now() - timedelta(days=days), ticker, limit=1000) if n["kind"] == "filing"]
    if not items:
        return None
    return sum(1 for n in items if (n.get("extra") or {}).get("form") == "4")
