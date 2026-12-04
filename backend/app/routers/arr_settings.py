"""Sonarr/Radarr settings editing (Stage 12, D39): /api/apps/{iid}/settings/*.

Every write is audited with the list of changed fields (secret values never recorded) and
refused for read-only integrations.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import User, get_db
from ..security import get_current_user
from ..services.trash.runs import kv_get
from .apps import _after_write, _call, _row, _writable

router = APIRouter(prefix="/api/apps", tags=["app-settings"], dependencies=[Depends(get_current_user)])

Area = Literal["mediamanagement", "naming"]
Kind = Literal["downloadclient", "indexer", "importlist", "notification"]
ARR = {"sonarr", "radarr"}


def _arr(db: Session, iid: int):
    row = _row(db, iid)
    if row.type not in ARR:
        raise HTTPException(404, f"{row.name} has no editable settings in ArrHub")
    return row


def _audit_diff(diff: list[dict]) -> list[dict]:
    return [{"field": d["field"]} if d.get("secret") else {"field": d["field"], "from": d.get("from"), "to": d.get("to")} for d in diff]


# ---- config areas ------------------------------------------------------------------------------
@router.get("/{iid}/settings/config/{area}")
async def config_get(iid: int, area: Area, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_config", area)


class ConfigIn(BaseModel):
    changes: dict[str, Any] = Field(min_length=1, max_length=100)


@router.put("/{iid}/settings/config/{area}")
async def config_put(iid: int, area: Area, body: ConfigIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_config_save", area, body.changes)
    if r["changed"]:
        audit(db, request, user, f"settings.{area}", row.name, {"changes": _audit_diff(r["changed"])})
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
async def providers(iid: int, kind: Kind, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_providers", kind)


@router.get("/{iid}/settings/providers/{kind}/schema")
async def provider_schema(iid: int, kind: Kind, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_schema", kind)


class ProviderIn(BaseModel):
    implementation: str | None = Field(None, max_length=100)  # required when creating
    name: str | None = Field(None, max_length=100)
    props: dict[str, Any] = Field(default_factory=dict, max_length=100)
    fields: dict[str, Any] = Field(default_factory=dict, max_length=200)
    tags: list[int] | None = Field(None, max_length=100)


def _body(b: ProviderIn) -> dict[str, Any]:
    return b.model_dump(exclude_unset=True)


@router.post("/{iid}/settings/providers/{kind}/test")
async def provider_test_new(iid: int, kind: Kind, body: ProviderIn, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_test", kind, None, _body(body))


@router.post("/{iid}/settings/providers/{kind}/{pid}/test")
async def provider_test(iid: int, kind: Kind, pid: int, body: ProviderIn, db: Session = Depends(get_db)):
    return await _call(_arr(db, iid), "settings_provider_test", kind, pid, _body(body))


@router.post("/{iid}/settings/providers/{kind}")
async def provider_create(iid: int, kind: Kind, body: ProviderIn, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    if not body.implementation or not body.name:
        raise HTTPException(422, "Choose a type and a name")
    r = await _call(row, "settings_provider_save", kind, None, _body(body))
    audit(db, request, user, f"settings.{kind}_add", row.name, {"name": r.get("name"), "implementation": body.implementation,
                                                                 "changes": _audit_diff(r["changed"])})
    _after_write(row)
    return r


@router.put("/{iid}/settings/providers/{kind}/{pid}")
async def provider_update(iid: int, kind: Kind, pid: int, body: ProviderIn, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    b = _body(body)
    b.pop("implementation", None)
    r = await _call(row, "settings_provider_save", kind, pid, b)
    if r["changed"]:
        audit(db, request, user, f"settings.{kind}_edit", row.name, {"name": r.get("name"), "changes": _audit_diff(r["changed"])})
        _after_write(row)
    return r


@router.delete("/{iid}/settings/providers/{kind}/{pid}")
async def provider_delete(iid: int, kind: Kind, pid: int, request: Request, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    row = _arr(db, iid)
    _writable(row)
    r = await _call(row, "settings_provider_delete", kind, pid)
    audit(db, request, user, f"settings.{kind}_delete", row.name, r)
    _after_write(row)
    return r


# ---- quality profiles + custom format scores --------------------------------------------------------
@router.get("/{iid}/settings/profiles")
async def profiles(iid: int, db: Session = Depends(get_db)):
    row = _arr(db, iid)
    r = await _call(row, "settings_profiles")
    managed = {int(v) for v in ((kv_get(db, f"trash:state:{iid}") or {}).get("profiles") or {}).values()}
    sel = kv_get(db, f"trash:sel:{iid}") or {}
    for p in r["profiles"]:
        p["trash_managed"] = p["id"] in managed and bool(sel.get("enabled", True))
    return r


class ProfileIn(BaseModel):
    name: str | None = Field(None, max_length=100)
    upgrade_allowed: bool | None = None
    cutoff: int | None = None
    min_format_score: int | None = None
    cutoff_format_score: int | None = None
    min_upgrade_format_score: int | None = None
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
