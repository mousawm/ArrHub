"""Lists (D43): a Trakt list, a watchlist, a TMDB list or a chart to follow.

An automatic list requests its titles by itself. Each title is handled once: if it's removed from Radarr/Sonarr later,
the list never brings it back. A manual list only shows its titles; nothing is requested until someone picks one.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from ..audit import audit
from ..db import Integration, ListItem, SessionLocal, utcnow
from . import catalog, sources
from .kv import kv_get, kv_put

log = logging.getLogger("arrhub.lists")
ITEMS_KEY, STATE_KEY = "lists:items", "lists:state"
MAX_LISTS = 40
FETCH_MAX = 500
PAGE = 48
BRAIN = SimpleNamespace(username="Brain")
TRAKT_LABELS = {"trending": "Trending on Trakt", "popular": "Popular on Trakt", "anticipated": "Most anticipated on Trakt", "watched": "Most watched this week on Trakt"}
_lock = asyncio.Lock()
syncing: set[str] = set()

_SLUG = r"([A-Za-z0-9_\-][A-Za-z0-9_.\-]*)"  # never starts with a dot, so ".." can't climb out of the path
LIST_URL = re.compile(rf"^(?:https?://)?(?:www\.|app\.)?trakt\.tv/(?:users/{_SLUG}/(?:lists/{_SLUG}|(watchlist|favorites))|lists/(?:official/)?{_SLUG})", re.I)
CHART_URL = re.compile(r"^(?:https?://)?(?:www\.|app\.)?trakt\.tv/(movies|shows)/(trending|popular|anticipated|watched)", re.I)
TMDB_URL = re.compile(r"^(?:https?://)?(?:www\.)?themoviedb\.org/list/(\d+)", re.I)


def parse(text: str) -> dict[str, str]:
    """Turn whatever was pasted into a source. Accepts Trakt and TMDB links and built-in chart ids."""
    text = text.strip()
    if text.startswith("tmdb-chart:") and text[11:] in catalog.CHART_LABELS:
        return {"kind": "tmdb_chart", "value": text[11:]}
    if text.startswith("trakt-chart:") and text[12:] in sources.TRAKT_CHARTS:
        return {"kind": "trakt_chart", "value": text[12:]}
    if m := TMDB_URL.match(text):
        return {"kind": "tmdb_list", "value": m[1]}
    if m := CHART_URL.match(text):
        return {"kind": "trakt_chart", "value": f"{m[1].lower()}_{m[2].lower()}"}
    if m := LIST_URL.match(text):
        user, slug, special, public = m.groups()
        if public:
            return {"kind": "trakt_list", "value": public}
        return {"kind": "trakt_list", "value": f"{user}/{slug}"} if slug else {"kind": f"trakt_{special.lower()}", "value": user}
    raise sources.SourceError("Paste a link to a Trakt list or watchlist, or a TMDB list (themoviedb.org/list/…)")


def needs(kind: str) -> str:
    return "trakt" if kind.startswith("trakt") else "tmdb_or_seerr" if kind == "tmdb_chart" else "tmdb"


async def fetch(rows: list[Integration], src: dict[str, str], limit: int = FETCH_MAX) -> dict[str, Any]:
    """Name and titles of a source, in its own order."""
    kind, value = src["kind"], src["value"]
    if kind == "tmdb_list":
        name, items = await sources.tmdb_list(value, limit)
        return {"name": name or f"TMDB list {value}", "items": items}
    if kind == "tmdb_chart":
        items = []
        for page in (1, 2, 3):
            data = await catalog.chart(rows, value, page)
            items += data["items"]
            if page >= data["pages"]:
                break
        return {"name": catalog.CHART_LABELS[value], "items": items[:limit]}
    if kind == "trakt_chart":
        group, what = value.split("_", 1)
        items = await sources.trakt(sources.TRAKT_CHARTS[value], min(limit, 100), "movie" if group == "movies" else "series")
        return {"name": f"{TRAKT_LABELS[what]} ({group})", "items": items}
    if kind in ("trakt_watchlist", "trakt_favorites"):
        items = await sources.trakt(f"/users/{value}/{kind[6:]}", limit)
        return {"name": f"{value}'s {kind[6:]}", "items": items}
    if kind == "trakt_list":
        user, _, slug = value.rpartition("/")
        base = f"/users/{user}/lists/{slug}" if user else f"/lists/{slug}"
        return {"name": slug.replace("-", " ").capitalize(), "items": await sources.trakt(f"{base}/items", limit)}
    raise sources.SourceError("Unknown list type")


# ---- storage ------------------------------------------------------------------------------------
def load() -> list[dict[str, Any]]:
    with SessionLocal() as db:
        return kv_get(db, ITEMS_KEY).get("items") or []


def _save(items: list[dict[str, Any]]) -> None:
    with SessionLocal() as db:
        kv_put(db, ITEMS_KEY, {"items": items})


def state() -> dict[str, Any]:
    with SessionLocal() as db:
        return kv_get(db, STATE_KEY)


def _set_state(lid: str, value: dict[str, Any] | None) -> None:
    with SessionLocal() as db:
        cur = kv_get(db, STATE_KEY)
        cur.pop(lid, None)
        kv_put(db, STATE_KEY, {**cur, **({lid: value} if value else {})})


def create(value: dict[str, Any]) -> dict[str, Any]:
    items = load()
    if len(items) >= MAX_LISTS:
        raise sources.SourceError(f"ArrHub keeps up to {MAX_LISTS} lists")
    if any(x["kind"] == value["kind"] and x["value"] == value["value"] for x in items):
        raise sources.SourceError("You already follow this list")
    row = {"id": secrets.token_hex(4), **value}
    _save([*items, row])
    return row


def update(lid: str, value: dict[str, Any]) -> dict[str, Any] | None:
    items = load()
    row = next((x for x in items if x["id"] == lid), None)
    if not row:
        return None
    row |= value
    _save(items)
    return row


def delete(lid: str) -> dict[str, Any] | None:
    items = load()
    row = next((x for x in items if x["id"] == lid), None)
    if row:
        _save([x for x in items if x["id"] != lid])
        _set_state(lid, None)
        with SessionLocal() as db:
            db.query(ListItem).filter(ListItem.list_id == lid).delete()
            db.commit()
    return row


def is_auto(cfg: dict[str, Any]) -> bool:
    return cfg.get("mode") != "manual"  # lists from before there was a choice have no mode


# ---- deciding ---------------------------------------------------------------------------------------
def key_of(t: dict[str, Any]) -> str | None:
    return f"{t['type']}:{t['tmdb']}" if t.get("tmdb") else f"{t['type']}:tvdb{t['tvdb']}" if t.get("tvdb") else None


def why_not(t: dict[str, Any], cfg: dict[str, Any]) -> str | None:
    """Why the list's own filters leave a title out."""
    if cfg.get("media") in ("movie", "series") and t["type"] != cfg["media"]:
        return "Shows are left out" if cfg["media"] == "movie" else "Movies are left out"
    if cfg.get("min_rating") and (t.get("rating") or 0) < cfg["min_rating"]:
        return f"Rated {t['rating']}" if t.get("rating") else "Not rated yet"
    if cfg.get("min_year") and (t.get("year") or 0) < cfg["min_year"]:
        return f"From {t['year']}" if t.get("year") else "Year unknown"
    return None if key_of(t) else "No TMDB or TVDB id"


async def plan(rows: list[Integration], src: dict[str, str], cfg: dict[str, Any], lid: str | None = None) -> dict[str, Any]:
    """What a sync would do with every title, in list order. `next` marks the ones requested by the very next sync."""
    data = await fetch(rows, src)
    items, errors = await catalog.annotate(data["items"], rows)
    with SessionLocal() as db:
        seen = {k: (s, own) for k, s, own in db.query(ListItem.key, ListItem.state, ListItem.list_id).filter(ListItem.state != "failed").all()}
    left = cfg.get("limit") or 10
    out, dupes = [], set()
    for t in items:
        k = key_of(t)
        if k and k in dupes:
            continue
        dupes.add(k)
        skip = why_not(t, cfg)
        if t["status"]:
            verdict, note = "have", None
        elif skip:
            verdict, note = "skip", skip
        elif k in seen:
            verdict, note = "handled", "Removed after an earlier sync, so it stays away"
        elif left > 0:
            verdict, note, left = "next", None, left - 1
        else:
            verdict, note = "later", "On a later sync"
        out.append({**t, "key": k, "verdict": verdict, "note": note})
    counts = {v: sum(1 for x in out if x["verdict"] == v) for v in ("next", "later", "have", "handled", "skip")}
    return {"name": data["name"], "items": out, "counts": counts, "errors": errors}


async def titles(rows: list[Integration], cfg: dict[str, Any], page: int = 1) -> dict[str, Any]:
    """The list's own titles a page at a time, in list order, with what you already have marked."""
    data = await fetch(rows, {"kind": cfg["kind"], "value": cfg["value"]})
    by_key: dict[str | None, dict[str, Any]] = {}
    for t in data["items"]:
        if not why_not(t, cfg):
            by_key.setdefault(key_of(t), t)
    found = list(by_key.values())
    items, errors = await catalog.annotate(found[(page - 1) * PAGE:page * PAGE], rows)
    return {"items": await catalog.fill_posters(rows, items, PAGE), "page": page, "pages": max(1, -(-len(found) // PAGE)), "total": len(found), "errors": errors}


def _auto_list(lid: str) -> dict[str, Any]:
    cfg = next((x for x in load() if x["id"] == lid), None)
    if not cfg:
        raise sources.SourceError("That list no longer exists")
    if not is_auto(cfg):
        raise sources.SourceError("You pick the titles on this list yourself, so it doesn't sync")
    return cfg


async def sync(lid: str) -> dict[str, Any]:
    _auto_list(lid)
    if lid in syncing:
        raise sources.SourceError("This list is already syncing")
    syncing.add(lid)
    try:
        async with _lock:  # one list at a time, so two lists can't request the same title twice
            return await _sync(_auto_list(lid))  # read again: it may have changed while it waited its turn
    finally:
        syncing.discard(lid)


async def _sync(cfg: dict[str, Any]) -> dict[str, Any]:
    lid = cfg["id"]
    with SessionLocal() as db:
        rows = db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()
    result: dict[str, Any] = {"at": utcnow().isoformat(timespec="seconds"), "ok": True, "error": None, "requested": [], "failed": []}
    try:
        p = await plan(rows, {"kind": cfg["kind"], "value": cfg["value"]}, cfg, lid)
        arr_down = [e["name"] for e in p["errors"]]
        if arr_down:  # without every library there's no telling what is already there
            raise sources.SourceError(f"{', '.join(arr_down)} didn't answer, so ArrHub can't tell what you already have. It will try again.")
        for t in p["items"]:
            if t["verdict"] == "have":
                _remember(lid, t, "exists")
            if t["verdict"] != "next":
                continue
            now = next((x for x in load() if x["id"] == lid), None)
            if not now or not is_auto(now) or (cfg.get("enabled") and not now.get("enabled")):
                break  # removed, paused or switched to picking by hand since this sync began
            try:
                r = await catalog.request_title(rows, t)
                _remember(lid, t, "requested", r["message"])
                result["requested"].append(t["title"])
            except catalog.RequestError as e:
                _remember(lid, t, "failed", str(e))
                result["failed"].append({"title": t["title"], "error": str(e)})
                if len(result["failed"]) >= 3 and not result["requested"]:
                    raise sources.SourceError(f"Requests are failing: {e}") from e
        result["counts"] = p["counts"]
    except (sources.SourceError, TimeoutError) as e:
        result |= {"ok": False, "error": str(e) or "Timed out"}
    except Exception as e:  # noqa: BLE001 - a broken list must not stop the others
        log.exception("List sync failed")
        result |= {"ok": False, "error": getattr(e, "message", None) or e.__class__.__name__}
    if any(x["id"] == lid for x in load()):
        _set_state(lid, result)
    if result["requested"] or result["failed"]:
        with SessionLocal() as db:
            audit(db, None, BRAIN, "list.sync", cfg["name"], {"requested": result["requested"], "failed": len(result["failed"])})  # type: ignore[arg-type]
        from .brain.log import record
        n = len(result["requested"])
        if n:
            record("lists", f"list:{lid}:{result['at']}", f"Requested {n} title{'s' if n != 1 else ''} from {cfg['name']}", "New on the list and not in your library",
                   "Added to your library apps", {"details": result["requested"]})
    return result


def _remember(lid: str, t: dict[str, Any], st: str, detail: str = "") -> None:
    if not t.get("key"):
        return
    with SessionLocal() as db:
        row = db.query(ListItem).filter(ListItem.list_id == lid, ListItem.key == t["key"]).first()
        if not row:
            row = ListItem(list_id=lid, key=t["key"])
            db.add(row)
        elif row.state == "requested" and st == "exists":
            return
        row.title, row.year, row.state, row.detail, row.ts = t["title"][:255], t.get("year"), st, detail[:500], utcnow()
        db.commit()


def due(now: datetime | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    st = state()
    out = []
    for x in load():
        last = (st.get(x["id"]) or {}).get("at")
        wait = timedelta(hours=x.get("every_hours") or 12) if (st.get(x["id"]) or {}).get("ok", True) else timedelta(hours=1)
        if is_auto(x) and x.get("enabled") and (not last or now - datetime.fromisoformat(last) >= wait):
            out.append(x["id"])
    return out


async def sync_due() -> None:
    for lid in due():
        try:
            await sync(lid)
        except sources.SourceError:
            pass
