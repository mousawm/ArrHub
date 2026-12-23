"""Lists: Trakt and TMDB lists whose titles are requested automatically, or picked by hand (D43)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors.base import ConnectorError
from ..db import ListItem, User, get_db
from ..security import get_current_user
from ..services import catalog, lists, sources
from .discover import READ_ERRORS, enabled_rows, fail

router = APIRouter(prefix="/api/lists", tags=["lists"], dependencies=[Depends(get_current_user)])
_tasks: set[asyncio.Task] = set()
Mode = Literal["auto", "manual"]  # request new titles by itself, or only show them


class Options(BaseModel):
    media: Literal["both", "movie", "series"] = "both"
    limit: int = Field(10, ge=1, le=100)          # new titles per sync
    every_hours: int = Field(12, ge=1, le=168)
    min_rating: float = Field(0, ge=0, le=10)
    min_year: int | None = Field(None, ge=1870, le=2200)


class PreviewIn(Options):
    source: str = Field(min_length=3, max_length=300)


class CreateIn(PreviewIn):
    name: str | None = Field(None, max_length=100)
    mode: Mode = "auto"
    enabled: bool = True


class UpdateIn(Options):
    name: str = Field(min_length=1, max_length=100)
    mode: Mode | None = None  # left out: stays as it is
    enabled: bool = True


def _out(x: dict, st: dict, counts: dict) -> dict:
    s = st.get(x["id"])
    nxt = None
    if lists.is_auto(x) and x.get("enabled") and s:
        nxt = (datetime.fromisoformat(s["at"]) + timedelta(hours=x.get("every_hours") or 12 if s.get("ok") else 1)).isoformat()
    return {**x, "mode": "auto" if lists.is_auto(x) else "manual", "needs": lists.needs(x["kind"]), "last": s, "next": nxt, "syncing": x["id"] in lists.syncing, "handled": counts.get(x["id"], {})}


@router.get("")
def index(db: Session = Depends(get_db)):
    counts: dict[str, dict[str, int]] = {}
    for lid, st, n in db.query(ListItem.list_id, ListItem.state, func.count()).group_by(ListItem.list_id, ListItem.state).all():
        counts.setdefault(lid, {})[st] = n
    st = lists.state()
    keys = sources.keys()
    rows = enabled_rows(db)
    return {"lists": [_out(x, st, counts) for x in lists.load()], "keys": {k: bool(keys.get(k)) for k in sources.KEY_NAMES}, "provider": catalog.provider(rows),
            "targets": catalog.targets(rows),
            "suggestions": [*({"source": f"tmdb-chart:{c['id']}", "label": c["label"], "from": "TMDB"} for c in catalog.charts(rows)),
                            *({"source": f"trakt-chart:{g}_{w}", "label": f"{lists.TRAKT_LABELS[w]} ({g})", "from": "Trakt"} for g in ("movies", "shows") for w in lists.TRAKT_LABELS)]}


@router.post("/preview")
async def preview(body: PreviewIn, db: Session = Depends(get_db)):
    rows = enabled_rows(db)
    try:
        src = lists.parse(body.source)
        out = await lists.plan(rows, src, body.model_dump())
    except sources.SourceError as e:
        raise HTTPException(400, str(e)) from e
    except (ConnectorError, TimeoutError) as e:
        raise HTTPException(502, getattr(e, "message", "Timed out")) from e
    out["items"] = await catalog.fill_posters(rows, out["items"], 40)
    return {**out, "kind": src["kind"], "value": src["value"]}


def _sync_soon(lid: str) -> None:
    async def run() -> None:
        try:
            await lists.sync(lid)
        except sources.SourceError:
            pass
    t = asyncio.create_task(run())
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


@router.post("")
async def create(body: CreateIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        src = lists.parse(body.source)
        name = (body.name or "").strip() or (await lists.fetch(enabled_rows(db), src, 20))["name"]
        row = lists.create({**src, "name": name[:100], "mode": body.mode, "enabled": body.enabled, **Options(**body.model_dump()).model_dump()})
    except sources.SourceError as e:
        raise HTTPException(400, str(e)) from e
    except (ConnectorError, TimeoutError) as e:
        raise HTTPException(502, getattr(e, "message", "Timed out")) from e
    audit(db, request, user, "list.create", row["name"], {k: row[k] for k in ("kind", "value", "mode", "limit", "every_hours")})
    if body.enabled and body.mode == "auto":
        _sync_soon(row["id"])
    return row


@router.put("/{lid}")
def update(lid: str, body: UpdateIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    value = body.model_dump()
    if body.mode is None:
        del value["mode"]
    row = lists.update(lid, value)
    if not row:
        raise HTTPException(404, "List not found")
    audit(db, request, user, "list.update", row["name"], value)
    return row


@router.delete("/{lid}")
def delete(lid: str, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = lists.delete(lid)
    if not row:
        raise HTTPException(404, "List not found")
    audit(db, request, user, "list.delete", row["name"])
    return {"ok": True}


@router.post("/{lid}/sync")
async def sync(lid: str, db: Session = Depends(get_db)):
    if not any(x["id"] == lid for x in lists.load()):
        raise HTTPException(404, "List not found")
    try:
        return await lists.sync(lid)
    except sources.SourceError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/{lid}/titles")
async def titles(lid: str, page: int = Query(1, ge=1, le=100), db: Session = Depends(get_db)):
    """What's on the list right now, to pick from."""
    cfg = next((x for x in lists.load() if x["id"] == lid), None)
    if not cfg:
        raise HTTPException(404, "List not found")
    try:
        return await lists.titles(enabled_rows(db), cfg, page)
    except READ_ERRORS as e:
        raise fail(e) from e


@router.get("/{lid}/items")
def items(lid: str, db: Session = Depends(get_db)):
    rows = db.query(ListItem).filter(ListItem.list_id == lid).order_by(ListItem.ts.desc(), ListItem.id.desc()).limit(500).all()
    return [{"key": r.key, "title": r.title, "year": r.year, "state": r.state, "detail": r.detail, "ts": r.ts} for r in rows]
