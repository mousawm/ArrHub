from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors import REGISTRY, SECTIONS, catalog, get_connector_class
from ..connectors.base import ConnectionConfig
from ..crypto import decrypt_json, encrypt_json
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services.poller import poller

router = APIRouter(prefix="/api/integrations", tags=["integrations"], dependencies=[Depends(get_current_user)])

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
HOST = re.compile(r"^(https?://)?[A-Za-z0-9.\-\[\]:]+$")


class IntegrationIn(BaseModel):
    type: str
    name: str = Field(min_length=1, max_length=64)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    url_base: str = Field(default="", max_length=255)
    use_https: bool = False
    verify_tls: bool = True
    credentials: dict[str, str | None] = {}
    accent_color: str | None = None
    enabled: bool = True
    poll_interval: int = Field(default=30, ge=10, le=3600)
    options: dict[str, bool] = {}
    proxmox_vmid: str | None = None

    @field_validator("type")
    @classmethod
    def _type(cls, v: str) -> str:
        if v not in REGISTRY:
            raise ValueError(f"Unknown integration type '{v}'")
        return v

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        v = v.strip()
        if not HOST.match(v):
            raise ValueError("Enter an IP address or hostname, e.g. 192.168.1.20")
        return v

    @field_validator("url_base")
    @classmethod
    def _url_base(cls, v: str) -> str:
        v = v.strip().strip("/")
        return f"/{v}" if v else ""

    @field_validator("accent_color")
    @classmethod
    def _accent(cls, v: str | None) -> str | None:
        if v and not HEX.match(v):
            raise ValueError("Accent color must be a hex value like #0ea5e9")
        return v or None


class TestIn(IntegrationIn):
    id: int | None = None  # when editing: blank secret fields reuse stored values
    name: str = "test"


class ReorderIn(BaseModel):
    ids: list[int]


class PatchIn(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=64)
    accent_color: str | None = None


def _secret_keys(type_: str) -> set[str]:
    return {f.key for f in get_connector_class(type_).meta.fields if f.secret}


def _merge_credentials(type_: str, incoming: dict[str, str | None], stored: dict) -> dict:
    """Secret fields left blank/None keep their stored value (the UI never receives secrets)."""
    secrets = _secret_keys(type_)
    allowed = {f.key for f in get_connector_class(type_).meta.fields}
    out = {k: v for k, v in stored.items() if k in allowed}
    for k, v in incoming.items():
        if k not in allowed:
            continue
        if k in secrets and (v is None or v == ""):
            continue
        out[k] = (v or "").strip()
    return out


def serialize(row: Integration) -> dict:
    creds = {}
    try:
        stored = decrypt_json(row.credentials)
    except RuntimeError:
        stored = {}
    for f in get_connector_class(row.type).meta.fields:
        if f.secret:
            creds[f.key] = {"set": bool(stored.get(f.key))}
        else:
            creds[f.key] = stored.get(f.key, "")
    meta = get_connector_class(row.type).meta
    return {
        "id": row.id, "type": row.type, "name": row.name, "host": row.host, "port": row.port,
        "url_base": row.url_base, "use_https": row.use_https, "verify_tls": row.verify_tls,
        "credentials": creds, "accent_color": row.accent_color, "accent": row.accent_color or meta.accent,
        "enabled": row.enabled, "sort_order": row.sort_order, "poll_interval": row.poll_interval,
        "options": {t.key: bool((row.options or {}).get(t.key, t.default)) for t in meta.feature_toggles} | {
            "read_only": bool((row.options or {}).get("read_only", False))},
        "proxmox_vmid": row.proxmox_vmid, "section": meta.section,
        "native_url": ConnectionConfig(host=row.host, port=row.port, url_base=row.url_base, use_https=row.use_https).base_url,
        "status": poller.snapshot(row).model_dump(mode="json"),
    }


@router.get("/catalog")
def get_catalog():
    return {"sections": SECTIONS, "connectors": [m.model_dump() for m in catalog()]}


@router.get("")
def list_integrations(db: Session = Depends(get_db)):
    rows = db.query(Integration).order_by(Integration.sort_order, Integration.id).all()
    return [serialize(r) for r in rows]


@router.get("/status")
def list_status(db: Session = Depends(get_db)):
    rows = db.query(Integration).all()
    return {r.id: poller.snapshot(r).model_dump(mode="json") for r in rows}


@router.post("/test")
async def test_integration(body: TestIn, db: Session = Depends(get_db)):
    stored = {}
    if body.id:
        row = db.get(Integration, body.id)
        if row and row.type == body.type:
            stored = decrypt_json(row.credentials)
    creds = _merge_credentials(body.type, body.credentials, stored)
    cfg = ConnectionConfig(host=body.host, port=body.port, url_base=body.url_base, use_https=body.use_https,
                           verify_tls=body.verify_tls, credentials=creds)
    res = await get_connector_class(body.type)(cfg).test_connection()
    return res.model_dump()


@router.post("")
async def create_integration(body: IntegrationIn, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    if db.query(Integration).filter(Integration.name == body.name).first():
        raise HTTPException(409, f"An integration named '{body.name}' already exists")
    max_order = max([r.sort_order for r in db.query(Integration).all()] or [-1])
    row = Integration(
        type=body.type, name=body.name, host=body.host, port=body.port, url_base=body.url_base,
        use_https=body.use_https, verify_tls=body.verify_tls,
        credentials=encrypt_json(_merge_credentials(body.type, body.credentials, {})),
        accent_color=body.accent_color, enabled=body.enabled, sort_order=max_order + 1,
        poll_interval=body.poll_interval, options=body.options, proxmox_vmid=body.proxmox_vmid,
    )
    db.add(row)
    db.commit()
    audit(db, request, user, "integration.create", f"{row.type}:{row.name}",
          {"host": row.host, "port": row.port, "url_base": row.url_base})
    if row.enabled:
        asyncio.create_task(poller.check(row))
    return serialize(row)


@router.put("/{iid}")
async def update_integration(iid: int, body: IntegrationIn, request: Request, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    row = db.get(Integration, iid)
    if not row:
        raise HTTPException(404, "Integration not found")
    if body.type != row.type:
        raise HTTPException(400, "Integration type cannot be changed")
    clash = db.query(Integration).filter(Integration.name == body.name, Integration.id != iid).first()
    if clash:
        raise HTTPException(409, f"An integration named '{body.name}' already exists")
    before = serialize(row)
    stored = decrypt_json(row.credentials)
    new_creds = _merge_credentials(row.type, body.credentials, stored)
    changed_secrets = sorted(k for k in _secret_keys(row.type) if new_creds.get(k) != stored.get(k))
    for f in ("name", "host", "port", "url_base", "use_https", "verify_tls", "accent_color", "enabled",
              "poll_interval", "options", "proxmox_vmid"):
        setattr(row, f, getattr(body, f))
    row.credentials = encrypt_json(new_creds)
    db.commit()
    after = serialize(row)
    diff = {k: {"from": before[k], "to": after[k]} for k in
            ("name", "host", "port", "url_base", "use_https", "verify_tls", "accent_color", "enabled",
             "poll_interval", "options", "proxmox_vmid") if before[k] != after[k]}
    audit(db, request, user, "integration.update", f"{row.type}:{row.name}",
          {"changes": diff, "secrets_changed": changed_secrets})
    poller.invalidate(row.id)
    if row.enabled:
        asyncio.create_task(poller.check(row))
    return serialize(row)


@router.patch("/{iid}")
def patch_integration(iid: int, body: PatchIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    row = db.get(Integration, iid)
    if not row:
        raise HTTPException(404, "Integration not found")
    changes = body.model_dump(exclude_unset=True)
    if "accent_color" in changes and changes["accent_color"] and not HEX.match(changes["accent_color"]):
        raise HTTPException(422, "Invalid accent color")
    for k, v in changes.items():
        setattr(row, k, v)
    db.commit()
    audit(db, request, user, "integration.patch", f"{row.type}:{row.name}", changes)
    poller.invalidate(row.id)
    return serialize(row)


@router.post("/reorder")
def reorder(body: ReorderIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = {r.id: r for r in db.query(Integration).all()}
    for i, iid in enumerate(body.ids):
        if iid in rows:
            rows[iid].sort_order = i
    db.commit()
    audit(db, request, user, "integration.reorder", "", {"order": body.ids})
    return {"ok": True}


@router.post("/{iid}/check")
async def recheck(iid: int, db: Session = Depends(get_db)):
    row = db.get(Integration, iid)
    if not row:
        raise HTTPException(404, "Integration not found")
    snap = await poller.check(row)
    from ..services.alerts import run_alerts
    await run_alerts()
    return snap.model_dump(mode="json")


@router.delete("/{iid}")
def delete_integration(iid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(Integration, iid)
    if not row:
        raise HTTPException(404, "Integration not found")
    label = f"{row.type}:{row.name}"
    db.delete(row)
    db.commit()
    poller.forget(iid)
    from ..services.watching import watching
    watching.forget(iid)
    from ..services.settings import arrhub_guest, set_arrhub_guest
    if (arrhub_guest(db) or {}).get("integration_id") == iid:
        set_arrhub_guest(db, None)
    audit(db, request, user, "integration.delete", label)
    return {"ok": True}
