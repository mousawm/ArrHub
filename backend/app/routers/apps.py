"""Generic, capability-driven app API: /api/apps/{id}/<operation>.

A route works for any integration whose connector implements the operation; otherwise
404 "not supported". Writes require the integration not to be in read-only mode, accept
only allow-listed operations, and are recorded in the audit log.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors import BaseConnector, get_connector_class
from ..connectors.base import ConnectorError
from ..db import Integration, User, get_db
from ..security import get_current_user
from ..services import releases, removal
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
        code = 400 if e.kind == "config" else 422 if e.kind == "validation" else 502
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
    row = _row(db, iid)
    return await _call(row, "queue_view" if row.type in ("sonarr", "radarr") else "queue")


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


@router.get("/{iid}/requests")
async def requests_list(iid: int, filter: str = Query("all", max_length=20), page: int = Query(1, ge=1, le=1000), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "requests", filter, page)


@router.get("/{iid}/users")
async def users(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "users")


@router.get("/{iid}/recently-added")
async def recently_added(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "recently_added")


@router.get("/{iid}/sessions")
async def sessions(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "sessions")


@router.get("/{iid}/libraries")
async def libraries(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "libraries")


@router.get("/{iid}/libraries/{library_id}/recent")
async def library_recent(iid: int, library_id: str, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "library_recent", library_id)


@router.get("/{iid}/tasks")
async def tasks(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "tasks")


@router.get("/{iid}/server-logs")
async def server_logs(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "server_logs")


@router.get("/{iid}/server-logs/{name}")
async def server_log(iid: int, name: str, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "server_log", name)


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


@router.post("/{iid}/update/install")
async def install_update(iid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "install_update")
    audit(db, request, user, "app.update", row.name, {"from": result.get("from_version"), "to": result.get("to_version")})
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


class RequestActionIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=100)
    action: str = Field(pattern="^(approve|decline)$")
    labels: list[str] = []


class SessionActionIn(BaseModel):
    action: str = Field(pattern="^(stop|message|terminate)$")
    message: str | None = Field(default=None, max_length=500)
    label: str = ""


class ScanIn(BaseModel):
    library_id: str | None = Field(default=None, max_length=64)
    force: bool = False
    label: str = ""


@router.post("/{iid}/requests/action")
async def request_action(iid: int, body: RequestActionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "request_action", body.ids, body.action)
    audit(db, request, user, f"request.{body.action}", row.name, {"ids": body.ids, "titles": body.labels[:50]})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/sessions/{session_id}/action")
async def session_action(iid: int, session_id: str, body: SessionActionIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    cls = get_connector_class(row.type)
    toggle = getattr(cls, "SESSION_ACTION_TOGGLE", None)
    if not toggle or not (row.options or {}).get(toggle):
        label = next((t.label for t in cls.meta.feature_toggles if t.key == toggle), "session actions")
        raise HTTPException(403, f"'{label}' is turned off for {row.name} (Settings → Integrations)")
    await _call(row, "session_action", session_id, body.action, body.message)
    audit(db, request, user, f"session.{body.action}", row.name, {"session": session_id, "stream": body.label, "message": body.message})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/libraries/scan")
async def library_scan(iid: int, body: ScanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "library_scan", body.library_id, body.force)
    audit(db, request, user, "library.scan", row.name, {"library": body.label or body.library_id or "all", "force": body.force})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/tasks/{task_id}/run")
async def task_run(iid: int, task_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "task_run", task_id)
    audit(db, request, user, "task.run", row.name, {"task": task_id})
    _after_write(row)
    return {"ok": True}


class MissingIn(BaseModel):
    episode_ids: list[int] | None = Field(None, max_length=5000)
    season: int | None = Field(None, ge=0, le=5000)  # some shows number them by year
    label: str = Field("", max_length=300)  # human-readable target, audit only


@router.post("/{iid}/library/{item_id}/missing")
async def fetch_missing(iid: int, item_id: int, body: MissingIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """Ask Sonarr/Radarr for what a title is missing: monitor it and search now for whatever has been released."""
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "fetch_missing", item_id, body.episode_ids or None, body.season)
    audit(db, request, user, "library.get_missing", row.name, {"item": item_id, "target": body.label, "season": body.season,
                                                                 "episodes": len(body.episode_ids or []), "searching": result.get("searching"),
                                                                 "monitored": result.get("monitored")})
    _after_write(row)
    return result


@router.get("/{iid}/library/{item_id}/manage")
async def manage_view(iid: int, item_id: int, db: Session = Depends(get_db)):
    """A title's quality profile, monitoring and seasons, with the profiles to choose from."""
    return await _call(_row(db, iid), "manage_view", item_id)


class ManageIn(BaseModel):
    profile_id: int | None = None
    monitored: bool | None = None
    seasons: dict[int, bool] = Field(default_factory=dict, max_length=1000)  # season number -> monitored, every episode in it
    label: str = Field("", max_length=300)  # human-readable target, audit only


@router.post("/{iid}/library/{item_id}/manage")
async def manage_save(iid: int, item_id: int, body: ManageIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Change a title's quality profile, monitoring or seasons. Only what's given is changed."""
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "manage_save", item_id, body.profile_id, body.monitored, body.seasons)
    audit(db, request, user, "library.manage", row.name, {"item": item_id, "target": body.label, **({"profile": result["profile"]} if result["profile"] else {}),
                                                          **({} if body.monitored is None else {"monitored": body.monitored}),
                                                          **({"seasons": {str(k): v for k, v in sorted(body.seasons.items())}} if body.seasons else {}),
                                                          **({"warning": result["warning"]} if result["warning"] else {})})
    _after_write(row)
    return {"ok": True, "warning": result["warning"]}


class FilesIn(BaseModel):
    episode_ids: list[int] | None = Field(None, min_length=1, max_length=5000)  # None: every file of the title


class DeleteFilesIn(FilesIn):
    key: str = Field(pattern=r"^[0-9a-f]{16}$")  # of the plan that was agreed to
    unmonitor: bool = True
    label: str = Field("", max_length=300)  # human-readable target, audit only


async def _files(db: Session, iid: int, fn: Any) -> Any:
    row = _row(db, iid)
    if row.type not in ("sonarr", "radarr"):
        raise HTTPException(404, f"{row.name} has no library files")
    try:
        return row, await fn(db.query(Integration).filter(Integration.enabled.is_(True)).all(), row)
    except removal.Blocked as e:
        raise HTTPException(409, str(e)) from e
    except removal.Changed as e:
        raise HTTPException(409, "Something changed since you opened this, so nothing was deleted. Check the list again.") from e
    except ConnectorError as e:
        raise HTTPException(400 if e.kind == "config" else 502, {"message": e.message, "kind": e.kind}) from e
    except (asyncio.TimeoutError, TimeoutError) as e:
        raise HTTPException(502, {"message": f"{row.name} took too long to answer", "kind": "timeout"}) from e


@router.post("/{iid}/library/{item_id}/files/plan")
async def files_plan(iid: int, item_id: int, body: FilesIn, db: Session = Depends(get_db)):
    """Which files of a title would be deleted. Changes nothing."""
    return (await _files(db, iid, lambda rows, row: removal.plan_files(rows, row, item_id, body.episode_ids)))[1]


@router.post("/{iid}/library/{item_id}/files/delete")
async def files_delete(iid: int, item_id: int, body: DeleteFilesIn, request: Request, db: Session = Depends(get_db),
                       user: User = Depends(get_current_user)):
    """Delete only the files. The title stays in Sonarr/Radarr."""
    row, out = await _files(db, iid, lambda rows, row: removal.run_files(rows, row, item_id, body.episode_ids, body.key, body.unmonitor))
    if out["deleted"]:
        releases.outdate(iid, item_id)
    from ..services.crossapp import clear_activity_cache
    clear_activity_cache()
    audit(db, request, user, "library.delete_files" if out["ok"] else "library.delete_files_partly", row.name,
          {"target": body.label or out["title"], "deleted": out["deleted"][:50], "count": len(out["deleted"]), "unmonitored": out["unmonitored"],
           "failed": [f"{f['name']}: {f['error']}" for f in out["failed"][:50]]})
    return out


class ReplaceIn(FilesIn):
    key: str = Field(pattern=r"^[0-9a-f]{16}$")  # of the plan that was agreed to
    block: bool  # whether that plan knew the release to block
    label: str = Field("", max_length=300)  # human-readable target, audit only


@router.post("/{iid}/library/{item_id}/files/replace")
async def files_replace(iid: int, item_id: int, body: ReplaceIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """Delete one file, block the release it came from, and search for another."""
    _writable(_row(db, iid))
    row, out = await _files(db, iid, lambda rows, row: removal.run_replace(rows, row, item_id, body.episode_ids, body.key, body.block))
    if out["deleted"]:
        releases.outdate(iid, item_id)
    from ..services.crossapp import clear_activity_cache
    clear_activity_cache()
    audit(db, request, user, "library.replace_file" if out["ok"] else "library.replace_file_partly", row.name,
          {"target": body.label or out["title"], "file": out["file"], "deleted": out["deleted"], "release": out["release"], "blocked": out["blocked"],
           "searching": bool(out["searching"]), "failed": [f"{e['step']}: {e['error']}" for e in out["errors"]]})
    return out


class ReleasesIn(BaseModel):
    episode_id: int | None = None
    season: int | None = Field(None, ge=0, le=5000)
    again: bool = False  # search again, also when the last search can still be picked from


class GrabIn(BaseModel):
    search: str = Field(max_length=32)
    release: int = Field(ge=0)
    label: str = Field("", max_length=300)  # human-readable target, audit only


def _release_app(db: Session, iid: int) -> Integration:
    row = _row(db, iid)
    if row.type not in ("sonarr", "radarr"):
        raise HTTPException(404, f"{row.name} doesn't search for releases")
    _writable(row)
    return row


@router.post("/{iid}/library/{item_id}/releases")
async def releases_search(iid: int, item_id: int, body: ReleasesIn, db: Session = Depends(get_db)):
    """Ask every indexer what it has for a movie, a season or an episode. It goes on by itself: ask for it to see how it's going."""
    row = _release_app(db, iid)
    if row.type == "sonarr" and body.episode_id is None and body.season is None:
        raise HTTPException(400, "Choose a season or an episode to search for")
    parts = await _call(row, "one_by_one", item_id, body.season) if body.season is not None and body.episode_id is None else None
    return releases.view(releases.start(row, item_id, body.episode_id, body.season, body.again, parts), row)


@router.get("/{iid}/library/{item_id}/releases/{search_id}")
async def releases_found(iid: int, item_id: int, search_id: str, db: Session = Depends(get_db)):
    """How a search is going, or what it found."""
    row = _row(db, iid)
    s = releases.find(row, item_id, search_id)
    if not s:
        raise HTTPException(404, "This search is gone. Search again.")
    return releases.view(s, row)


@router.post("/{iid}/library/{item_id}/releases/grab")
async def releases_grab(iid: int, item_id: int, body: GrabIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    """Send a release that was found to the download client, also one the app would have passed on."""
    row = _release_app(db, iid)
    try:
        r = await releases.grab(row, item_id, body.search, body.release)
    except releases.Expired as e:
        raise HTTPException(410, f"{row.name} only remembers what it found for half an hour. Search again to pick a release.") from e
    except ConnectorError as e:
        raise HTTPException(400 if e.kind == "config" else 502, {"message": e.message, "kind": e.kind}) from e
    except (asyncio.TimeoutError, TimeoutError) as e:
        raise HTTPException(502, {"message": f"{row.name} took too long to answer", "kind": "timeout"}) from e
    from ..services.crossapp import clear_activity_cache
    clear_activity_cache()
    audit(db, request, user, "library.grab_release", row.name, {"target": body.label, "item": item_id, "release": r["title"], "indexer": r["indexer"],
                                                                 **({"rejected": r["rejections"][:10]} if r["rejected"] else {})})
    _after_write(row)
    return {"ok": True}


@router.post("/{iid}/library/monitor")
async def set_monitored(iid: int, body: MonitorIn, request: Request, db: Session = Depends(get_db),
                        user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "set_monitored", body.ids, body.monitored)
    audit(db, request, user, "library.monitor", row.name, body.model_dump())
    _after_write(row)
    return {"ok": True}


# ---- Proxmox (Stage 9) -------------------------------------------------------------
TIMEFRAME = Query("hour", pattern=r"^(hour|day|week|month|year)$")


@router.get("/{iid}/guests")
async def guests(iid: int, db: Session = Depends(get_db)):
    from ..services.settings import arrhub_guest
    row = _row(db, iid)
    items = await _call(row, "guests")
    mapped = db.query(Integration).filter(Integration.proxmox_vmid.isnot(None)).all()
    own = arrhub_guest(db)
    for g in items:
        g["apps"] = [{"id": m.id, "name": m.name, "type": m.type} for m in mapped if m.proxmox_vmid == str(g["vmid"])]
        g["is_arrhub"] = bool(own and own.get("integration_id") == iid and str(own.get("vmid")) == str(g["vmid"]))
    return {"items": items, "power_enabled": bool((row.options or {}).get("allow_power_actions")) and not (row.options or {}).get("read_only"),
            "arrhub_vmid": own.get("vmid") if own and own.get("integration_id") == iid else None}


@router.get("/{iid}/rrd")
async def node_rrd(iid: int, timeframe: str = TIMEFRAME, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "node_rrd", timeframe)


@router.get("/{iid}/guests/{vmid}/rrd")
async def guest_rrd(iid: int, vmid: int, timeframe: str = TIMEFRAME, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "guest_rrd", vmid, timeframe)


@router.get("/{iid}/power-task")
async def power_task(iid: int, upid: str = Query(max_length=200), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "task_status", upid)


class PowerIn(BaseModel):
    action: str = Field(pattern=r"^(start|shutdown|reboot)$")


@router.post("/{iid}/guests/{vmid}/power")
async def guest_power(iid: int, vmid: int, body: PowerIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """D22: start / shutdown / reboot only, off by default (per-integration toggle), audited."""
    row = _row(db, iid)
    _writable(row)
    if not (row.options or {}).get("allow_power_actions"):
        raise HTTPException(403, f"Power actions are turned off for {row.name} (Settings → Integrations → Allow LXC/VM power actions)")
    res = await _call(row, "guest_power", vmid, body.action)
    audit(db, request, user, f"power.{body.action}", row.name, {"vmid": vmid, "guest": res.get("name"), "type": res.get("type"), "task": res.get("upid")})
    _after_write(row)
    from ..services.crossapp import clear_activity_cache
    clear_activity_cache()
    return res


# ---- Stage 10: Bazarr ----------------------------------------------------------
Kind = Literal["episodes", "movies"]


@router.get("/{iid}/wanted")
async def wanted(iid: int, kind: Kind = "episodes", start: int = Query(0, ge=0, le=100000), length: int = Query(50, ge=1, le=200),
                 db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "wanted", kind, start, length)


@router.get("/{iid}/subtitle-history")
async def subtitle_history(iid: int, kind: Kind = "episodes", start: int = Query(0, ge=0, le=100000), length: int = Query(50, ge=1, le=200),
                           db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "subtitle_history", kind, start, length)


@router.get("/{iid}/subtitle-stats")
async def subtitle_stats(iid: int, timeframe: Literal["week", "month", "trimester", "year"] = "month", db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "history_stats", timeframe)


@router.get("/{iid}/providers")
async def providers(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "providers")


@router.get("/{iid}/profiles")
async def profiles(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "profiles")


@router.post("/{iid}/providers/reset")
async def providers_reset(iid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "providers_reset")
    audit(db, request, user, "subtitles.providers_reset", row.name)
    _after_write(row)
    return {"ok": True}


class SubtitleSearchIn(BaseModel):
    kind: Literal["movie", "episode"]
    id: int = Field(ge=1)
    series_id: int | None = Field(None, ge=1)
    language: str = Field(min_length=2, max_length=10)
    forced: bool = False
    hi: bool = False
    title: str = Field("", max_length=300)


@router.post("/{iid}/subtitles/search")
async def subtitle_search(iid: int, body: SubtitleSearchIn, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "search_subtitle", body.kind, body.id, body.language, body.forced, body.hi, body.series_id)
    audit(db, request, user, "subtitles.search", row.name, {"kind": body.kind, "id": body.id, "title": body.title, "language": body.language})
    _after_write(row)
    return {"ok": True}


MAX_SUBTITLE = 10 * 1024 * 1024  # a styled one with its fonts can be a few MB


@router.get("/{iid}/subtitles/languages")
async def subtitle_languages(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "upload_languages")


@router.post("/{iid}/subtitles/upload")
async def subtitle_upload(iid: int, request: Request, file: UploadFile = File(...), kind: Literal["movie", "episode"] = Form(...), id: int = Form(..., ge=1),
                          series_id: int | None = Form(None, ge=1), language: str = Form(..., min_length=2, max_length=10), forced: bool = Form(False),
                          hi: bool = Form(False), video: str | None = Form(None, max_length=1000), only_missing: bool = Form(True),
                          title: str = Form("", max_length=300), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Hand one subtitle file to Bazarr. The page sends them one by one, so each has its own answer."""
    row = _row(db, iid)
    _writable(row)
    name = "".join(c for c in re.split(r"[\\/]", file.filename or "")[-1] if c.isprintable())[-200:]
    content = await file.read(MAX_SUBTITLE + 1)
    if len(content) > MAX_SUBTITLE:
        raise HTTPException(422, {"message": "The file is too big for a subtitle (over 10 MB)", "kind": "validation"})
    sent = await _call(row, "upload_subtitle", kind, id, language, name, content, forced=forced, hi=hi, series_id=series_id, video=video, only_missing=only_missing)
    if sent:
        audit(db, request, user, "subtitles.upload", row.name, {"kind": kind, "id": id, "title": title, "language": language, "forced": forced, "hi": hi, "file": name})
        _after_write(row)
    return {"ok": True, "sent": sent}


class SearchAllIn(BaseModel):
    kind: Kind


@router.post("/{iid}/subtitles/search-all")
async def subtitle_search_all(iid: int, body: SearchAllIn, request: Request, db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "search_all", body.kind)
    audit(db, request, user, "subtitles.search_all", row.name, {"kind": body.kind})
    _after_write(row)
    return {"ok": True}


# ---- Stage 10: Lingarr ---------------------------------------------------------
@router.get("/{iid}/jobs")
async def translation_jobs(iid: int, search: str = Query("", max_length=100), page: int = Query(1, ge=1, le=10000),
                           page_size: int = Query(50, ge=1, le=100), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "jobs", search, page, page_size)


@router.get("/{iid}/jobs/{job_id}")
async def translation_job(iid: int, job_id: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "job_detail", job_id)


@router.post("/{iid}/jobs/{job_id}/{action}")
async def translation_job_action(iid: int, job_id: int, action: Literal["cancel", "remove", "retry", "resume"], request: Request,
                                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    res = await _call(row, "job_action", job_id, action)
    audit(db, request, user, f"translation.{action}", row.name, {"job": job_id, "title": (res.get("job") or {}).get("title")})
    _after_write(row)
    return res


@router.get("/{iid}/translation-stats")
async def translation_stats(iid: int, days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "stats", days)


@router.get("/{iid}/media")
async def lingarr_media(iid: int, kind: Literal["movies", "shows"] = "movies", search: str = Query("", max_length=100),
                        page: int = Query(1, ge=1, le=10000), page_size: int = Query(30, ge=1, le=100), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "media", kind, search, page, page_size)


@router.get("/{iid}/languages")
async def lingarr_languages(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "languages")


class TranslateIn(BaseModel):
    media_type: Literal["Movie", "Show", "Season", "Episode"]
    media_ids: list[int] = Field(min_length=1, max_length=200)
    target: str = Field(min_length=2, max_length=10)
    title: str = Field("", max_length=300)
    # Episodes and seasons: the Lingarr show they belong to (id and title), to find their subtitle files.
    show_id: int | None = None
    show_title: str = Field("", max_length=300)


@router.post("/{iid}/translate")
async def lingarr_translate(iid: int, body: TranslateIn, request: Request, db: Session = Depends(get_db),
                            user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    result = await _call(row, "translate", body.media_type, body.media_ids, body.target, body.show_id, body.show_title)
    audit(db, request, user, "translation.start", row.name,
          {"media_type": body.media_type, "ids": body.media_ids[:20], "count": len(body.media_ids), "target": body.target, "title": body.title,
           "queued": (result or {}).get("queued")})
    _after_write(row)
    from ..services.crossapp import clear_activity_cache
    clear_activity_cache()
    return {"ok": True, **(result or {})}


LOG_STREAM_MAX_S = 30 * 60
LOG_STREAM_PING_S = 15


@router.get("/{iid}/logs/stream")
async def logs_stream(iid: int, request: Request, db: Session = Depends(get_db)):
    """Relay an app's live log stream (Lingarr SSE) as SSE. Keys stay server-side; the browser's
    EventSource reconnects after the 30-minute cap or a dropped upstream."""
    row = _row(db, iid)
    conn = _connector(row, "log_stream")

    async def gen():
        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)

        async def pump():
            try:
                async for entry in conn.log_stream():
                    await queue.put(("log", entry))
                await queue.put(("end", {"message": "The app closed the log stream"}))
            except ConnectorError as e:
                await queue.put(("error", {"message": e.message, "kind": e.kind}))
            except Exception as e:  # noqa: BLE001 - never leak tracebacks to the stream
                await queue.put(("error", {"message": f"Log stream failed ({e.__class__.__name__})", "kind": "unknown"}))

        task = asyncio.create_task(pump())
        started = time.monotonic()
        try:
            yield "retry: 5000\n\n"
            while time.monotonic() - started < LOG_STREAM_MAX_S:
                if await request.is_disconnected():
                    break
                try:
                    kind, data = await asyncio.wait_for(queue.get(), timeout=LOG_STREAM_PING_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if kind == "log":
                    yield f"data: {json.dumps(data, default=str)}\n\n"
                else:
                    yield f"event: {'app_error' if kind == 'error' else kind}\ndata: {json.dumps(data)}\n\n"
                    break
        finally:
            task.cancel()
            await conn.aclose()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---- Recyclarr / TRaSH (Stage 11, D28–D31) ---------------------------------------------
class SyncIn(BaseModel):
    preview: bool = True
    service: Literal["sonarr", "radarr"] | None = None
    instances: list[str] | None = Field(default=None, max_length=20)
    preview_job: str | None = None  # the preview this sync was confirmed from (audit only)
    changes: int | None = None


class CustomFormatDeleteIn(BaseModel):
    instance: str = Field(min_length=1, max_length=80)
    id: int
    name: str = Field(default="", max_length=200)


@router.get("/{iid}/sync-jobs")
async def recyclarr_jobs(iid: int, limit: int = Query(50, ge=1, le=60), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "jobs", limit)


@router.get("/{iid}/sync-jobs/{job_id}")
async def recyclarr_job(iid: int, job_id: str, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "job", job_id)


@router.get("/{iid}/sync-jobs/{job_id}/results")
async def recyclarr_results(iid: int, job_id: str, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "job_results", job_id)


@router.post("/{iid}/sync")
async def recyclarr_sync(iid: int, body: SyncIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Preview (writes nothing to Sonarr/Radarr, allowed on read-only integrations) or real sync (D29)."""
    row = _row(db, iid)
    if not body.preview:
        _writable(row)
        from ..services.trash.runs import engine_choice
        if engine_choice(db) != "recyclarr":  # D33: only the selected engine syncs
            raise HTTPException(409, "The TRaSH engine is set to Built-in or Off (Tools → TRaSH Profiles). Switch it to Recyclarr to sync from here.")
    res = await _call(row, "start_sync", body.preview, body.service, body.instances)
    scope = ", ".join(body.instances or []) or body.service or "all instances"
    audit(db, request, user, "trash.preview" if body.preview else "trash.sync", row.name,
          {"scope": scope, "job": res.get("id"), "preview_job": body.preview_job, "changes": body.changes})
    if not body.preview:
        _after_write(row)
        from ..services.crossapp import clear_activity_cache
        clear_activity_cache()
    return res


@router.get("/{iid}/schedule")
async def recyclarr_schedule(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "schedule")


@router.get("/{iid}/diagnostics")
async def recyclarr_diagnostics(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "diagnostics")


@router.get("/{iid}/instances")
async def recyclarr_instances(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "instances")


@router.get("/{iid}/templates")
async def recyclarr_templates(iid: int, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "templates")


@router.get("/{iid}/templates/{template_id}")
async def recyclarr_template(iid: int, template_id: str, db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "template", template_id)


@router.get("/{iid}/custom-formats")
async def recyclarr_custom_formats(iid: int, instance: str = Query(..., max_length=80), db: Session = Depends(get_db)):
    return await _call(_row(db, iid), "custom_formats", instance)


@router.post("/{iid}/custom-formats/delete")
async def recyclarr_cf_delete(iid: int, body: CustomFormatDeleteIn, request: Request, db: Session = Depends(get_db),
                              user: User = Depends(get_current_user)):
    row = _row(db, iid)
    _writable(row)
    await _call(row, "delete_custom_format", body.instance, body.id)
    audit(db, request, user, "trash.custom_format_delete", row.name, {"instance": body.instance, "id": body.id, "name": body.name})
    return {"ok": True}
