"""Append-only audit log (JSON lines). Nothing in the system deletes or edits it."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()


def audit_path() -> Path:
    return Path(os.environ.get("OA_AUDIT_LOG", "var/audit.jsonl"))


def audit(event: str, payload: dict | None = None) -> dict:
    record = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **(payload or {})}
    path = audit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str) + "\n")
    return record


def read_audit(limit: int = 200) -> list[dict]:
    path = audit_path()
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(l) for l in lines if l.strip()]
