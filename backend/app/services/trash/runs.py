"""Built-in TRaSH runs, settings and the daily schedule (D33, D35).

Settings live in the key/value table:
  trash:engine            {"engine": "builtin" | "recyclarr" | "off"}       (D33, global)
  trash:schedule          {"enabled": bool, "time": "HH:MM"}                (D35, ArrHub's timezone)
  trash:schedule:last     {"date": "YYYY-MM-DD"}
  trash:sel:{iid}         Selection for one Sonarr/Radarr integration
  trash:state:{iid}       {"cfs": {trash_id: id}, "profiles": {trash_id: id}} ids ArrHub manages
Instances are addressed by integration name (unique), like Recyclarr instance names.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ...config import get_settings
from ...connectors.base import ConnectorError
from ...db import Integration, KeyValue, SessionLocal, TrashRun
from ..integrations import build_connector
from . import engine
from .guides import GuideError, store

log = logging.getLogger("arrhub.trash")

SERVICES = ("sonarr", "radarr")
KEEP_RUNS = 100
DEFAULT_TIME = "04:00"


# ---- key/value helpers ------------------------------------------------------------------------
def kv_get(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(KeyValue, key)
    return row.value if row is not None else default


def kv_set(db: Session, key: str, value: Any) -> None:
    row = db.get(KeyValue, key)
    if row is None:
        db.add(KeyValue(key=key, value=value))
    else:
        row.value = value
    db.commit()


def kv_del(db: Session, key: str) -> None:
    row = db.get(KeyValue, key)
    if row is not None:
        db.delete(row)
        db.commit()


def engine_choice(db: Session) -> str:
    v = (kv_get(db, "trash:engine") or {}).get("engine")
    if v in ("builtin", "recyclarr", "off"):
        return v
    has_recyclarr = db.query(Integration).filter(Integration.type == "recyclarr").first() is not None
    return "recyclarr" if has_recyclarr else "builtin"


def schedule(db: Session) -> dict:
    v = kv_get(db, "trash:schedule") or {}
    return {"enabled": v.get("enabled", True), "time": v.get("time") or DEFAULT_TIME}


def tz() -> ZoneInfo:
    try:
        return ZoneInfo(get_settings().tz)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def next_run(db: Session, now: datetime | None = None) -> datetime | None:
    sch = schedule(db)
    if not sch["enabled"] or engine_choice(db) != "builtin":
        return None
    now = (now or datetime.now(timezone.utc)).astimezone(tz())
    h, m = (int(x) for x in sch["time"].split(":"))
    slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
    last = (kv_get(db, "trash:schedule:last") or {}).get("date")
    if slot <= now and last == slot.date().isoformat():
        slot += timedelta(days=1)
    elif slot <= now - timedelta(hours=6):  # missed by a lot (ArrHub was down): next day
        slot += timedelta(days=1)
    return slot.astimezone(timezone.utc)


def selection(db: Session, iid: int) -> engine.Selection | None:
    v = kv_get(db, f"trash:sel:{iid}")
    return engine.Selection.model_validate(v) if v else None


def targets(db: Session) -> list[Integration]:
    return (db.query(Integration).filter(Integration.type.in_(SERVICES), Integration.enabled.is_(True))
            .order_by(Integration.name).all())


# ---- serialization (same shape as the Recyclarr connector's normalized jobs) -------------------------
def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def job_out(r: TrashRun) -> dict:
    return {"id": r.id, "status": r.status, "trigger": r.trigger, "preview": r.preview, "service": r.service,
            "instances": r.instances or [], "progress": r.progress or [], "created": iso(r.created), "started": iso(r.started),
            "finished": iso(r.finished), "scheduled_for": None, "skipped_because": r.skipped_because,
            "active": r.status in ("pending", "running"), "guide_commit": r.guide_commit}


def results_out(r: TrashRun) -> dict:
    if r.status in ("pending", "running"):
        return {"id": r.id, "available": False, "reason": "The run is still in progress", "instances": [], "total": 0}
    if r.status == "skipped":
        return {"id": r.id, "available": False, "reason": r.skipped_because or "Skipped", "instances": [], "total": 0}
    inst = (r.results or {}).get("instances") or []
    return {"id": r.id, "available": True, "status": r.status, "fault": (r.results or {}).get("fault"),
            "instances": inst, "total": sum(i.get("total", 0) for i in inst)}


# ---- running ----------------------------------------------------------------------------------------
class Busy(Exception):
    pass


class Runner:
    def __init__(self) -> None:
        self._running = False  # one run at a time (single event loop, so a flag is enough)
        self._tasks: set[asyncio.Task] = set()
        self._sched: asyncio.Task | None = None

    @property
    def busy(self) -> bool:
        return self._running

    def resolve(self, db: Session, service: str | None, names: list[str] | None, preview: bool,
                skip_read_only: bool = False) -> tuple[list[Integration], list[str]]:
        """Integrations in scope that have a selection. Read-only ones are preview-only."""
        notes: list[str] = []
        rows = []
        known = {r.name: r for r in targets(db)}
        if names:
            unknown = [n for n in names if n not in known]
            if unknown:
                raise ValueError(f"Unknown instance(s): {', '.join(unknown)}")
        for r in known.values():
            if service and r.type != service:
                continue
            if names and r.name not in names:
                continue
            sel = selection(db, r.id)
            if not sel or not sel.enabled or not sel.manages_anything():
                if names:
                    notes.append(f"{r.name} has no TRaSH selection yet")
                continue
            if (not preview or skip_read_only) and (r.options or {}).get("read_only"):
                notes.append(f"{r.name} is read-only in ArrHub, so a sync leaves it alone")
                continue
            rows.append(r)
        return rows, notes

    async def start(self, *, preview: bool, service: str | None = None, names: list[str] | None = None,
                    trigger: str = "manual", skip_read_only: bool = False) -> TrashRun:
        if self._running:
            raise Busy("A TRaSH sync is already running")
        with SessionLocal() as db:
            rows, notes = self.resolve(db, service, names, preview, skip_read_only)
            if not rows:
                raise ValueError("; ".join(notes) or "No Sonarr/Radarr instance has a TRaSH selection yet")
            try:
                guide = store.load()
            except GuideError as e:
                raise ValueError(f"{e}. Refresh the guides first.") from e
            run = TrashRun(id=str(uuid.uuid4()), trigger=trigger, preview=preview, service=service, status="pending",
                           instances=[r.name for r in rows], progress=[{"name": r.name, "status": "pending"} for r in rows],
                           guide_commit=guide.commit, results={"notes": notes})
            db.add(run)
            db.commit()
            ids = [r.id for r in rows]
        self._running = True
        t = asyncio.create_task(self._run(run.id, ids, preview, guide))
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        await asyncio.sleep(0)
        return run

    async def _run(self, run_id: str, ids: list[int], preview: bool, guide) -> None:  # noqa: ANN001
        try:
            await self._run_inner(run_id, ids, preview, guide)
        except Exception:  # noqa: BLE001
            log.exception("TRaSH run %s crashed", run_id)
            with SessionLocal() as db:
                run = db.get(TrashRun, run_id)
                if run and run.status in ("pending", "running"):
                    run.status, run.finished = "failed", datetime.now(timezone.utc)
                    db.commit()
        finally:
            self._running = False

    async def _run_inner(self, run_id: str, ids: list[int], preview: bool, guide) -> None:  # noqa: ANN001
        results: list[dict] = []
        with SessionLocal() as db:
            run = db.get(TrashRun, run_id)
            run.status, run.started = "running", datetime.now(timezone.utc)
            db.commit()
        for i, iid in enumerate(ids):
            with SessionLocal() as db:
                row = db.get(Integration, iid)
                run = db.get(TrashRun, run_id)
                prog = list(run.progress)
                prog[i] = {**prog[i], "status": "running"}
                run.progress = prog
                db.commit()
                sel = selection(db, iid)
                state = copy.deepcopy(kv_get(db, f"trash:state:{iid}") or {})
            res = await self._instance(row, sel, state, guide, preview) if row and sel else {
                "name": prog[i]["name"], "service": None, "status": "failed", "failure": None,
                "failure_text": "The integration or its TRaSH selection was removed", "fault": None,
                "outcomes": [], "sections": [], "counts": {"create": 0, "update": 0, "delete": 0}, "total": 0}
            results.append(res)
            with SessionLocal() as db:
                if not preview and row:
                    kv_set(db, f"trash:state:{iid}", state)
                run = db.get(TrashRun, run_id)
                prog = list(run.progress)
                prog[i] = {**prog[i], "status": res["status"]}
                run.progress = prog
                db.commit()
        statuses = {r["status"] for r in results}
        final = "succeeded" if statuses <= {"succeeded"} else "failed" if statuses <= {"failed"} else "partial"
        with SessionLocal() as db:
            run = db.get(TrashRun, run_id)
            run.status, run.finished = final, datetime.now(timezone.utc)
            run.results = {**(run.results or {}), "instances": results}
            db.commit()
            old = db.query(TrashRun).order_by(TrashRun.created.desc()).offset(KEEP_RUNS).all()
            for o in old:
                db.delete(o)
            db.commit()

    @staticmethod
    async def _instance(row: Integration, sel: engine.Selection, state: dict, guide, preview: bool) -> dict:  # noqa: ANN001
        c = build_connector(row)
        try:
            snap = await engine.snapshot(c, row.type, sel)
            p = engine.plan(guide, snap, sel, state, row.name)
            if preview:
                for s in p.sections.values():
                    s.status = "failed" if any(o["severity"] == "error" for o in s.outcomes) and not s.changes else "succeeded"
                return p.result()
            return await engine.apply(c, p, state)
        except ConnectorError as e:
            kind = {"auth": "API key rejected", "unreachable": "unreachable", "timeout": "timed out"}.get(e.kind, e.kind)
            return {"name": row.name, "service": row.type, "status": "failed", "failure": e.kind,
                    "failure_text": f"{row.type.title()} {kind}: {e.message}", "fault": None, "outcomes": [], "sections": [],
                    "counts": {"create": 0, "update": 0, "delete": 0}, "total": 0}
        except Exception as e:  # noqa: BLE001
            log.exception("TRaSH sync failed for %s", row.name)
            return {"name": row.name, "service": row.type, "status": "failed", "failure": "internal",
                    "failure_text": f"Unexpected error: {e.__class__.__name__}", "fault": None, "outcomes": [], "sections": [],
                    "counts": {"create": 0, "update": 0, "delete": 0}, "total": 0}
        finally:
            await c.aclose()

    # ---- daily schedule (D35) ---------------------------------------------------------------------
    def start_scheduler(self) -> None:
        if self._sched is None:
            self._sched = asyncio.create_task(self._scheduler(), name="arrhub-trash-schedule")

    async def stop(self) -> None:
        for t in [self._sched, *self._tasks]:
            if t:
                t.cancel()
        self._sched = None

    async def _scheduler(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("TRaSH schedule tick failed")
            await asyncio.sleep(30)

    async def tick(self, now: datetime | None = None) -> str | None:
        now = now or datetime.now(timezone.utc)
        with SessionLocal() as db:
            due = next_run(db, now)
            if due is None or due > now:
                return None
            kv_set(db, "trash:schedule:last", {"date": due.astimezone(tz()).date().isoformat()})
        try:
            await store.refresh()
        except GuideError as e:
            log.warning("Scheduled TRaSH guide refresh failed, using the cached copy: %s", e)
        if self.busy:
            return None
        try:
            run = await self.start(preview=False, trigger="scheduled")
        except (ValueError, Busy) as e:
            log.info("Scheduled TRaSH sync skipped: %s", e)
            return None
        return run.id


runner = Runner()
