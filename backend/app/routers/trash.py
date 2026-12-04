"""Built-in TRaSH engine API (D32–D35): /api/trash/*.

Jobs, results and scopes use the same shapes as the Recyclarr routes, so one UI drives both.
"""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import Integration, TrashRun, User, get_db
from ..security import get_current_user
from ..services.poller import poller
from ..services.trash import engine
from ..services.trash.guides import GuideError, store
from ..services.trash.runs import (Busy, engine_choice, iso, job_out, kv_del, kv_get, kv_set, next_run, results_out,
                                    runner, schedule, selection, targets, tz)

router = APIRouter(prefix="/api/trash", tags=["trash"], dependencies=[Depends(get_current_user)])
Service = Literal["sonarr", "radarr"]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _guide():
    try:
        return store.load()
    except GuideError as e:
        raise HTTPException(409, f"{e}. Refresh the guides first.") from e


def _target(db: Session, iid: int) -> Integration:
    row = db.get(Integration, iid)
    if not row or row.type not in ("sonarr", "radarr"):
        raise HTTPException(404, "Sonarr/Radarr integration not found")
    return row


def _sel_summary(guide, row: Integration, sel: engine.Selection | None) -> dict | None:  # noqa: ANN001
    if not sel:
        return None
    g = guide.svc(row.type) if guide else None
    profs = []
    for p in sel.profiles:
        gp = g.profiles.get(p.trash_id) if g else None
        profs.append({"trash_id": p.trash_id, "name": p.name or (gp or {}).get("name") or p.trash_id,
                      "custom_formats": len(engine.profile_cfs(g, p)) if gp else None, "missing": g is not None and gp is None})
    return {"enabled": sel.enabled, "profiles": profs, "quality_size": sel.quality_size,
            "naming": bool(sel.naming), "delete_unused": sel.delete_unused}


@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    try:
        guide = store.load()
    except GuideError:
        guide = None
    runs = db.query(TrashRun).order_by(TrashRun.created.desc()).limit(50).all()
    last = next((r for r in runs if not r.preview and r.status not in ("pending", "running")), None)
    active = next((r for r in runs if r.status in ("pending", "running")), None)
    recyclarr = db.query(Integration).filter(Integration.type == "recyclarr").order_by(Integration.id).first()
    rsum = poller.summaries.get(recyclarr.id) if recyclarr else None
    nxt = next_run(db)
    return {
        "engine": engine_choice(db),
        "guide": store.status(),
        "schedule": {**schedule(db), "next": iso(nxt), "time_zone": str(tz())},
        "instances": [{"id": r.id, "name": r.name, "service": r.type, "enabled": r.enabled,
                       "read_only": bool((r.options or {}).get("read_only")),
                       "selection": _sel_summary(guide, r, selection(db, r.id))} for r in targets(db)],
        "last_sync": job_out(last) if last else None,
        "active": job_out(active) if active else None,
        "recyclarr": {"id": recyclarr.id, "name": recyclarr.name,
                      "schedule_enabled": (rsum or {}).get("schedule_enabled")} if recyclarr else None,
    }


class EngineIn(BaseModel):
    engine: Literal["builtin", "recyclarr", "off"]


@router.put("/engine")
def set_engine(body: EngineIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    before = engine_choice(db)
    kv_set(db, "trash:engine", {"engine": body.engine})
    audit(db, request, user, "trash.engine", body.engine, {"from": before, "to": body.engine})
    return {"engine": body.engine}


class ScheduleIn(BaseModel):
    enabled: bool
    time: str = Field("04:00", max_length=5)


@router.put("/schedule")
def set_schedule(body: ScheduleIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not TIME_RE.match(body.time):
        raise HTTPException(422, "Time must be HH:MM (24-hour)")
    before = schedule(db)
    kv_set(db, "trash:schedule", {"enabled": body.enabled, "time": body.time})
    kv_del(db, "trash:schedule:last")
    audit(db, request, user, "trash.schedule", f"{'on' if body.enabled else 'off'} {body.time}", {"from": before})
    return {**schedule(db), "next": iso(next_run(db))}


@router.post("/guides/refresh")
async def refresh_guides(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        st = await store.refresh()
    except GuideError as e:
        raise HTTPException(502, {"message": str(e), "kind": "guides"}) from e
    audit(db, request, user, "trash.guides_refresh", st.get("commit") or "", {"files": st.get("files")})
    return st


def suggested_size(g, service: str, p: dict) -> str | None:
    """The guide's quality-size set for a profile. Radarr profiles don't name one, so fall back
    to the guide's own advice: anime sizes for anime profiles, the standard set otherwise.
    SQP profiles use their own sets, which the guide pairs by hand, so no suggestion there."""
    for v in (p.get("trash_quality_definition") or {}).values():
        if v in g.sizes_by_id:
            return g.sizes_by_id[v]["type"]
    name = (p.get("name") or "").lower()
    if "anime" in name:
        return "anime" if "anime" in g.sizes else None
    if "sqp" in name or (p.get("_slug") or "").startswith("sqp"):
        return None
    std = "movie" if service == "radarr" else "series"
    return std if std in g.sizes else None


@router.get("/catalog/{service}")
def catalog(service: Service):
    g = _guide().svc(service)
    by_group = {}
    for grp in g.profile_groups or []:
        for tid in (grp.get("profiles") or {}).values():
            by_group[tid] = grp.get("name")
    profiles = []
    for tid, p in g.profiles.items():
        if p.get("visible") is False or str(p.get("visible")).lower() == "false":
            continue
        cf_ids = list((p.get("formatItems") or {}).values())
        profiles.append({
            "trash_id": tid, "name": p["name"], "description": p.get("trash_description"), "url": p.get("trash_url"),
            "group": by_group.get(tid, "Other"), "score_set": p.get("trash_score_set"),
            "language": p.get("language"), "cutoff": p.get("cutoff"),
            "qualities": [q["name"] for q in p.get("items") or [] if q.get("allowed")],
            "custom_formats": [{"trash_id": c, "name": g.cfs[c]["name"], "score": g.score(c, p.get("trash_score_set"))}
                               for c in cf_ids if c in g.cfs],
            "groups": [{"trash_id": grp["trash_id"], "name": grp["name"], "description": grp.get("trash_description"),
                        "default": str(grp.get("default")).lower() == "true",
                        "custom_formats": [{"trash_id": c["trash_id"], "name": c["name"], "required": bool(c.get("required")),
                                            "default": str(c.get("default")).lower() == "true",
                                            "score": g.score(c["trash_id"], p.get("trash_score_set"))}
                                           for c in grp["custom_formats"] if c["trash_id"] in g.cfs]}
                       for grp in engine.groups_for(g, tid)],
            "quality_size": suggested_size(g, service, p),
        })
    order = {n: i for i, n in enumerate([x.get("name") for x in g.profile_groups or []])}
    profiles.sort(key=lambda x: (order.get(x["group"], 99), x["name"].lower()))
    return {
        "service": service,
        "profiles": profiles,
        "custom_formats": sorted(({"trash_id": t, "name": c["name"], "score": g.score(t, None)} for t, c in g.cfs.items()),
                                 key=lambda x: x["name"].lower()),
        "quality_sizes": sorted(g.sizes.keys()),
        "naming": engine.naming_options(g, service),
        "conflicts": g.conflicts,
    }


@router.get("/instances/{iid}/selection")
def get_selection(iid: int, db: Session = Depends(get_db)):
    row = _target(db, iid)
    sel = selection(db, iid)
    return {"id": row.id, "name": row.name, "service": row.type, "selection": sel.model_dump() if sel else None,
            "managed": kv_get(db, f"trash:state:{iid}") or {}}


@router.get("/instances/{iid}/default-profile/{trash_id}")
def default_profile(iid: int, trash_id: str, db: Session = Depends(get_db)):
    row = _target(db, iid)
    g = _guide().svc(row.type)
    if trash_id not in g.profiles:
        raise HTTPException(404, "Unknown TRaSH profile")
    return engine.default_profile_sel(g, trash_id).model_dump()


@router.put("/instances/{iid}/selection")
def put_selection(iid: int, body: engine.Selection, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    row = _target(db, iid)
    errs = engine.validate_selection(_guide(), row.type, body)
    if errs:
        raise HTTPException(422, {"message": errs[0], "errors": errs})
    before = selection(db, iid)
    if kv_get(db, "trash:engine") is None:  # pin the implicit choice so adding Recyclarr later doesn't flip it
        kv_set(db, "trash:engine", {"engine": engine_choice(db)})
    kv_set(db, f"trash:sel:{iid}", body.model_dump())
    g = _guide().svc(row.type)
    audit(db, request, user, "trash.selection", row.name, {
        "profiles": [p.name or g.profiles[p.trash_id]["name"] for p in body.profiles],
        "quality_size": body.quality_size, "naming": body.naming, "enabled": body.enabled,
        "previous_profiles": len(before.profiles) if before else None})
    return {"ok": True}


@router.delete("/instances/{iid}/selection")
def delete_selection(iid: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = _target(db, iid)
    kv_del(db, f"trash:sel:{iid}")
    audit(db, request, user, "trash.selection_clear", row.name)
    return {"ok": True}


@router.get("/jobs")
def jobs(limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db)):
    rows = db.query(TrashRun).order_by(TrashRun.created.desc()).limit(limit).all()
    items = [job_out(r) for r in rows]
    return {"items": items, "active": next((j for j in items if j["active"]), None)}


def _run(db: Session, job_id: str) -> TrashRun:
    r = db.get(TrashRun, job_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return r


@router.get("/jobs/{job_id}")
def job(job_id: str, db: Session = Depends(get_db)):
    return job_out(_run(db, job_id))


@router.get("/jobs/{job_id}/results")
def job_results(job_id: str, db: Session = Depends(get_db)):
    return results_out(_run(db, job_id))


class SyncIn(BaseModel):
    preview: bool = True
    service: Service | None = None
    instances: list[str] | None = Field(None, max_length=20)
    preview_job: str | None = Field(None, max_length=64)
    changes: int | None = None
    for_sync: bool = False  # preview shown in a Sync confirmation: same scope as the sync (no read-only)


@router.post("/sync")
async def sync(body: SyncIn, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if not body.preview and engine_choice(db) != "builtin":
        raise HTTPException(409, "The TRaSH engine is set to Recyclarr or Off. Switch it to Built-in to sync from ArrHub.")
    try:
        run = await runner.start(preview=body.preview, service=body.service, names=body.instances,
                                 skip_read_only=body.for_sync)
    except Busy as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, {"message": str(e), "kind": "config"}) from e
    scope = ", ".join(body.instances) if body.instances else (body.service or "all instances")
    audit(db, request, user, "trash.preview" if body.preview else "trash.sync", "built-in",
          {"scope": scope, "job": run.id, "preview_job": body.preview_job, "changes": body.changes, "engine": "builtin"})
    return {"id": run.id, "status": run.status, "created": iso(run.created)}
