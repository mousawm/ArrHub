"""The Brain's decision log and memory (tables brain_actions and brain_memory)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from ...db import BrainAction, BrainMemory, SessionLocal, utcnow

KEEP_DAYS = 90
MEMORY_DAYS = 120


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def record(rule: str, fingerprint: str, title: str, reason: str, action: str, data: dict[str, Any] | None = None, *, status: str = "done",
           automatic: bool = True, integration_id: int | None = None, error: str = "") -> None:
    """Add a finished (or failed) decision, replacing the open suggestion it came from."""
    with SessionLocal() as db:
        db.query(BrainAction).filter(BrainAction.fingerprint == fingerprint, BrainAction.status == "suggested").delete()
        if status == "failed":  # keep one failure per thing, not one per retry
            db.query(BrainAction).filter(BrainAction.fingerprint == fingerprint, BrainAction.status == "failed").delete()
        db.add(BrainAction(rule=rule, fingerprint=fingerprint[:255], title=title[:255], reason=reason, action=action[:255], data=data or {}, status=status,
                           automatic=automatic, integration_id=integration_id, error=error[:1000]))
        db.commit()


class Memory:
    """Key/value memory with first-seen and last-seen times."""

    @staticmethod
    def get(key: str) -> BrainMemory | None:
        with SessionLocal() as db:
            return db.get(BrainMemory, key[:255])

    @staticmethod
    def like(prefix: str) -> dict[str, BrainMemory]:
        with SessionLocal() as db:
            return {r.key: r for r in db.query(BrainMemory).filter(BrainMemory.key.startswith(prefix, autoescape=True)).all()}

    @staticmethod
    def put(key: str, data: dict[str, Any] | None = None, *, restart: bool = False) -> BrainMemory:
        with SessionLocal() as db:
            row = db.get(BrainMemory, key[:255])
            if not row:
                row = BrainMemory(key=key[:255], first=utcnow())
                db.add(row)
            elif restart:
                row.first = utcnow()
            row.last = utcnow()
            if data is not None:
                row.data = data
            db.commit()
            return row

    @staticmethod
    def drop(*keys: str) -> None:
        if keys:
            with SessionLocal() as db:
                for i in range(0, len(keys), 400):
                    db.query(BrainMemory).filter(BrainMemory.key.in_([k[:255] for k in keys[i:i + 400]])).delete()
                db.commit()


def tidy() -> None:
    now = utcnow()
    with SessionLocal() as db:
        # Dismissals are kept: they're what "keep this" means.
        db.query(BrainAction).filter(BrainAction.status.in_(("done", "failed")), BrainAction.created < now - timedelta(days=KEEP_DAYS)).delete()
        db.query(BrainMemory).filter(BrainMemory.last < now - timedelta(days=MEMORY_DAYS)).delete()
        db.commit()
