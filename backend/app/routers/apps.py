"""Generic, capability-driven app API: /api/apps/{id}/<operation>.

A route works for any integration whose connector implements the operation; otherwise
404 "not supported". Writes require the integration not to be in read-only mode, accept
only allow-listed operations, and are recorded in the audit log.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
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


@router.get("/{iid}/filesystem")
async def filesystem(iid: int, path: str = Query("", max_length=1024), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "filesystem", path)


@router.get("/{iid}/manual-import")
async def manual_import_scan(iid: int, folder: str | None = Query(None, max_length=1024),
                             download_id: str | None = Query(None, max_length=256), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "manual_import_scan", folder, download_id)


@router.get("/{iid}/manual-import/options")
async def manual_import_options(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "manual_import_options")


@router.get("/{iid}/library/{item_id}/episodes")
async def episodes(iid: int, item_id: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "episodes", item_id)


@router.get("/{iid}/downloads")
async def downloads(iid: int, db: Session = Depends(get_db)):
    row = _row(db, iid)
    data = await _call(row, "downloads")
    from ..services.owners import attach_owners
    return await attach_owners(row, data)


@router.get("/{iid}/history")
async def history(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "history")


@router.get("/{iid}/indexers")
async def indexers(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "indexers")


@router.get("/{iid}/indexer-stats")
async def indexer_stats(iid: int, days: int = Query(7, ge=1, le=30), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "indexer_stats", days)


@router.get("/{iid}/applications")
async def applications(iid: int, db: Session = Depends(get_db)):
    data = await _call(_row(db, iid), "applications")
    # Link each Prowlarr application to the ArrHub integration at the same host:port.
    from urllib.parse import urlparse
    rows = db.query(Integration).filter(Integration.enabled.is_(True)).all()
    for a in data.get("items", []):
        u = urlparse(a.get("base_url") or "")
        port = u.port or (443 if u.scheme == "https" else 80) if u.hostname else None
        match = next((r for r in rows if u.hostname and r.host.lower() == u.hostname.lower() and r.port == port), None)
        a["integration"] = {"id": match.id, "name": match.name, "type": match.type} if match else None
    return data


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


class ImportFile(BaseModel):
    path: str = Field(min_length=1, max_length=2048)
    folder_name: str | None = None
    media_id: int | None = None
    episode_ids: list[int] = []
    quality: dict
    languages: list[dict] = []
    release_group: str | None = None
    download_id: str | None = None
    indexer_flags: int = 0
    release_type: str | None = None
    label: str = ""  # human-readable target, audit only


class ManualImportIn(BaseModel):
    files: list[ImportFile] = Field(min_length=1, max_length=500)
    import_mode: str = Field(default="auto", pattern="^(auto|move|copy)$")


@router.post("/{iid}/manual-import")
async def manual_import(iid: int, body: ManualImportIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "manual_import", [f.model_dump() for f in body.files], body.import_mode)
    audit(db, request, user, "manual_import", row.name, {
        "mode": body.import_mode, "count": len(body.files),
        "files": [{"path": f.path, "target": f.label} for f in body.files[:50]]})
    _after_write(row)
    return result


class DownloadActionIn(BaseModel):
    action: str = Field(pattern=r"^[a-z_]{2,30}$")
    ids: list[str] = Field(min_length=1, max_length=2000)
    delete_files: bool = False
    labels: list[str] = []


class ClientActionIn(BaseModel):
    action: str = Field(pattern=r"^[a-z_]{2,30}$")
    value: int | str | None = None


@router.post("/{iid}/downloads/action")
async def download_action(iid: int, body: DownloadActionIn, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "download_action", body.action, body.ids, body.delete_files)
    audit(db, request, user, f"download.{body.action}", row.name,
          {"count": len(body.ids), "delete_files": body.delete_files, "items": body.labels[:50] or body.ids[:50]})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/client")
async def client_action(iid: int, body: ClientActionIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "client_action", body.action, body.value)
    audit(db, request, user, f"client.{body.action}", row.name, {"value": body.value})
    _after_write(row)
    return result


class TestIn(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=500)  # None/empty = test all


class EnableIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    enabled: bool
    labels: list[str] = []


@router.post("/{iid}/indexers/test")
async def indexer_test(iid: int, body: TestIn, db: Session = Depends(get_db)):
    """Diagnostic only (changes nothing), so it is allowed in read-only mode and not audited."""
    return await _call(_row(db, iid), "indexer_test", body.ids or None)


@router.post("/{iid}/indexers/enable")
async def indexer_enable(iid: int, body: EnableIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "set_indexer_enabled", body.ids, body.enabled)
    audit(db, request, user, "indexer.enable" if body.enabled else "indexer.disable", row.name, {"ids": body.ids, "names": body.labels[:50]})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/applications/{app_id}/test")
async def application_test(iid: int, app_id: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "application_test", app_id)


@router.post("/{iid}/library/monitor")
async def set_monitored(iid: int, body: MonitorIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "set_monitored", body.ids, body.monitored)
    audit(db, request, user, "library.monitor", row.name, body.model_dump())
    _after_write(row)
    return {"ok": True}
