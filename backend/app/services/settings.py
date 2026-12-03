"""Global (not per-user) ArrHub settings stored in the key/value table."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..db import KeyValue

ARRHUB_GUEST_KEY = "system:arrhub_guest"


def arrhub_guest(db: Session) -> dict | None:
    """The Proxmox guest ArrHub itself runs in: {"integration_id": int, "vmid": str} (D24)."""
    row = db.get(KeyValue, ARRHUB_GUEST_KEY)
    return row.value if row and row.value.get("vmid") else None


def set_arrhub_guest(db: Session, value: dict | None) -> None:
    row = db.get(KeyValue, ARRHUB_GUEST_KEY)
    if row:
        row.value = value or {}
    else:
        db.add(KeyValue(key=ARRHUB_GUEST_KEY, value=value or {}))
    db.commit()
