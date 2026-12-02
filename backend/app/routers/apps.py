"""Generic, capability-driven app API: /api/apps/{id}/<operation>.

A route works for any integration whose connector implements the operation; otherwise
404 "not supported". Writes require the integration not to be in read-only mode, accept
only allow-listed operations, and are recorded in the audit log.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors import BaseConnector, get_connector_class
from ..connectors.base import ConnectorError
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services.integrations import connection_config
from ..services.poller import poller

router = APIRouter(prefix="/api/apps", tags=["apps"], dependencies=[Depends(get_current_user)])


def _row(db: Session, iid: int) -> Integration:
    row = db.get(Integration, iid)
    if not row:
        raise HTTPException(404, "Integration not found")
    if not row.enabled:
        raise HTTPException(409, f"{row.name} is disabled")
    return row


def _connector(row: Integration, op: str) -> BaseConnector:
    cls = get_connector_class(row.type)
    if not callable(getattr(cls, op, None)):
        raise HTTPException(404, f"{cls.meta.name} does not support '{op}'")
    return cls(connection_config(row), memo=poller.memo.setdefault(row.id, {}))


def _writable(row: Integration) -> None:
    if (row.options or {}).get("read_only"):
        raise HTTPException(403, f"{row.name} is in read-only mode (Settings → Integrations)")


async def _call(row: Integration, op: str, *args: Any, **kw: Any) -> Any:
    c = _connector(row, op)
    try:
        return await getattr(c, op)(*args, **kw)
    except ConnectorError as e:
        code = 400 if e.kind == "config" else 502
        raise HTTPException(code, {"message": e.message, "kind": e.kind}) from e
    finally:
        await c.aclose()


def _after_write(row: Integration) -> None:
    poller.poke(row.id)


# ---- read ------------------------------------------------------------------
@router.get("/{iid}/status")
async def app_status(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "app_status")


@router.get("/{iid}/queue")
async def queue(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "queue")


@router.get("/{iid}/library")
async def library(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "library")


@router.get("/{iid}/library/{item_id}")
async def library_item(iid: int, item_id: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "item", item_id)


@router.get("/{iid}/logs")
async def logs(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "logs")


@router.get("/{iid}/commands/{cid}")
async def command_status(iid: int, cid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "command_status", cid)


# ---- write -----------------------------------------------------------------
class QueueRemove(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    remove_from_client: bool = True
    blocklist: bool = False
    skip_redownload: bool = False
    labels: list[str] = []  # for the audit log only


class Ids(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)
    labels: list[str] = []


class ActionIn(BaseModel):
    action: str = Field(pattern=r"^[a-z_]{2,40}$")
    ids: list[int] | None = None
    labels: list[str] = []


class MonitorIn(Ids):
    monitored: bool


@router.post("/{iid}/queue/remove")
async def queue_remove(iid: int, body: QueueRemove, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "queue_remove", body.ids, body.remove_from_client, body.blocklist, body.skip_redownload)
    audit(db, request, user, "queue.remove", f"{row.name}", body.model_dump())
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/queue/grab")
async def queue_grab(iid: int, body: Ids, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "queue_grab", body.ids)
    audit(db, request, user, "queue.grab", row.name, body.model_dump())
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/actions")
async def run_action(iid: int, body: ActionIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "run_action", body.action, body.ids)
    audit(db, request, user, f"action.{body.action}", row.name, body.model_dump())
    _after_write(row)
    return result


@router.post("/{iid}/library/monitor")
async def set_monitored(iid: int, body: MonitorIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "set_monitored", body.ids, body.monitored)
    audit(db, request, user, "library.monitor", row.name, body.model_dump())
    _after_write(row)
    return {"ok": True}
