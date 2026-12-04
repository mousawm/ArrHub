"""App settings editing (Stage 12, D39): /api/apps/{iid}/settings/*.

Sonarr, Radarr and Prowlarr have the full Servarr editor (providers, profiles, custom formats…); every other
app with settings (qBittorrent, SABnzbd, Bazarr, Jellyfin, Plex, Seerr, Lingarr) declares its own menu of
forms and lists and shares the config, list and restart endpoints.

Every write is audited with the list of changed fields (secret values never recorded) and
refused for read-only integrations. Which areas exist is declared by each connector.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..connectors import get_connector_class
from ..db import User, get_db
from ..security import get_current_user
from ..services.trash.runs import kv_get
from .apps import _after_write, _call, _row, _writable

router = APIRouter(prefix="/api/apps", tags=["app-settings"], dependencies=[Depends(get_current_user)])

ARR = {"sonarr", "radarr", "prowlarr"}
Slug = Annotated[str, Path(pattern=r"^[a-z]{2,40}$")]


def _arr(db: Session, iid: int):
    row = _row(db, iid)
    if row.type not in ARR:
        raise HTTPException(404, f"{row.name} has no editable settings in ArrHub")
    return row


def _settings_row(db: Session, iid: int):
    row = _row(db, iid)
    if not get_connector_class(row.type).meta.capabilities.has_settings:
        raise HTTPException(404, f"{row.name} has no editable settings in ArrHub")
    return row


def _rid(row, rid: str) -> int | str:
    """Servarr ids are numbers; other apps use names (categories, servers…) or their own ids."""
    if row.type in ARR:
        if not rid.isdigit():
            raise HTTPException(400, "Invalid id")
        return int(rid)
    return rid


@router.get("/{iid}/settings/sections")
async def sections(iid: int, db: Session = Depends(get_db)):
    """The settings menu of an app that declares its own (Servarr apps use the built-in one: sections is null)."""
    row = _settings_row(db, iid)
    cls = get_connector_class(row.type)
    if row.type in ARR:
        return {"sections": None, "restartable": True}
    return {"sections": getattr(cls, "SETTINGS_SECTIONS", []), "restartable": bool(getattr(cls, "RESTARTABLE", False))}


def _audit_diff(diff: list[dict]) -> list[dict]:
    return [{"field": d["field"]} if d.get("secret") else {"field": d["field"], "from": d.get("from"), "to": d.get("to")} for d in diff]


def _managed(db: Session, iid: int, key: str) -> set[int]:
    """Ids the TRaSH sync manages for this instance (only while the selection is enabled)."""
    sel = kv_get(db, f"trash:sel:{iid}") or {}
    if not sel.get("enabled", True):
        return set()
    return {int(v) for v in ((kv_get(db, f"trash:state:{iid}") or {}).get(key) or {}).values()}


# ---- config areas ------------------------------------------------------------------------------
@router.get("/{iid}/settings/config/{area}")
async def config_get(iid: int, area: Slug, db: Session = Depends(get_db)):
    return await _call(_settings_row(db, iid), "settings_config", area)


class ConfigIn(BaseModel):
    changes: dict[str, Any] = Field(min_length=1, max_length=100)


@router.put("/{iid}/settings/config/{area}")
async def config_put(iid: int, body: ConfigIn, request: Request, area: Slug, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    row = _settings_row(db, iid)
    _writable(row)
    r = await _call(row, "settings_config_save", area, body.changes)
    if r["changed"]:
        audit(db, request, user, f"settings.{area}", row.name, {"changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


@router.post("/{iid}/settings/restart")
async def restart(iid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _settings_row(db, iid)
    _writable(row)
    r = await _call(row, "settings_restart")
    audit(db, request, user, "settings.restart", row.name, {})
    _after_write(row)
    return r


# ---- root folders ------------------------------------------------------------------------------
@router.get("/{iid}/settings/rootfolders")
async def roots(iid: int, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_root_folders")


class RootIn(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


@router.post("/{iid}/settings/rootfolders")
async def root_add(iid: int, body: RootIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_root_folder_add", body.path.strip())
    audit(db, request, user, "settings.rootfolder_add", row.name, {"path": r.get("path")})
    _after_write(row)
    return r


@router.delete("/{iid}/settings/rootfolders/{rid}")
async def root_delete(iid: int, rid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_root_folder_delete", rid)
    audit(db, request, user, "settings.rootfolder_delete", row.name, r)
    _after_write(row)
    return r


# ---- providers -----------------------------------------------------------------------------------
@router.get("/{iid}/settings/providers/{kind}")
async def providers(iid: int, kind: Slug, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_providers", kind)


@router.get("/{iid}/settings/providers/{kind}/schema")
async def provider_schema(iid: int, kind: Slug, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_schema", kind)


@router.get("/{iid}/settings/providers/{kind}/schema/template")
async def provider_template(iid: int, kind: Slug, key: str = Query(min_length=1, max_length=200),
                            preset: str | None = Query(None, max_length=200), db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_template", kind, key, preset)


class ProviderIn(BaseModel):
    implementation: str | None = Field(None, max_length=100)  # required when creating (or template)
    template: str | None = Field(None, max_length=200)  # schema entry to start from (Prowlarr indexer definitions)
    preset: str | None = Field(None, max_length=200)
    name: str | None = Field(None, max_length=100)
    props: dict[str, Any] = Field(default_factory=dict, max_length=100)
    fields: dict[str, Any] = Field(default_factory=dict, max_length=200)
    tags: list[int] | None = Field(None, max_length=100)


def _body(b: ProviderIn) -> dict[str, Any]:
    return b.model_dump(exclude_unset=True)


@router.post("/{iid}/settings/providers/{kind}/test")
async def provider_test_new(iid: int, body: ProviderIn, kind: Slug, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_test", kind, None, _body(body))


@router.post("/{iid}/settings/providers/{kind}/{pid}/test")
async def provider_test(iid: int, pid: int, body: ProviderIn, kind: Slug, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_test", kind, pid, _body(body))


@router.post("/{iid}/settings/providers/{kind}")
async def provider_create(iid: int, body: ProviderIn, request: Request, kind: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    if not (body.implementation or body.template) or not body.name:
        raise HTTPException(422, "Choose a type and a name")
    r = await _call(row, "settings_provider_save", kind, None, _body(body))
    audit(db, request, user, f"settings.{kind}_add", row.name, {"name": r.get("name"), "implementation": body.template or body.implementation,
                                                                 "changes": _audit_diff(r["changed"])})
    _after_write(row)
    return r


@router.put("/{iid}/settings/providers/{kind}/{pid}")
async def provider_update(iid: int, pid: int, body: ProviderIn, request: Request, kind: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    b = _body(body)
    for k in ("implementation", "template", "preset"):
        b.pop(k, None)
    r = await _call(row, "settings_provider_save", kind, pid, b)
    if r["changed"]:
        audit(db, request, user, f"settings.{kind}_edit", row.name, {"name": r.get("name"), "changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


@router.delete("/{iid}/settings/providers/{kind}/{pid}")
async def provider_delete(iid: int, pid: int, request: Request, kind: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_provider_delete", kind, pid)
    audit(db, request, user, f"settings.{kind}_delete", row.name, r)
    _after_write(row)
    return r


# ---- simple lists: delay/release/sync profiles, remote path mappings, list exclusions, tags --------------------
@router.get("/{iid}/settings/resources/{res}")
async def resources(iid: int, res: Slug, db: Session = Depends(get_db)):
    return await _call(_settings_row(db, iid), "settings_resources", res)


class ResourceIn(BaseModel):
    values: dict[str, Any] = Field(min_length=1, max_length=50)


@router.post("/{iid}/settings/resources/{res}")
async def resource_create(iid: int, body: ResourceIn, request: Request, res: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _settings_row(db, iid)
    _writable(row)
    r = await _call(row, "settings_resource_save", res, None, body.values)
    audit(db, request, user, f"settings.{res}_add", row.name, {"changes": _audit_diff(r["changed"])})
    _after_write(row)
    return r


@router.put("/{iid}/settings/resources/{res}/{rid:path}")
async def resource_update(iid: int, rid: str, body: ResourceIn, request: Request, res: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _settings_row(db, iid)
    _writable(row)
    r = await _call(row, "settings_resource_save", res, _rid(row, rid), body.values)
    if r["changed"]:
        audit(db, request, user, f"settings.{res}_edit", row.name, {"id": rid, "changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


@router.delete("/{iid}/settings/resources/{res}/{rid:path}")
async def resource_delete(iid: int, rid: str, request: Request, res: Slug, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _settings_row(db, iid)
    _writable(row)
    r = await _call(row, "settings_resource_delete", res, _rid(row, rid))
    audit(db, request, user, f"settings.{res}_delete", row.name, r)
    _after_write(row)
    return r


# ---- quality definitions (size limits) ------------------------------------------------------------------
@router.get("/{iid}/settings/qualitydefinitions")
async def quality_definitions(iid: int, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_quality_definitions")


class QualityDefsIn(BaseModel):
    changes: dict[str, dict[str, Any]] = Field(min_length=1, max_length=200)


@router.put("/{iid}/settings/qualitydefinitions")
async def quality_definitions_put(iid: int, body: QualityDefsIn, request: Request, db: Session = Depends(get_db),
                                  user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_quality_definitions_save", body.changes)
    if r["changed"]:
        audit(db, request, user, "settings.quality_definitions", row.name, {"changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


# ---- custom formats ----------------------------------------------------------------------------------
@router.get("/{iid}/settings/customformats")
async def custom_formats(iid: int, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_custom_formats", _managed(db, iid, "cfs"))


class CustomFormatIn(BaseModel):
    name: str | None = Field(None, max_length=100)
    include_when_renaming: bool | None = None
    specifications: list[dict[str, Any]] | None = Field(None, max_length=100)


@router.post("/{iid}/settings/customformats")
async def custom_format_create(iid: int, body: CustomFormatIn, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_custom_format_save", None, body.model_dump(exclude_none=True))
    audit(db, request, user, "settings.custom_format_add", row.name, {"name": r.get("name"), "changes": _audit_diff(r["changed"])})
    _after_write(row)
    return r


@router.put("/{iid}/settings/customformats/{cid}")
async def custom_format_update(iid: int, cid: int, body: CustomFormatIn, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_custom_format_save", cid, body.model_dump(exclude_none=True))
    if r["changed"]:
        audit(db, request, user, "settings.custom_format_edit", row.name, {"name": r.get("name"), "changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


@router.delete("/{iid}/settings/customformats/{cid}")
async def custom_format_delete(iid: int, cid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_custom_format_delete", cid)
    audit(db, request, user, "settings.custom_format_delete", row.name, r)
    _after_write(row)
    return r


# ---- quality profiles + custom format scores --------------------------------------------------------
@router.get("/{iid}/settings/profiles")
async def profiles(iid: int, db: Session = Depends(get_db)):
    row = _arr(db, iid)
    r = await _call(row, "settings_profiles")
    managed = _managed(db, iid, "profiles")
    for p in r["profiles"]:
        p["trash_managed"] = p["id"] in managed
    return r


class ProfileNewIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    copy_from: int


@router.post("/{iid}/settings/profiles")
async def profile_create(iid: int, body: ProfileNewIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_profile_create", body.name, body.copy_from)
    audit(db, request, user, "settings.quality_profile_add", row.name, r)
    _after_write(row)
    return r


@router.delete("/{iid}/settings/profiles/{pid}")
async def profile_delete(iid: int, pid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    if pid in _managed(db, iid, "profiles"):
        raise HTTPException(409, "ArrHub's TRaSH sync manages this profile. Remove it from your TRaSH selection first.")
    r = await _call(row, "settings_profile_delete", pid)
    audit(db, request, user, "settings.quality_profile_delete", row.name, r)
    _after_write(row)
    return r


class ProfileIn(BaseModel):
    name: str | None = Field(None, max_length=100)
    upgrade_allowed: bool | None = None
    cutoff: int | None = None
    min_format_score: int | None = None
    cutoff_format_score: int | None = None
    min_upgrade_format_score: int | None = None
    language: int | None = None
    allowed: dict[str, bool] = Field(default_factory=dict, max_length=200)
    scores: dict[str, int] = Field(default_factory=dict, max_length=2000)


@router.put("/{iid}/settings/profiles/{pid}")
async def profile_update(iid: int, pid: int, body: ProfileIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_profile_save", pid, body.model_dump(exclude_none=True))
    if r["changed"]:
        audit(db, request, user, "settings.quality_profile", row.name, {"name": r.get("name"), "changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r
