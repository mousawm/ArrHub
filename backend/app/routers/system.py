from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import AuditLog, KeyValue, User, get_db
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["system"])
from ..version import VERSION  # noqa: E402


@router.get("/health")
def health():
    return {"status": "ok", "version": VERSION}


@router.get("/audit", dependencies=[Depends(get_current_user)])
def audit_log(limit: int = Query(100, le=500), offset: int = 0, db: Session = Depends(get_db)):
    rows = db.query(AuditLog).order_by(AuditLog.ts.desc()).offset(offset).limit(limit).all()
    return [{"id": r.id, "ts": r.ts, "username": r.username, "action": r.action, "target": r.target,
             "details": r.details, "ip": r.ip} for r in rows]


PREF_KEYS = {"appearance", "home_layout", "home_settings", "sidebar"}


@router.get("/prefs/{key}")
def get_pref(key: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(KeyValue, f"user:{user.id}:{key}") if key in PREF_KEYS else None
    return row.value if row else {}


@router.put("/prefs/{key}")
def put_pref(key: str, value: dict, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if key not in PREF_KEYS:
        from fastapi import HTTPException
        raise HTTPException(404, "Unknown preference")
    k = f"user:{user.id}:{key}"
    row = db.get(KeyValue, k)
    if row:
        row.value = value
    else:
        db.add(KeyValue(key=k, value=value))
    db.commit()
    return value


class ArrhubGuestIn(BaseModel):
    integration_id: int | None = None
    vmid: str | None = Field(None, pattern=r"^\d{1,9}$")


@router.get("/settings/arrhub-guest", dependencies=[Depends(get_current_user)])
def get_arrhub_guest(db: Session = Depends(get_db)):
    from ..services.settings import arrhub_guest
    return arrhub_guest(db) or {"integration_id": None, "vmid": None}


@router.put("/settings/arrhub-guest")
def put_arrhub_guest(body: ArrhubGuestIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Which Proxmox guest runs ArrHub, so power dialogs can warn that ArrHub will go offline (D24)."""
    from ..audit import audit
    from ..db import Integration
    from ..services.settings import arrhub_guest, set_arrhub_guest
    if body.vmid and not (body.integration_id and db.get(Integration, body.integration_id)):
        raise HTTPException(422, "Choose the Proxmox integration that hosts ArrHub")
    before = arrhub_guest(db)
    value = {"integration_id": body.integration_id, "vmid": body.vmid} if body.vmid else None
    set_arrhub_guest(db, value)
    audit(db, request, user, "settings.arrhub_guest", "ArrHub", {"from": (before or {}).get("vmid"), "to": body.vmid})
    return value or {"integration_id": None, "vmid": None}
