"""Small helpers for settings kept in the key/value table."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..db import KeyValue


def kv_get(db: Session, key: str) -> dict[str, Any]:
    row = db.get(KeyValue, key)
    return dict(row.value or {}) if row else {}


def kv_put(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(KeyValue, key)
    if row:
        row.value = value
    else:
        db.add(KeyValue(key=key, value=value))
    db.commit()
