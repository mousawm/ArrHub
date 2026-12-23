"""Alert engine: derives alerts from the poller cache and syncs them to the DB.

Each candidate has a stable fingerprint. New fingerprints open an alert, existing ones are
refreshed, and fingerprints that disappear are resolved (kept as history). Alert rules
(Stage 12) turn kinds of alert on/off, set thresholds and how long a condition must last
before it becomes an alert. Newly opened (and optionally resolved) alerts go to the
notification targets (services/notify.py).
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..db import Alert, Integration, KeyValue, SessionLocal

log = logging.getLogger("arrhub.alerts")

DISK_USED_PCT = 85.0
RAM_USED_PCT = 90.0
RULES_KEY = "alerts:rules"
# id -> (label, description, category, has threshold, default threshold, unit)
RULE_DEFS: dict[str, dict] = {
    "app_offline": {"label": "App unreachable or failing", "category": "connection"},
    "app_health": {"label": "Health warnings reported by apps", "category": "health"},
    "import_stuck": {"label": "Downloads stuck or blocked on import", "category": "download"},
    "torrent_errored": {"label": "Errored torrents", "category": "download"},
    "disk_full": {"label": "Disk or storage pool filling up", "category": "storage", "threshold": DISK_USED_PCT, "unit": "% used"},
    "host_ram": {"label": "Proxmox node RAM high", "category": "proxmox", "threshold": RAM_USED_PCT, "unit": "% used"},
    "guest_ram": {"label": "LXC/VM RAM high", "category": "proxmox", "threshold": RAM_USED_PCT, "unit": "% used"},
    "indexer_failing": {"label": "Indexer failing", "category": "indexer"},
    "subtitles_missing": {"label": "Missing subtitles", "category": "subtitles"},
    "subtitle_providers": {"label": "Subtitle providers throttled", "category": "subtitles"},
    "requests_pending": {"label": "Requests awaiting approval", "category": "requests"},
    "trash_sync": {"label": "TRaSH sync failed or guides outdated", "category": "trash"},
    "dependency": {"label": "Search or downloads blocked by another app", "category": "dependency"},
    "brain": {"label": "The Brain couldn't do something, or a list won't sync", "category": "brain"},
    "arrhub_update": {"label": "ArrHub update available", "category": "update"},
}
PREFIX_RULE = [("conn:", "app_offline"), ("health:", "app_health"), ("queue:", "import_stuck"), ("qbit-err:", "torrent_errored"),
               ("disk:", "disk_full"), ("pve-disk:", "disk_full"), ("pve-ram:", "host_ram"), ("pve-guest-ram:", "guest_ram"),
               ("indexer:", "indexer_failing"), ("subsprov:", "subtitle_providers"), ("subs:", "subtitles_missing"),
               ("requests:", "requests_pending"), ("trash-", "trash_sync"), ("dep-", "dependency"), ("update:", "arrhub_update"), ("brain-", "brain")]
# when each condition was first seen (for "must last N minutes"); in memory, so a restart starts over
_since: dict[str, datetime] = {}


def rule_for(fingerprint: str) -> str | None:
    return next((r for p, r in PREFIX_RULE if fingerprint.startswith(p)), None)


def default_rules() -> dict[str, dict]:
    return {k: {"enabled": True, "duration": 0, **({"threshold": d["threshold"]} if "threshold" in d else {})} for k, d in RULE_DEFS.items()}


def load_rules(db) -> dict[str, dict]:
    rules = default_rules()
    row = db.get(KeyValue, RULES_KEY)
    for k, v in ((row.value if row else {}) or {}).items():
        if k in rules and isinstance(v, dict):
            rules[k].update({x: v[x] for x in ("enabled", "duration", "threshold") if x in v and (x != "threshold" or "threshold" in rules[k])})
    return rules


def apply_rules(cands: list["Candidate"], rules: dict[str, dict], open_fps: set[str], now: datetime | None = None) -> list["Candidate"]:
    """Drop disabled kinds; hold back conditions that haven't lasted long enough yet."""
    now = now or datetime.now(timezone.utc)
    out, seen = [], set()
    for c in cands:
        rid = rule_for(c.fingerprint)
        rule = rules.get(rid or "", {"enabled": True, "duration": 0})
        if not rule.get("enabled", True):
            continue
        seen.add(c.fingerprint)
        since = _since.setdefault(c.fingerprint, now)
        if c.fingerprint in open_fps or now - since >= timedelta(minutes=rule.get("duration") or 0):
            out.append(c)
    for fp in list(_since):
        if fp not in seen:
            del _since[fp]
    return out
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
    subject: str = ""  # the title without the app's name, for lists that show the app next to it
    data: dict = field(default_factory=dict)  # what tells the same problem in two apps apart from two problems


def _h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _gb(n: float | None) -> str:
    return f"{(n or 0) / 1024**3:.0f} GB"


def _why(x: dict) -> str:
    """What's wrong and what to do, for a notification that is read away from ArrHub."""
    first = (x.get("reasons") or [None])[0]
    return " ".join(filter(None, (first["why"] or first["said"], first["fix"]))) if first else x.get("message") or ""


def _when(ts: str | None) -> str:
    try:
        return f"{datetime.fromisoformat((ts or '').replace('Z', '+00:00')):%H:%M on %d %b} UTC"
    except ValueError:
        return "an unknown time"


def evaluate(rows: list[Integration], snapshots: dict, summaries: dict, rules: dict[str, dict] | None = None) -> list[Candidate]:
    rules = rules or default_rules()
    DISK_USED_PCT = float(rules["disk_full"].get("threshold", 85.0))  # noqa: N806
    HOST_RAM = float(rules["host_ram"].get("threshold", 90.0))  # noqa: N806
    GUEST_RAM = float(rules["guest_ram"].get("threshold", 90.0))  # noqa: N806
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
                                 f"{r.name}: {h.get('message')}", h.get("source") or "", h.get("wiki_url") or link, r.id,
                                 str(h.get("message") or ""), {"health": h.get("message"), "source": h.get("source")}))
        q = s.get("queue") or {}
        if q.get("attention"):
            stuck = [f"{i.get('title') or '?'}" + (f": {_why(i)}" if _why(i) else "") for i in q.get("attention_items", [])[:3]]
            out.append(Candidate(f"queue:{r.id}", "warning", "download",
                                 f"{r.name}: {_n(q['attention'], 'download')} {'needs' if q['attention'] == 1 else 'need'} attention",
                                 "\n".join(stuck), f"{link}/queue", r.id, f"{_n(q['attention'], 'download')} {'needs' if q['attention'] == 1 else 'need'} attention"))
        for st in s.get("storage") or []:
            if st.get("total") and st.get("free") is not None:
                used = 100 * (1 - st["free"] / st["total"])
                if used >= DISK_USED_PCT:
                    out.append(Candidate(f"disk:{r.id}:{_h(st.get('path', ''))}", "warning", "storage",
                                         f"{r.name}: {st.get('path')} is {used:.0f}% full", f"{_gb(st['free'])} free", link, r.id,
                                         f"{st.get('path')} is {used:.0f}% full", {"label": st.get("path"), "total": st["total"], "free": st["free"], "used": used}))
        for f in s.get("failing") or []:
            out.append(Candidate(f"indexer:{r.id}:{_h(f.get('name', ''))}", "warning", "indexer",
                                 f"Indexer {f.get('name')} is failing", " ".join(x for x in (_why(f), f"Prowlarr tries it again at {_when(f.get('disabled_till'))}.") if x), f"{link}/indexers", r.id,
                                 data={"indexer": f.get("name")}))
        if r.type == "bazarr":
            missing = (s.get("missing_movies") or 0) + (s.get("missing_episodes") or 0)
            if missing:
                out.append(Candidate(f"subs:{r.id}", "info", "subtitles", f"{_n(missing, 'item')} missing subtitles",
                                     f"{s.get('missing_movies') or 0} movies, {s.get('missing_episodes') or 0} episodes", f"{link}/wanted", r.id))
            if s.get("providers_throttled"):
                out.append(Candidate(f"subsprov:{r.id}", "warning", "subtitles", f"{r.name}: {_n(s['providers_throttled'], 'subtitle provider')} throttled",
                                     "\n".join(f"{p.get('name')}: {_why(p) or p.get('status') or 'no reason given'}" for p in s.get("throttled") or []), link, r.id,
                                     f"{_n(s['providers_throttled'], 'subtitle provider')} throttled"))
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
            out.append(Candidate(f"qbit-err:{r.id}", "warning", "download", f"{r.name}: {_n(s['errored'], 'torrent')} errored",
                                 "\n".join(f"{p.get('name')}: {_why(p)}" for p in s.get("problems") or []), f"{link}/queue", r.id,
                                 f"{_n(s['errored'], 'torrent')} errored"))
        if r.type == "proxmox":
            if (s.get("mem_pct") or 0) >= HOST_RAM:
                out.append(Candidate(f"pve-ram:{r.id}", "warning", "proxmox", f"{s.get('node')} RAM at {s['mem_pct']:.0f}%", "", link, r.id))
            for st in s.get("storage") or []:
                if (st.get("used_pct") or 0) >= DISK_USED_PCT:
                    out.append(Candidate(f"pve-disk:{r.id}:{st['id']}", "warning", "storage",
                                         f"Storage {st['id']} is {st['used_pct']:.0f}% full", f"{_gb((st.get('total') or 0) - (st.get('used') or 0))} free", link, r.id,
                                         data={"label": st["id"], "total": st.get("total"), "free": (st.get("total") or 0) - (st.get("used") or 0), "used": st["used_pct"]}))
            for g in (s.get("guests") or {}).values():
                if g.get("status") == "running" and (g.get("mem_pct") or 0) >= GUEST_RAM:
                    out.append(Candidate(f"pve-guest-ram:{r.id}:{g['vmid']}", "warning", "proxmox",
                                         f"{g.get('type', 'guest').upper()} {g['vmid']} ({g.get('name')}) RAM at {g['mem_pct']:.0f}%", "", f"{link}/guests", r.id))

    # Dependency awareness
    arrs = by_type.get("sonarr", []) + by_type.get("radarr", [])
    prowlarrs = by_type.get("prowlarr", [])
    if prowlarrs and all(down(p) for p in prowlarrs):
        for a in arrs:
            if not down(a):
                out.append(Candidate(f"dep-prowlarr:{a.id}", "warning", "dependency", f"{a.name} can't search: Prowlarr offline",
                                     "New releases won't be found until Prowlarr is reachable.", f"/app/{prowlarrs[0].id}", a.id, "Can't search: Prowlarr is offline"))
    clients = by_type.get("qbittorrent", []) + by_type.get("sabnzbd", [])
    if clients and all(down(c) for c in clients):
        for a in arrs:
            if not down(a):
                out.append(Candidate(f"dep-dl:{a.id}", "warning", "dependency", f"{a.name} can't download: no download client reachable",
                                     ", ".join(c.name for c in clients) + " offline", f"/app/{clients[0].id}", a.id,
                                     "Can't download: no download client is reachable"))
    return out


def sync(candidates: list[Candidate], keep_integrations: set[int] | None = None) -> list[dict]:
    """Returns events for notifications: {"event": "opened"|"resolved", candidate fields}."""
    now = datetime.now(timezone.utc)
    events: list[dict] = []
    seen = {c.fingerprint: c for c in candidates}
    with SessionLocal() as db:
        open_rows = {a.fingerprint: a for a in db.query(Alert).filter(Alert.resolved_at.is_(None)).all()}
        for fp, c in seen.items():
            row = open_rows.get(fp) or db.query(Alert).filter(Alert.fingerprint == fp).first()
            if row is None:
                db.add(Alert(fingerprint=fp, integration_id=c.integration_id, severity=c.severity, category=c.category,
                             title=c.title, message=c.message, link=c.link, first_seen=now, last_seen=now))
                events.append(_event("opened", c))
                continue
            if row.resolved_at is not None:  # recurred: reopen as a fresh occurrence
                row.first_seen, row.resolved_at, row.acknowledged_at, row.snoozed_until = now, None, None, None
                events.append(_event("opened", c))
            row.severity, row.title, row.message, row.link, row.last_seen = c.severity, c.title, c.message, c.link, now
        for fp, row in open_rows.items():
            if fp in seen:
                continue
            # Resolve when the condition is gone, or the integration was removed/disabled.
            if keep_integrations and row.integration_id in keep_integrations:
                continue
            row.resolved_at = now
            events.append({"event": "resolved", "fingerprint": fp, "severity": row.severity, "category": row.category,
                           "title": row.title, "message": row.message, "link": row.link})
        db.query(Alert).filter(Alert.resolved_at.is_not(None), Alert.resolved_at < now - timedelta(days=HISTORY_DAYS)).delete()
        db.commit()
    return events


def _event(kind: str, c: Candidate) -> dict:
    return {"event": kind, "fingerprint": c.fingerprint, "severity": c.severity, "category": c.category,
            "title": c.title, "message": c.message, "link": c.link}


async def run_alerts() -> None:
    from .poller import poller
    with SessionLocal() as db:
        rows = db.query(Integration).filter(Integration.enabled.is_(True)).all()
    ready = {r.id for r in rows if (poller.cache.get(r.id) is not None)}
    if not ready and rows:
        return  # nothing evaluated yet; avoid resolving everything at startup
    # Integrations not yet checked keep their previous alerts untouched.
    pending = {r.id for r in rows} - ready
    with SessionLocal() as db:
        rules = load_rules(db)
        open_fps = {a.fingerprint for a in db.query(Alert.fingerprint).filter(Alert.resolved_at.is_(None)).all()}
    cands = evaluate([r for r in rows if r.id in ready], poller.cache, poller.summaries, rules)
    cands += trash_candidates()
    from .updates import candidates as update_candidates
    cands += update_candidates()
    cands += brain_candidates({r.id for r in rows})
    events = sync(apply_rules(cands, rules, open_fps), keep_integrations=pending)
    if events:
        from .notify import dispatch
        await dispatch(events)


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


def brain_candidates(enabled: set[int], now: datetime | None = None) -> list[Candidate]:
    """Actions of the Brain that failed in the last day, and lists that can't sync (D41, D43)."""
    from ..db import BrainAction
    from . import lists
    now = now or datetime.now(timezone.utc)
    out: list[Candidate] = []
    with SessionLocal() as db:
        failed = db.query(BrainAction).filter(BrainAction.status == "failed", BrainAction.created >= now - timedelta(days=1)).order_by(BrainAction.id.desc()).limit(50).all()
    failed = [a for a in failed if a.integration_id is None or a.integration_id in enabled]
    if failed:
        out.append(Candidate("brain-failed", "warning", "brain", f"The Brain couldn't finish {_n(len(failed), 'thing')}", f"{failed[0].title}: {failed[0].error}", "/brain/log", None))
    st = lists.state()
    for x in lists.load():
        s = st.get(x["id"]) or {}
        if lists.is_auto(x) and x.get("enabled") and s and not s.get("ok"):
            out.append(Candidate(f"brain-list:{x['id']}", "warning", "brain", f"List “{x['name']}” can't sync", s.get("error") or "", "/discover/lists", None))
    return out
