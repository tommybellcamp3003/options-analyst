"""Wires the Phase 3 agents together for the API and the command line."""
from __future__ import annotations

from datetime import date, timedelta

from .archive import IntelArchive
from .briefing import Editor
from .flow import FlowScout
from .news import NewsScout
from .research import evaluate_feature
from .sentiment import SentimentGauge

FEATURES = ["sentiment_score", "social_bull_share", "news_tone", "chatter_msgs_per_hour",
            "pc_volume_ratio", "pc_oi_ratio", "unusual_count", "volume_vs_baseline"]


class IntelDesk:
    def __init__(self, settings, store, provider, calendar, scan_fn=None, client=None, yahoo="auto"):
        self.settings, self.provider = settings, provider
        self.archive = IntelArchive(store)
        if yahoo == "auto":
            yahoo = provider if hasattr(provider, "news") else None
        self.news = NewsScout(self.archive, client=client, yahoo=yahoo, universe=settings.universe)
        self.sentiment = SentimentGauge(self.archive, client=client)
        self.flow = FlowScout(provider, self.archive)
        self.editor = Editor(self.archive, provider, calendar, settings.universe, settings.data_mode,
                             self.sentiment, self.flow, scan_fn, collect_fn=self.news.collect)

    def evaluate_all(self, horizon: int = 10) -> list[dict]:
        today = date.today()
        closes = {}
        for sym in self.settings.universe:
            try:
                h = self.provider.history(sym, today - timedelta(days=800), today)
                closes[sym] = [(b.day, b.close) for b in h.bars]
            except Exception:  # noqa: BLE001
                continue
        return [evaluate_feature(self.archive, f, closes, horizon) for f in FEATURES]
