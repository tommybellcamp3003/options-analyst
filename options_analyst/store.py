"""Persistence. SQLite by default (zero setup for Phase 1); the same
SQLAlchemy code runs on PostgreSQL by setting OA_DATABASE_URL. Raw market
snapshots and paper transactions are append-only: there is no update or
delete method for them in this module."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    JSON, Column, DateTime, Float, Integer, MetaData, String, Table, create_engine, insert, select,
)

metadata = MetaData()

snapshots = Table(
    "market_snapshots", metadata,
    Column("id", Integer, primary_key=True),
    Column("kind", String(16), nullable=False),  # quote | chain | history
    Column("symbol", String(32), nullable=False, index=True),
    Column("source", String(64), nullable=False),
    Column("label", String(32), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("ingested_at", DateTime(timezone=True), nullable=False),
    Column("quality_ok", Integer, nullable=False),
    Column("quality", JSON, nullable=False),
    Column("payload", JSON, nullable=False),
)

transactions = Table(
    "paper_transactions", metadata,
    Column("id", Integer, primary_key=True),
    Column("portfolio", String(16), nullable=False, index=True),  # LABORATORY | PROBATION | APPROVED
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("action", String(16), nullable=False),  # DEPOSIT | OPEN | CLOSE | EXPIRE
    Column("position_id", String(64)),
    Column("instrument", String(64)),
    Column("underlying", String(16)),
    Column("quantity", Integer),
    Column("price", Float),
    Column("fees", Float),
    Column("cash_delta", Float, nullable=False),
    Column("meta", JSON),
)


class Store:
    def __init__(self, url: str | None = None):
        url = url or os.environ.get("OA_DATABASE_URL", "sqlite:///var/options_analyst.db")
        if url.startswith("sqlite:///") and not url.startswith("sqlite:///:memory:"):
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(url, future=True)
        metadata.create_all(self.engine)

    # ---- snapshots -------------------------------------------------------
    def save_snapshot(self, kind: str, symbol: str, provenance, quality: dict, payload) -> int:
        with self.engine.begin() as c:
            res = c.execute(insert(snapshots).values(
                kind=kind, symbol=symbol, source=provenance.source, label=provenance.label,
                as_of=provenance.as_of, ingested_at=provenance.ingested_at, quality_ok=int(quality["ok"]),
                quality=quality, payload=json.loads(json.dumps(payload, default=str)),
            ))
            return res.inserted_primary_key[0]

    def latest_snapshots(self, limit: int = 50) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(select(snapshots).order_by(snapshots.c.id.desc()).limit(limit)).mappings().all()
            return [dict(r) | {"payload": None} for r in rows]

    # ---- paper transactions ---------------------------------------------
    def append_tx(self, **values) -> int:
        values.setdefault("ts", datetime.now(timezone.utc))
        with self.engine.begin() as c:
            return c.execute(insert(transactions).values(**values)).inserted_primary_key[0]

    def transactions(self, portfolio: str) -> list[dict]:
        with self.engine.connect() as c:
            q = select(transactions).where(transactions.c.portfolio == portfolio).order_by(transactions.c.id)
            return [dict(r) for r in c.execute(q).mappings().all()]
