"""Alert rules and notification targets (Stage 12, D37): /api/notifications/*."""
from __future__ import annotations

from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..crypto import decrypt_json, encrypt_json
from ..db import KeyValue, NotificationTarget, User, get_db
from ..security import get_current_user
from ..services.alerts import RULE_DEFS, RULES_KEY, load_rules
from ..services.notify import LOG_KEY, SETTINGS_KEY, NotifyError, scheme_of, send, validate_urls

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(get_current_user)])

Severity = Literal["info", "warning", "error"]
CATEGORIES = sorted({d["category"] for d in RULE_DEFS.values()})


def _kv_set(db: Session, key: str, value: dict) -> None:
    row = db.get(KeyValue, key)
    if row:
        row.value = value
    else:
        db.add(KeyValue(key=key, value=value))
    db.commit()


# ---- rules -------------------------------------------------------------------------------------
@router.get("/rules")
def get_rules(db: Session = Depends(get_db)):
    rules = load_rules(db)
    return {"rules": [{"id": k, "label": d["label"], "category": d["category"], "unit": d.get("unit"),
                       "default_threshold": d.get("threshold"), **rules[k]} for k, d in RULE_DEFS.items()],
            "categories": CATEGORIES}


class RuleIn(BaseModel):
    enabled: bool | None = None
    duration: int | None = Field(None, ge=0, le=1440)
    threshold: float | None = Field(None, ge=50, le=99)


class RulesIn(BaseModel):
    rules: dict[str, RuleIn] = Field(min_length=1, max_length=50)


@router.put("/rules")
def put_rules(body: RulesIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cur = load_rules(db)
    changes = []
    for rid, r in body.rules.items():
        if rid not in cur:
            raise HTTPException(422, f"Unknown rule '{rid}'")
        for k, v in r.model_dump(exclude_none=True).items():
            if k == "threshold" and "threshold" not in cur[rid]:
                raise HTTPException(422, f"{RULE_DEFS[rid]['label']} has no threshold")
            if cur[rid].get(k) != v:
                changes.append({"rule": RULE_DEFS[rid]["label"], "field": k, "from": cur[rid].get(k), "to": v})
                cur[rid][k] = v
    if changes:
        _kv_set(db, RULES_KEY, cur)
        audit(db, request, user, "alerts.rules", "alert rules", {"changes": changes})
    return {"changed": changes}


# ---- targets -----------------------------------------------------------------------------------
def _out(t: NotificationTarget) -> dict:
    return {"id": t.id, "name": t.name, "kind": t.kind, "summary": t.summary or [], "enabled": t.enabled,
            "min_severity": t.min_severity, "categories": t.categories or [], "on_resolved": t.on_resolved}


class TargetIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    kind: Literal["apprise", "apprise_api"] = "apprise"
    urls: list[str] | None = Field(None, max_length=20)  # None on edit = keep
    api_url: str | None = Field(None, max_length=500)
    key: str | None = Field(None, max_length=128)
    tag: str | None = Field(None, max_length=128)
    enabled: bool = True
    min_severity: Severity = "warning"
    categories: list[str] = Field(default_factory=list, max_length=20)
    on_resolved: bool = False


def _secret(body: TargetIn, old: dict) -> dict:
    s = dict(old)
    if body.urls is not None:
        s["urls"] = [u.strip() for u in body.urls if u.strip()]
        for u in s["urls"]:
            if len(u) > 2000:
                raise HTTPException(422, "Apprise URL too long")
    for k in ("api_url", "key", "tag"):
        v = getattr(body, k)
        if v is not None:
            s[k] = v.strip()
    if body.kind == "apprise":
        if not s.get("urls"):
            raise HTTPException(422, "Add at least one Apprise URL")
        bad = validate_urls(s["urls"])
        if bad:
            raise HTTPException(422, f"Apprise doesn't recognise {', '.join(bad)} URL(s). See the Apprise wiki for the format.")
    else:
        u = urlparse(s.get("api_url") or "")
        if u.scheme not in ("http", "https") or not u.hostname:
            raise HTTPException(422, "Apprise API address must look like http://192.168.1.30:8000")
        if not s.get("key") and not s.get("urls"):
            raise HTTPException(422, "Set the Apprise API config key, or add Apprise URLs")
    return s


def _summary(kind: str, s: dict) -> list[str]:
    schemes = sorted({scheme_of(u) for u in s.get("urls") or []})
    if kind == "apprise":
        return schemes
    host = urlparse(s.get("api_url") or "").netloc
    return [f"Apprise API at {host}", *(["config key"] if s.get("key") else schemes)]


def _check(body: TargetIn) -> None:
    unknown = [c for c in body.categories if c not in CATEGORIES]
    if unknown:
        raise HTTPException(422, f"Unknown categories: {', '.join(unknown)}")


@router.get("/targets")
def list_targets(db: Session = Depends(get_db)):
    return [_out(t) for t in db.query(NotificationTarget).order_by(NotificationTarget.id).all()]


@router.post("/targets")
def create_target(body: TargetIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check(body)
    s = _secret(body, {})
    t = NotificationTarget(name=body.name.strip(), kind=body.kind, secret=encrypt_json(s), summary=_summary(body.kind, s),
                           enabled=body.enabled, min_severity=body.min_severity, categories=body.categories, on_resolved=body.on_resolved)
    db.add(t)
    db.commit()
    audit(db, request, user, "notify.target_add", t.name, {"kind": t.kind, "summary": t.summary})
    return _out(t)


def _get(db: Session, tid: int) -> NotificationTarget:
    t = db.get(NotificationTarget, tid)
    if not t:
        raise HTTPException(404, "Notification target not found")
    return t


@router.put("/targets/{tid}")
def update_target(tid: int, body: TargetIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _check(body)
    t = _get(db, tid)
    old = decrypt_json(t.secret) if body.kind == t.kind else {}
    s = _secret(body, old)
    before = _out(t)
    t.name, t.kind, t.secret, t.summary = body.name.strip(), body.kind, encrypt_json(s), _summary(body.kind, s)
    t.enabled, t.min_severity, t.categories, t.on_resolved = body.enabled, body.min_severity, body.categories, body.on_resolved
    db.commit()
    after = _out(t)
    changed = {k: {"from": before[k], "to": after[k]} for k in after if before[k] != after[k]}
    if body.urls is not None or body.api_url is not None or body.key is not None:
        changed["address"] = "updated"
    audit(db, request, user, "notify.target_edit", t.name, changed)
    return after


@router.delete("/targets/{tid}")
def delete_target(tid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _get(db, tid)
    db.delete(t)
    db.commit()
    audit(db, request, user, "notify.target_delete", t.name)
    return {"ok": True}


TEST_TITLE = "ArrHub · Test notification"
TEST_BODY = "If you can read this, ArrHub alerts will reach you here."


async def _test(kind: str, secret: dict) -> dict:
    try:
        await send(kind, secret, TEST_TITLE, TEST_BODY, "info")
    except NotifyError as e:
        return {"ok": False, "message": str(e)}
    return {"ok": True, "message": "Test notification sent"}


@router.post("/targets/{tid}/test")
async def test_target(tid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = _get(db, tid)
    r = await _test(t.kind, decrypt_json(t.secret))
    audit(db, request, user, "notify.test", t.name, {"ok": r["ok"]})
    return r


@router.post("/test")
async def test_unsaved(body: TargetIn, tid: int | None = None, db: Session = Depends(get_db)):
    """Test the form before saving (on edit, blank secret fields fall back to the stored ones)."""
    old = {}
    if tid is not None:
        t = _get(db, tid)
        old = decrypt_json(t.secret) if t.kind == body.kind else {}
    return await _test(body.kind, _secret(body, old))


# ---- log + settings --------------------------------------------------------------------------------
@router.get("/log")
def delivery_log(db: Session = Depends(get_db)):
    row = db.get(KeyValue, LOG_KEY)
    return (row.value or {}).get("items", []) if row else []


class NotifySettings(BaseModel):
    base_url: str = Field("", max_length=300)


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db)):
    row = db.get(KeyValue, SETTINGS_KEY)
    return {"base_url": "", **((row.value if row else {}) or {})}


@router.put("/settings")
def put_settings(body: NotifySettings, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = body.base_url.strip().rstrip("/")
    if v:
        u = urlparse(v)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise HTTPException(422, "ArrHub address must look like http://192.168.1.10:8765")
    _kv_set(db, SETTINGS_KEY, {"base_url": v})
    audit(db, request, user, "notify.settings", "notifications", {"base_url": v})
    return {"base_url": v}
