from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import AuditLog, KeyValue, User, get_db
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["system"])
VERSION = "0.1.0"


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
