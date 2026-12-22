"""Runs the Brain (D41): collects proposals, then suggests them or carries them out, depending on each rule's mode."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func

from ...audit import audit
from ...connectors.base import ConnectorError
from ...db import BrainAction, Integration, SessionLocal, utcnow
from .. import lists
from ..crossapp import app_ref
from ..kv import kv_get, kv_put
from .log import aware, record, tidy
from .rules import RULES, Context, Param, Proposal, Rule, read_only

log = logging.getLogger("arrhub.brain")
SETTINGS_KEY, STATE_KEY = "brain:settings", "brain:state"
MODES = ("off", "ask", "auto")
EVERY_MIN = 5
MAX_AUTO = 25          # per rule and run: a wrong setting can't empty a client in one go
RETRY_FAILED_H = 6     # a failed action isn't retried on its own before this
BRAIN = SimpleNamespace(username="Brain")
PROTECT_DEFAULT = {"tags": ["keep"], "categories": [], "trackers": []}


class BrainError(Exception):
    pass


# ---- settings -----------------------------------------------------------------------------
def _clean(p: Param, v: Any) -> Any:
    if p.type == "bool":
        if not isinstance(v, bool):
            raise BrainError(f"{p.label}: choose on or off")
        return v
    if p.type == "select":
        if v not in {o[0] for o in p.options}:
            raise BrainError(f"{p.label}: unknown choice")
        return v
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not p.min <= v <= p.max:
        raise BrainError(f"{p.label}: enter a number from {p.min:g} to {p.max:g}")
    return int(v) if float(v).is_integer() else round(float(v), 2)


def settings() -> dict[str, Any]:
    with SessionLocal() as db:
        v = kv_get(db, SETTINGS_KEY)
    rules = {}
    for rid, rule in RULES.items():
        cur = (v.get("rules") or {}).get(rid) or {}
        params = {p.key: p.default for p in rule.params}
        for p in rule.params:
            if p.key in (cur.get("params") or {}):
                try:
                    params[p.key] = _clean(p, cur["params"][p.key])
                except BrainError:
                    pass  # a setting from an older version that no longer fits: use the default
        rules[rid] = {"mode": cur.get("mode") if cur.get("mode") in MODES else rule.default_mode, "params": params}
    return {"enabled": v.get("enabled", True), "protect": {**PROTECT_DEFAULT, **(v.get("protect") or {})}, "rules": rules}


def save(value: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as db:
        kv_put(db, SETTINGS_KEY, value)
    return value


def update_rule(rid: str, mode: str | None, params: dict[str, Any] | None) -> dict[str, Any]:
    rule = RULES.get(rid)
    if not rule:
        raise BrainError("Unknown rule")
    cur = settings()
    r = cur["rules"][rid]
    if mode is not None:
        if mode not in MODES:
            raise BrainError("Unknown mode")
        r["mode"] = mode
    known = {p.key: p for p in rule.params}
    for k, v in (params or {}).items():
        if k not in known:
            raise BrainError("Unknown setting")
        r["params"][k] = _clean(known[k], v)
    save(cur)
    if r["mode"] == "off":
        clear_suggestions(rid)
    return r


def clear_suggestions(rid: str | None = None) -> None:
    with SessionLocal() as db:
        q = db.query(BrainAction).filter(BrainAction.status == "suggested")
        (q.filter(BrainAction.rule == rid) if rid else q).delete()
        db.commit()


def missing_apps(rule: Rule, rows: list[Integration]) -> list[list[str]]:
    have = {r.type for r in rows if r.enabled}
    return [list(g) for g in rule.needs if not have & set(g)]


# ---- running -----------------------------------------------------------------------------------
class Engine:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.task: asyncio.Task | None = None
        self.running = False

    def start(self) -> None:
        self.task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    async def _loop(self) -> None:
        await asyncio.sleep(60)  # let the first status checks come in
        while True:
            try:
                await self.run()
            except Exception:  # noqa: BLE001 - the Brain must never die of one bad run
                log.exception("Brain run failed")
            try:
                await lists.sync_due()
            except Exception:  # noqa: BLE001
                log.exception("List sync failed")
            await asyncio.sleep(EVERY_MIN * 60)

    @staticmethod
    def _rows() -> list[Integration]:
        with SessionLocal() as db:
            return db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()

    async def run(self, only: str | None = None) -> dict[str, Any]:
        """One look around. `only` limits it to a rule (after its settings changed)."""
        async with self.lock:
            self.running = True
            try:
                return await self._run(only)
            finally:
                self.running = False

    async def _collect(self, rule: Rule, ctx: Context, cfg: dict[str, Any]) -> list[Proposal] | None:
        """None when the rule couldn't look at all: its open suggestions are then left as they are."""
        try:
            return await rule.propose(ctx, cfg["params"])
        except ConnectorError as e:
            ctx.note(rule.id, e.message)
        except (asyncio.TimeoutError, TimeoutError):
            ctx.note(rule.id, "An app took too long to answer")
        except Exception as e:  # noqa: BLE001
            log.exception("Rule %s failed", rule.id)
            ctx.note(rule.id, f"Something unexpected went wrong ({e.__class__.__name__})")
        return None

    async def _run(self, only: str | None) -> dict[str, Any]:
        cfg, rows = settings(), self._rows()
        ctx = Context(rows, cfg["protect"])
        done = 0
        with SessionLocal() as db:
            prev = kv_get(db, STATE_KEY)
        seen = {**(prev.get("rules") or {})}
        for rid, rule in RULES.items():
            if only and rid != only:
                continue
            rc = cfg["rules"][rid]
            if not cfg["enabled"] or rc["mode"] == "off" or missing_apps(rule, rows):
                clear_suggestions(rid)
                seen.pop(rid, None)
                continue
            proposals = await self._collect(rule, ctx, rc)
            seen[rid] = {"at": utcnow().isoformat(timespec="seconds"), "open": len(proposals or [])}
            if proposals is None:
                continue
            if rc["mode"] == "auto":
                clear_suggestions(rid)
                blocked = self._blocked()
                for p in [p for p in proposals if p.fingerprint not in blocked][:MAX_AUTO]:
                    done += 1 if await self.carry_out(p, automatic=True) else 0
            else:
                self._suggest(rid, proposals)
        tidy()
        keep_notes = [n for n in prev.get("notes") or [] if only and n["rule"] != only]
        value = {"at": utcnow().isoformat(timespec="seconds") if not only else prev.get("at"), "notes": [*keep_notes, *ctx.notes][:40], "rules": seen,
                 "seeding": ctx.watching[:500] if "cleanup" in ([only] if only else RULES) else prev.get("seeding") or []}
        with SessionLocal() as db:
            kv_put(db, STATE_KEY, value)
        return {"done": done, "at": value["at"]}

    @staticmethod
    def _blocked() -> set[str]:
        """Dismissed forever, or failed a moment ago."""
        since = utcnow() - timedelta(hours=RETRY_FAILED_H)
        with SessionLocal() as db:
            return {f for (f, s, c) in db.query(BrainAction.fingerprint, BrainAction.status, BrainAction.created).filter(BrainAction.status.in_(("dismissed", "failed"))).all()
                    if s == "dismissed" or aware(c) > since}

    def _suggest(self, rid: str, proposals: list[Proposal]) -> None:
        with SessionLocal() as db:
            open_ = {r.fingerprint: r for r in db.query(BrainAction).filter(BrainAction.rule == rid, BrainAction.status == "suggested").all()}
            dismissed = {f for (f,) in db.query(BrainAction.fingerprint).filter(BrainAction.status == "dismissed").all()}
            seen = set()
            for p in proposals:
                fp = p.fingerprint[:255]
                if fp in dismissed or fp in seen:
                    continue
                seen.add(fp)
                row = open_.get(fp)
                if not row:
                    row = BrainAction(rule=rid, fingerprint=fp, status="suggested")
                    db.add(row)
                row.title, row.action, row.reason, row.data, row.integration_id, row.updated = p.title[:255], p.action[:255], p.reason, p.data, p.integration_id, utcnow()
            for fp, row in open_.items():
                if fp not in seen:  # no longer true
                    db.delete(row)
            db.commit()

    async def carry_out(self, p: Proposal, automatic: bool, user: Any = None, request: Any = None) -> bool:
        kw = {"automatic": automatic, "integration_id": p.integration_id}
        try:
            await p.run()
        except (ConnectorError, asyncio.TimeoutError, TimeoutError) as e:
            msg = getattr(e, "message", None) or "The app took too long to answer"
            record(p.rule, p.fingerprint, p.title, p.reason, p.action, p.data, status="failed", error=msg, **kw)
            with SessionLocal() as db:
                audit(db, request, user or BRAIN, f"brain.{p.rule}", p.title, {"action": p.action, "error": msg})
            return False
        record(p.rule, p.fingerprint, p.title, p.reason, p.action, p.data, **kw)
        with SessionLocal() as db:
            audit(db, request, user or BRAIN, f"brain.{p.rule}", p.title, {"action": p.action, "reason": p.reason, "automatic": automatic})
        from ..crossapp import clear_activity_cache
        clear_activity_cache()
        return True

    async def approve(self, ids: list[int], user: Any, request: Any) -> dict[str, Any]:
        """Do what was suggested, after checking with live data that it still holds."""
        with SessionLocal() as db:
            want = {r.fingerprint: (r.id, r.rule) for r in db.query(BrainAction).filter(BrainAction.id.in_(ids), BrainAction.status == "suggested").all()}
        out = {"done": 0, "failed": 0, "gone": len(set(ids)) - len(want)}
        if not want:
            return out
        async with self.lock:
            cfg, rows = settings(), self._rows()
            ctx = Context(rows, cfg["protect"])
            for rid in {r for _, r in want.values()}:
                rule = RULES.get(rid)
                fresh = await self._collect(rule, ctx, cfg["rules"][rid]) if rule and not missing_apps(rule, rows) else []
                if fresh is None:
                    raise BrainError(next((n["text"] for n in ctx.notes if n["rule"] == rid), "The apps didn't answer"))
                todo = {p.fingerprint[:255]: p for p in fresh}
                for fp, (aid, r) in want.items():
                    if r != rid:
                        continue
                    if fp not in todo:
                        out["gone"] += 1
                        with SessionLocal() as db:
                            db.query(BrainAction).filter(BrainAction.id == aid).delete()
                            db.commit()
                    elif await self.carry_out(todo[fp], automatic=False, user=user, request=request):
                        out["done"] += 1
                    else:
                        out["failed"] += 1
        return out


engine = Engine()


# ---- reading ---------------------------------------------------------------------------------------
def totals(days: int = 30) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    with SessionLocal() as db:
        rows = db.query(BrainAction.rule, BrainAction.data).filter(BrainAction.status == "done", BrainAction.created >= since).all()
        waiting = db.query(func.count(BrainAction.id)).filter(BrainAction.status == "suggested").scalar() or 0
        failed = db.query(func.count(BrainAction.id)).filter(BrainAction.status == "failed", BrainAction.created >= utcnow() - timedelta(days=1)).scalar() or 0
    by: dict[str, int] = {}
    for rule, data in rows:
        # Batches count what's in them, so "searched" means titles, not runs.
        d = data or {}
        by[rule] = by.get(rule, 0) + (max(1, len(d.get("details") or [])) if rule in ("search", "subtitles", "lists") else 1)
    return {"days": days, "actions": len(rows), "by_rule": by, "freed": sum((d or {}).get("size") or 0 for r, d in rows if r == "cleanup"), "waiting": waiting, "failed": failed}


def state() -> dict[str, Any]:
    with SessionLocal() as db:
        return kv_get(db, STATE_KEY)


def brief(rows: list[Integration]) -> dict[str, Any]:
    """The Brain in a nutshell, for Home."""
    cfg = settings()
    usable = [rid for rid, r in RULES.items() if not missing_apps(r, rows)]
    modes = [cfg["rules"][rid]["mode"] for rid in usable]
    return {"enabled": cfg["enabled"], "available": len(usable), "auto": modes.count("auto"), "ask": modes.count("ask"), "at": state().get("at"), **totals()}


def overview(rows: list[Integration]) -> dict[str, Any]:
    cfg, st = settings(), state()
    out = []
    for rid, r in RULES.items():
        apps = [app_ref(x) for x in rows if any(x.type in g for g in r.needs)]
        writers = [x for x in rows if any(x.type in g for g in r.needs) and read_only(x)]
        out.append({"id": rid, "label": r.label, "summary": r.summary, "destructive": r.destructive, "needs": missing_apps(r, rows), "apps": apps,
                    "read_only": [x.name for x in writers], **cfg["rules"][rid], "seen": (st.get("rules") or {}).get(rid),
                    "fields": [{"key": p.key, "label": p.label, "type": p.type, "unit": p.unit, "min": p.min, "max": p.max, "step": p.step, "help": p.help, "default": p.default,
                                "options": [{"value": v, "label": lb} for v, lb in p.options]} for p in r.params]})
    names = {x.id for x in rows}
    return {"enabled": cfg["enabled"], "protect": cfg["protect"], "rules": out, "at": st.get("at"), "running": engine.running, "every_minutes": EVERY_MIN,
            "notes": [n for n in st.get("notes") or [] if n.get("app_id") is None or n["app_id"] in names], "totals": totals()}
