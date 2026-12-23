from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import Alert, Integration, User, get_db
from ..security import get_current_user
from ..services.attention import attention, per_app
from .home import _aware, bell_count

router = APIRouter(prefix="/api/alerts", tags=["alerts"], dependencies=[Depends(get_current_user)])


def serialize(a: Alert, names: dict[int, str], now: datetime) -> dict:
    snoozed = bool(a.snoozed_until and _aware(a.snoozed_until) > now)
    state = "resolved" if a.resolved_at else ("snoozed" if snoozed else ("acknowledged" if a.acknowledged_at else "active"))
    return {"id": a.id, "severity": a.severity, "category": a.category, "title": a.title, "message": a.message,
            "link": a.link, "integration_id": a.integration_id, "integration_name": names.get(a.integration_id or -1),
            "first_seen": a.first_seen, "last_seen": a.last_seen, "resolved_at": a.resolved_at,
            "acknowledged_at": a.acknowledged_at, "snoozed_until": a.snoozed_until if snoozed else None, "state": state}


@router.get("")
def list_alerts(state: Literal["open", "resolved", "all"] = "open", db: Session = Depends(get_db)):
    q = db.query(Alert)
    if state == "open":
        q = q.filter(Alert.resolved_at.is_(None))
    elif state == "resolved":
        q = q.filter(Alert.resolved_at.is_not(None))
    rows = q.order_by(Alert.last_seen.desc()).limit(500).all()
    names = {i.id: i.name for i in db.query(Integration).all()}
    now = datetime.now(timezone.utc)
    rank = {"error": 0, "warning": 1, "info": 2}
    out = [serialize(a, names, now) for a in rows]
    if state == "open":
        out.sort(key=lambda a: (a["state"] != "active", rank.get(a["severity"], 3)))
    return out


@router.get("/count")
def count(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The bell's count (alerts), and per app how many problems it has now (with or without an alert)."""
    rows = db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()
    return {"count": bell_count(db), "apps": per_app(attention(db, rows, user.id)["items"])}


class SnoozeIn(BaseModel):
    minutes: int = Field(ge=5, le=60 * 24 * 30)


def _get(db: Session, aid: int) -> Alert:
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404, "Alert not found")
    return a


@router.post("/{aid}/ack")
def ack(aid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    a = _get(db, aid)
    a.acknowledged_at = datetime.now(timezone.utc)
    db.commit()
    audit(db, request, user, "alert.ack", a.title)
    return {"ok": True}


@router.post("/{aid}/unack")
def unack(aid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    a = _get(db, aid)
    a.acknowledged_at, a.snoozed_until = None, None
    db.commit()
    audit(db, request, user, "alert.unack", a.title)
    return {"ok": True}


@router.post("/{aid}/snooze")
def snooze(aid: int, body: SnoozeIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    a = _get(db, aid)
    a.snoozed_until = datetime.now(timezone.utc) + timedelta(minutes=body.minutes)
    db.commit()
    audit(db, request, user, "alert.snooze", a.title, {"minutes": body.minutes})
    return {"ok": True}


@router.post("/ack-all")
def ack_all(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc)
    rows = db.query(Alert).filter(Alert.resolved_at.is_(None), Alert.acknowledged_at.is_(None)).all()
    for a in rows:
        a.acknowledged_at = now
    db.commit()
    audit(db, request, user, "alert.ack_all", "", {"count": len(rows)})
    return {"ok": True, "count": len(rows)}
