"""Connections: discover apps, add them with keys other apps already know, and wire everything together (D44)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors import REGISTRY, get_connector_class
from ..crypto import encrypt_json
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services import wiring
from ..services.poller import poller
from .integrations import serialize

router = APIRouter(prefix="/api/connect", tags=["connect"], dependencies=[Depends(get_current_user)])


def _rows(db: Session) -> list[Integration]:
    return db.query(Integration).order_by(Integration.sort_order, Integration.id).all()


@router.get("")
async def state(request: Request, db: Session = Depends(get_db)):
    """How the apps are connected to each other, and apps they mention that aren't in ArrHub yet."""
    rows = _rows(db)
    checked, learned = await asyncio.gather(wiring.check(rows), wiring.learn(rows))
    have = {r.type for r in rows}
    return {**checked, "learned": [wiring.public(f) for f in wiring.unknown_only(learned, rows)], "targets": wiring.suggest_targets(rows, request.url.hostname), "apps": len(rows),
            "missing": [{"type": t, "name": get_connector_class(t).meta.name, "description": get_connector_class(t).meta.description} for t in REGISTRY if t not in have]}


class ScanIn(BaseModel):
    targets: list[str] = Field(default=[], max_length=8)


@router.post("/scan")
async def scan(body: ScanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Look for known apps on the given addresses. Only opens public pages; no credentials are sent."""
    rows = _rows(db)
    try:
        found = await wiring.scan(body.targets)
    except wiring.WiringError as e:
        raise HTTPException(400, str(e)) from e
    audit(db, request, user, "connect.scan", ", ".join(body.targets), {"found": len(found)})
    learned = await wiring.learn(rows)
    for f in found:  # a key another app already holds for this one?
        same = [x for x in learned if x["type"] == f["type"] and x["port"] == f["port"] and x["key"]]
        exact = next((x for x in same if x["host"] == f["host"]), None) or (same[0] if len({x["key"] for x in same}) == 1 else None)
        if exact:
            f |= {"key": exact["key"], "source": exact["source"], "path": exact["path"], "https": exact["https"]}
    fresh = wiring.unknown_only(found, rows)
    return {"found": [wiring.public(f) for f in fresh], "known": len(found) - len(fresh)}


class AdoptIn(BaseModel):
    type: str
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    source_id: int


@router.post("/adopt")
async def adopt(body: AdoptIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Add an app with the key another app already holds for it. The key never passes through the browser."""
    if body.type not in REGISTRY:
        raise HTTPException(422, "Unknown app")
    src = db.get(Integration, body.source_id)
    if not src:
        raise HTTPException(404, "That app is no longer in ArrHub")
    hits = [f for f in await wiring.learn([src]) if f["type"] == body.type and f["port"] == body.port and f["key"]]
    hit = next((f for f in hits if f["host"] == body.host.lower()), None) or (hits[0] if len(hits) == 1 else None)
    if not hit:
        raise HTTPException(400, f"{src.name} doesn't share a key for this app. Add it by hand.")
    f = {**hit, "host": body.host.lower()}
    cls = get_connector_class(body.type)
    conn = cls(wiring.config_for(f))
    try:
        res = await conn.test_connection()
    finally:
        await conn.aclose()
    if not res.ok:
        raise HTTPException(400, f"Couldn't connect to {f['host']}:{f['port']}. {res.message}".strip())
    names = {r.name for r in _rows(db)}
    name = next(n for n in (cls.meta.name, *(f"{cls.meta.name} {i}" for i in range(2, 100))) if n not in names)
    row = Integration(type=body.type, name=name, host=f["host"], port=f["port"], url_base=f"/{f['path']}" if f["path"] else "", use_https=f["https"],
                      credentials=encrypt_json({"api_key": f["key"]}), enabled=True, sort_order=max([r.sort_order for r in _rows(db)] or [-1]) + 1, options={})
    db.add(row)
    db.commit()
    audit(db, request, user, "integration.create", f"{row.type}:{row.name}", {"host": row.host, "port": row.port, "key_from": src.name})
    await poller.check(row)
    return serialize(row)


class FixIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=60)


@router.post("/fix")
async def fix(body: FixIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    results = await wiring.fix(_rows(db), body.ids)
    for r in results:
        if r["ok"] and r["message"] != "Already connected":
            audit(db, request, user, "connect.fix", r["title"], {"did": r["message"]})
    return {"results": results}
