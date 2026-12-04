"""Alert engine: derives alerts from the poller cache and syncs them to the DB.

Each candidate has a stable fingerprint. New fingerprints open an alert, existing ones are
refreshed, and fingerprints that disappear are resolved (kept as history). Thresholds are
defaults for now; configurable rules arrive with Settings → Notifications (Stage 12).
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from ..db import Alert, Integration, KeyValue, SessionLocal

log = logging.getLogger("arrhub.alerts")

DISK_USED_PCT = 85.0
RAM_USED_PCT = 90.0
HISTORY_DAYS = 14
SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


@dataclass
class Candidate:
    fingerprint: str
    severity: str
    category: str
    title: str
    message: str = ""
    link: str = ""
    integration_id: int | None = None


def _h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _gb(n: float | None) -> str:
    return f"{(n or 0) / 1024**3:.0f} GB"


def evaluate(rows: list[Integration], snapshots: dict, summaries: dict) -> list[Candidate]:
    out: list[Candidate] = []
    by_type: dict[str, list[Integration]] = {}
    for r in rows:
        by_type.setdefault(r.type, []).append(r)

    def down(r: Integration) -> bool:
        s = snapshots.get(r.id)
        return s is not None and s.state in ("offline", "error")

    for r in rows:
        snap = snapshots.get(r.id)
        link = f"/app/{r.id}"
        if snap is None or snap.state == "pending":
            continue
        if down(r):
            what = "is unreachable" if snap.state == "offline" else "is returning errors"
            out.append(Candidate(f"conn:{r.id}", "error", "connection", f"{r.name} {what}", f"{snap.message} {snap.hint}".strip(), link, r.id))
            continue
        s = summaries.get(r.id) or {}
        for h in s.get("health") or []:
            out.append(Candidate(f"health:{r.id}:{_h(h.get('source', '') + h.get('message', ''))}",
                                 "error" if h.get("type") == "error" else "warning", "health",
                                 f"{r.name}: {h.get('message')}", h.get("source") or "", h.get("wiki_url") or link, r.id))
        q = s.get("queue") or {}
        if q.get("attention"):
            titles = ", ".join(i.get("title") or "?" for i in q.get("attention_items", [])[:3])
            out.append(Candidate(f"queue:{r.id}", "warning", "download",
                                 f"{r.name}: {_n(q['attention'], 'download')} {'needs' if q['attention'] == 1 else 'need'} attention",
                                 f"Import blocked or failed: {titles}", f"{link}/queue", r.id))
        for st in s.get("storage") or []:
            if st.get("total") and st.get("free") is not None:
                used = 100 * (1 - st["free"] / st["total"])
                if used >= DISK_USED_PCT:
                    out.append(Candidate(f"disk:{r.id}:{_h(st.get('path', ''))}", "warning", "storage",
                                         f"{r.name}: {st.get('path')} is {used:.0f}% full", f"{_gb(st['free'])} free", link, r.id))
        for f in s.get("failing") or []:
            out.append(Candidate(f"indexer:{r.id}:{_h(f.get('name', ''))}", "warning", "indexer",
                                 f"Indexer {f.get('name')} is failing", f"Disabled until {f.get('disabled_till')}", f"{link}/indexers", r.id))
        if r.type == "bazarr":
            missing = (s.get("missing_movies") or 0) + (s.get("missing_episodes") or 0)
            if missing:
                out.append(Candidate(f"subs:{r.id}", "info", "subtitles", f"{_n(missing, 'item')} missing subtitles",
                                     f"{s.get('missing_movies') or 0} movies, {s.get('missing_episodes') or 0} episodes", f"{link}/wanted", r.id))
            if s.get("providers_throttled"):
                out.append(Candidate(f"subsprov:{r.id}", "warning", "subtitles", f"{r.name}: {_n(s['providers_throttled'], 'subtitle provider')} throttled", "", link, r.id))
        if r.type == "recyclarr":
            last = s.get("last_sync") or {}
            if last.get("status") in ("failed", "partial", "interrupted"):
                what = {"failed": "failed", "partial": "was only partly applied", "interrupted": "was interrupted"}[last["status"]]
                who = "Scheduled" if last.get("trigger") == "scheduled" else "Manual"
                out.append(Candidate(f"trash-sync:{r.id}", "error" if last["status"] == "failed" else "warning", "trash",
                                     f"TRaSH sync {what}", f"{who} run · {', '.join(last.get('instances') or []) or 'all instances'}",
                                     f"{link}/history?id={last.get('id')}", r.id))
        if r.type == "seerr" and s.get("pending"):
            out.append(Candidate(f"requests:{r.id}", "info", "requests", f"{_n(s['pending'], 'request')} awaiting approval", "", f"{link}/requests", r.id))
        if r.type == "qbittorrent" and s.get("errored"):
            out.append(Candidate(f"qbit-err:{r.id}", "warning", "download", f"{r.name}: {_n(s['errored'], 'torrent')} errored", "", f"{link}/queue", r.id))
        if r.type == "proxmox":
            if (s.get("mem_pct") or 0) >= RAM_USED_PCT:
                out.append(Candidate(f"pve-ram:{r.id}", "warning", "proxmox", f"{s.get('node')} RAM at {s['mem_pct']:.0f}%", "", link, r.id))
            for st in s.get("storage") or []:
                if (st.get("used_pct") or 0) >= DISK_USED_PCT:
                    out.append(Candidate(f"pve-disk:{r.id}:{st['id']}", "warning", "storage",
                                         f"Storage {st['id']} is {st['used_pct']:.0f}% full", f"{_gb((st.get('total') or 0) - (st.get('used') or 0))} free", link, r.id))
            for g in (s.get("guests") or {}).values():
                if g.get("status") == "running" and (g.get("mem_pct") or 0) >= RAM_USED_PCT:
                    out.append(Candidate(f"pve-guest-ram:{r.id}:{g['vmid']}", "warning", "proxmox",
                                         f"{g.get('type', 'guest').upper()} {g['vmid']} ({g.get('name')}) RAM at {g['mem_pct']:.0f}%", "", f"{link}/guests", r.id))

    # Dependency awareness
    arrs = by_type.get("sonarr", []) + by_type.get("radarr", [])
    prowlarrs = by_type.get("prowlarr", [])
    if prowlarrs and all(down(p) for p in prowlarrs):
        for a in arrs:
            if not down(a):
                out.append(Candidate(f"dep-prowlarr:{a.id}", "warning", "dependency", f"{a.name} can't search: Prowlarr offline",
                                     "New releases won't be found until Prowlarr is reachable.", f"/app/{prowlarrs[0].id}", a.id))
    clients = by_type.get("qbittorrent", []) + by_type.get("sabnzbd", [])
    if clients and all(down(c) for c in clients):
        for a in arrs:
            if not down(a):
                out.append(Candidate(f"dep-dl:{a.id}", "warning", "dependency", f"{a.name} can't download: no download client reachable",
                                     ", ".join(c.name for c in clients) + " offline", f"/app/{clients[0].id}", a.id))
    return out


def sync(candidates: list[Candidate], keep_integrations: set[int] | None = None) -> None:
    now = datetime.now(timezone.utc)
    seen = {c.fingerprint: c for c in candidates}
    with SessionLocal() as db:
        open_rows = {a.fingerprint: a for a in db.query(Alert).filter(Alert.resolved_at.is_(None)).all()}
        for fp, c in seen.items():
            row = open_rows.get(fp) or db.query(Alert).filter(Alert.fingerprint == fp).first()
            if row is None:
                db.add(Alert(fingerprint=fp, integration_id=c.integration_id, severity=c.severity, category=c.category,
                             title=c.title, message=c.message, link=c.link, first_seen=now, last_seen=now))
                continue
            if row.resolved_at is not None:  # recurred: reopen as a fresh occurrence
                row.first_seen, row.resolved_at, row.acknowledged_at, row.snoozed_until = now, None, None, None
            row.severity, row.title, row.message, row.link, row.last_seen = c.severity, c.title, c.message, c.link, now
        for fp, row in open_rows.items():
            if fp in seen:
                continue
            # Resolve when the condition is gone, or the integration was removed/disabled.
            if keep_integrations and row.integration_id in keep_integrations:
                continue
            row.resolved_at = now
        db.query(Alert).filter(Alert.resolved_at.is_not(None), Alert.resolved_at < now - timedelta(days=HISTORY_DAYS)).delete()
        db.commit()


async def run_alerts() -> None:
    from .poller import poller
    with SessionLocal() as db:
        rows = db.query(Integration).filter(Integration.enabled.is_(True)).all()
    ready = {r.id for r in rows if (poller.cache.get(r.id) is not None)}
    if not ready and rows:
        return  # nothing evaluated yet; avoid resolving everything at startup
    # Integrations not yet checked keep their previous alerts untouched.
    pending = {r.id for r in rows} - ready
    cands = evaluate([r for r in rows if r.id in ready], poller.cache, poller.summaries)
    cands += trash_candidates()
    sync(cands, keep_integrations=pending)


def trash_candidates(now: datetime | None = None) -> list[Candidate]:
    """Built-in TRaSH engine (D35): the latest real run failed or was partly applied; guides stale."""
    from ..db import TrashRun
    from .trash.guides import store
    from .trash.runs import engine_choice
    out: list[Candidate] = []
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        if engine_choice(db) != "builtin":
            return out
        last = (db.query(TrashRun).filter(TrashRun.preview.is_(False), TrashRun.status.notin_(["pending", "running"]))
                .order_by(TrashRun.created.desc()).first())
        has_sel = db.query(KeyValue).filter(KeyValue.key.like("trash:sel:%")).first() is not None
    if last and last.status in ("failed", "partial"):
        what = "failed" if last.status == "failed" else "was only partly applied"
        out.append(Candidate(f"trash-builtin:{last.id}", "error" if last.status == "failed" else "warning", "trash",
                             f"TRaSH sync {what}", f"{last.trigger.title()} run · {', '.join(last.instances or [])}",
                             f"/tools/trash/history?id={last.id}", None))
    if has_sel:
        st = store.status()
        if not st["available"]:
            out.append(Candidate("trash-guides", "warning", "trash", "TRaSH Guides not downloaded",
                                 st.get("last_error") or "ArrHub needs to download the guides from GitHub once.", "/tools/trash", None))
        elif st.get("last_error") and st.get("fetched_at"):
            fetched = datetime.fromisoformat(st["fetched_at"])
            if now - fetched > timedelta(days=3):
                out.append(Candidate("trash-guides", "warning", "trash", "TRaSH Guides couldn't be updated",
                                     f"Using the copy from {fetched.date().isoformat()}. {st['last_error']}", "/tools/trash", None))
    return out

