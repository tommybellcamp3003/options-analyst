"""Point-in-time archive for Phase 3 inputs (spec §10, §11, §16).

Every news item, sentiment reading, flow reading and briefing is stored with
the time it was observed (``observed_at``) and, where known, when it was
published. Features are append-only so that later research can test them
out-of-sample exactly as they were known at the time (no hindsight).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Float, Integer, String, Table, Text, insert, select

from ..store import Store, metadata

news_items = Table(
    "news_items", metadata,
    Column("id", Integer, primary_key=True),
    Column("key", String(40), nullable=False, unique=True),
    Column("source", String(80), nullable=False),
    Column("kind", String(16), nullable=False),        # official | media | filing | social
    Column("scope", String(16), nullable=False),       # macro | company | market | regulatory
    Column("title", Text, nullable=False),
    Column("url", Text),
    Column("published_at", DateTime(timezone=True)),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("tickers", JSON, nullable=False),
    Column("tone", Float), Column("tone_hits", Integer),
    Column("extra", JSON),
)

features = Table(
    "feature_archive", metadata,
    Column("id", Integer, primary_key=True),
    Column("observed_at", DateTime(timezone=True), nullable=False, index=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("feature", String(48), nullable=False, index=True),
    Column("value", Float),
    Column("confidence", String(12)),
    Column("source", String(64), nullable=False),
    Column("method_version", String(16), nullable=False),
    Column("detail", JSON),
)

briefings = Table(
    "briefings", metadata,
    Column("id", Integer, primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("markdown", Text, nullable=False),
    Column("data", JSON, nullable=False),
)


def now() -> datetime:
    return datetime.now(timezone.utc)


class IntelArchive:
    def __init__(self, store: Store):
        self.store = store
        metadata.create_all(store.engine)

    def add_news(self, item: dict) -> bool:
        """Insert unless an item with the same duplicate key exists. Returns True if new."""
        with self.store.engine.begin() as c:
            if c.execute(select(news_items.c.id).where(news_items.c.key == item["key"])).first():
                return False
            c.execute(insert(news_items).values(**item))
            return True

    def recent_news(self, since: datetime, ticker: str | None = None, limit: int = 200) -> list[dict]:
        with self.store.engine.connect() as c:
            q = (select(news_items).where(news_items.c.observed_at >= since)
                 .order_by(news_items.c.published_at.desc().nullslast(), news_items.c.id.desc()).limit(limit))
            rows = [dict(r) for r in c.execute(q).mappings().all()]
        return [r for r in rows if ticker is None or ticker in (r["tickers"] or [])]

    def add_feature(self, ticker: str, feature: str, value: float | None, source: str, method_version: str,
                    confidence: str | None = None, detail: dict | None = None, observed_at: datetime | None = None) -> None:
        with self.store.engine.begin() as c:
            c.execute(insert(features).values(
                observed_at=observed_at or now(), ticker=ticker, feature=feature, value=value, confidence=confidence,
                source=source, method_version=method_version, detail=json.loads(json.dumps(detail or {}, default=str))))

    def feature_history(self, feature: str, ticker: str | None = None) -> list[dict]:
        with self.store.engine.connect() as c:
            q = select(features).where(features.c.feature == feature).order_by(features.c.observed_at)
            if ticker:
                q = q.where(features.c.ticker == ticker)
            return [dict(r) for r in c.execute(q).mappings().all()]

    def save_briefing(self, markdown: str, data: dict) -> int:
        with self.store.engine.begin() as c:
            return c.execute(insert(briefings).values(created_at=now(), markdown=markdown,
                                                      data=json.loads(json.dumps(data, default=str)))).inserted_primary_key[0]

    def briefings(self, limit: int = 30) -> list[dict]:
        with self.store.engine.connect() as c:
            q = select(briefings.c.id, briefings.c.created_at).order_by(briefings.c.id.desc()).limit(limit)
            return [dict(r) for r in c.execute(q).mappings().all()]

    def briefing(self, bid: int) -> dict | None:
        with self.store.engine.connect() as c:
            r = c.execute(select(briefings).where(briefings.c.id == bid)).mappings().first()
            return dict(r) if r else None
