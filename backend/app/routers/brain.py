"""The Brain: rules, suggestions, the decision log and the seeding board (D41)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import BrainAction, User, get_db, utcnow
from ..reasons import explain_all
from ..security import get_current_user
from ..services.brain import engine as brain
from ..services.brain.rules import RULES
from ..services.crossapp import app_ref
from .discover import enabled_rows

router = APIRouter(prefix="/api/brain", tags=["brain"], dependencies=[Depends(get_current_user)])


def _action(a: BrainAction, apps: dict[int, dict]) -> dict[str, Any]:
    rule = RULES.get(a.rule)
    return {"id": a.id, "ts": a.created, "rule": a.rule, "rule_label": rule.label if rule else "Synced lists", "status": a.status, "title": a.title, "action": a.action,
            "reason": a.reason, "automatic": a.automatic, "app": apps.get(a.integration_id or 0), "error": a.error or None, "reasons": explain_all([a.error], (apps.get(a.integration_id or 0) or {}).get("name") or "The app"), "destructive": bool(rule and rule.destructive),
            "size": (a.data or {}).get("size"), "image": (a.data or {}).get("image"), "timeline": (a.data or {}).get("timeline"), "details": (a.data or {}).get("details") or []}


@router.get("")
def overview(db: Session = Depends(get_db)):
    rows = enabled_rows(db)
    apps = {r.id: app_ref(r) for r in rows}
    sug = db.query(BrainAction).filter(BrainAction.status == "suggested").order_by(BrainAction.rule, BrainAction.created.desc(), BrainAction.id.desc()).limit(300).all()
    return {**brain.overview(rows), "suggestions": [_action(a, apps) for a in sug]}


@router.get("/brief")
def brief(db: Session = Depends(get_db)):
    return brain.brief(enabled_rows(db))


@router.get("/log")
def log(rule: str | None = Query(None, max_length=32), status: Literal["done", "failed", "dismissed"] | None = None, before: int | None = Query(None, ge=1),
        limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    q = db.query(BrainAction).filter(BrainAction.status == status) if status else db.query(BrainAction).filter(BrainAction.status.in_(("done", "failed")))
    if rule:
        q = q.filter(BrainAction.rule == rule)
    if before:
        q = q.filter(BrainAction.id < before)
    rows = q.order_by(BrainAction.id.desc()).limit(limit + 1).all()
    apps = {r.id: app_ref(r) for r in enabled_rows(db)}
    return {"items": [_action(a, apps) for a in rows[:limit]], "next": rows[limit - 1].id if len(rows) > limit else None}


@router.get("/seeding")
def seeding(db: Session = Depends(get_db)):
    """Every finished torrent and why it's still there, as of the last run, minus the ones removed since."""
    st = brain.state()
    at, items = ((st.get("rules") or {}).get("cleanup") or {}).get("at"), st.get("seeding") or []
    gone = set()
    if at and items:
        gone = {f for (f,) in db.query(BrainAction.fingerprint).filter(BrainAction.rule == "cleanup", BrainAction.status == "done", BrainAction.created >= datetime.fromisoformat(at))}
    return {"at": at, "items": [t for t in items if f"cleanup:{t['client_id']}:{t['id']}" not in gone]}


class SettingsIn(BaseModel):
    enabled: bool | None = None
    tags: list[str] | None = Field(None, max_length=50)
    categories: list[str] | None = Field(None, max_length=50)
    trackers: list[str] | None = Field(None, max_length=100)
    mode_all: Literal["off", "ask", "auto"] | None = None


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cur = brain.settings()
    if body.enabled is not None:
        cur["enabled"] = body.enabled
    for k in ("tags", "categories", "trackers"):
        v = getattr(body, k)
        if v is not None:
            cur["protect"][k] = list(dict.fromkeys(x.strip()[:100] for x in v if x.strip()))
    if body.mode_all:
        rows = enabled_rows(db)
        for rid, rule in RULES.items():
            if not brain.missing_apps(rule, rows):
                cur["rules"][rid]["mode"] = body.mode_all
    brain.save(cur)
    audit(db, request, user, "brain.settings", "Brain", body.model_dump(exclude_none=True))
    if not cur["enabled"] or body.mode_all == "off":
        brain.clear_suggestions()
    return {"ok": True}


class RuleIn(BaseModel):
    mode: Literal["off", "ask", "auto"] | None = None
    params: dict[str, Any] | None = None


@router.put("/rules/{rid}")
def put_rule(rid: str, body: RuleIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        out = brain.update_rule(rid, body.mode, body.params)
    except brain.BrainError as e:
        raise HTTPException(400, str(e)) from e
    audit(db, request, user, "brain.rule", RULES[rid].label, body.model_dump(exclude_none=True))
    return out


@router.post("/run")
async def run(rule: str | None = Query(None, max_length=32)):
    """Look around now instead of waiting for the next round."""
    if rule and rule not in RULES:
        raise HTTPException(404, "Unknown rule")
    return await brain.engine.run(rule)


class IdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=300)


@router.post("/approve")
async def approve(body: IdsIn, request: Request, user: User = Depends(get_current_user)):
    try:
        return await brain.engine.approve(body.ids, user, request)
    except brain.BrainError as e:
        raise HTTPException(502, str(e)) from e


@router.post("/dismiss")
def dismiss(body: IdsIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Never suggest or do this again."""
    rows = db.query(BrainAction).filter(BrainAction.id.in_(body.ids), BrainAction.status.in_(("suggested", "failed"))).all()
    for r in rows:
        r.status, r.updated = "dismissed", utcnow()
    db.commit()
    for r in rows:
        audit(db, request, user, "brain.dismiss", r.title, {"rule": r.rule})
    return {"dismissed": len(rows)}


@router.post("/restore")
def restore(body: IdsIn, db: Session = Depends(get_db)):
    """Undo a dismissal: the next round may suggest it again."""
    rows = db.query(BrainAction).filter(BrainAction.id.in_(body.ids), BrainAction.status == "dismissed").all()
    for r in rows:
        r.status, r.updated = "suggested", utcnow()
    db.commit()
    return {"restored": len(rows)}
