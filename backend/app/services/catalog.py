"""Discover (D42): what to watch, whether you already have it, and getting it.

Titles come from TMDB when a key is set, otherwise from Seerr (which has its own TMDB access), otherwise search still
works through Radarr's and Sonarr's own lookup. Requests go to Seerr when there is one, otherwise straight to Radarr/Sonarr.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urlparse

from ..connectors.base import ConnectorError, ref
from ..db import Integration, SessionLocal
from . import sources
from .crossapp import QUEUE_STATE, _connector, _importing, _run, _usable, app_ref, gather, image_url
from .kv import kv_get, kv_put
from .poller import poller

SETTINGS_KEY = "discover:settings"
CHART_LABELS = {"trending": "Trending this week", "movies_popular": "Popular movies", "shows_popular": "Popular shows", "movies_upcoming": "Coming to cinemas",
                "shows_upcoming": "Airing now", "movies_top": "Top rated movies", "shows_top": "Top rated shows"}
DEFAULTS: dict[str, Any] = {
    "via": "auto",  # auto | seerr | direct
    "movie": {"app": None, "profile_id": None, "root": None, "availability": "released"},
    "series": {"app": None, "profile_id": None, "root": None, "monitor": "all"},
}


class RequestError(Exception):
    pass


def settings() -> dict[str, Any]:
    with SessionLocal() as db:
        v = kv_get(db, SETTINGS_KEY)
    return {"via": v.get("via") or "auto", "movie": {**DEFAULTS["movie"], **(v.get("movie") or {})}, "series": {**DEFAULTS["series"], **(v.get("series") or {})}}


def save_settings(value: dict[str, Any]) -> None:
    with SessionLocal() as db:
        kv_put(db, SETTINGS_KEY, value)


def _writable(r: Integration) -> bool:
    return not (r.options or {}).get("read_only")


def _seerr(rows: list[Integration]) -> Integration | None:
    return next((r for r in rows if r.type == "seerr" and _usable(r, "discover")), None)


def provider(rows: list[Integration]) -> str | None:
    return "tmdb" if sources.keys().get("tmdb") else "seerr" if _seerr(rows) else None


def targets(rows: list[Integration]) -> dict[str, Any]:
    """Where a request for a movie / a show would go right now, or why it can't."""
    cfg = settings()
    out: dict[str, Any] = {}
    seerr = next((r for r in rows if r.type == "seerr"), None)
    for kind, typ, name in (("movie", "radarr", "Radarr"), ("series", "sonarr", "Sonarr")):
        arrs = [r for r in rows if r.type == typ]
        if cfg["via"] == "seerr" or (cfg["via"] == "auto" and seerr and _writable(seerr)):
            ok = bool(seerr and _writable(seerr))
            out[kind] = {"via": "seerr", "app": app_ref(seerr) if seerr else None,
                         "problem": None if ok else "Add Seerr, or let requests go straight to Radarr and Sonarr" if not seerr else f"{seerr.name} is read-only"}
            continue
        arr = next((r for r in arrs if r.id == cfg[kind]["app"]), None) or (arrs[0] if arrs else None)
        out[kind] = {"via": "direct", "app": app_ref(arr) if arr else None,
                     "problem": f"Add {name} to request {'movies' if kind == 'movie' else 'shows'}" if not arr else None if _writable(arr) else f"{arr.name} is read-only"}
    return out


# ---- what you already have ---------------------------------------------------------------------------
async def library_index(rows: list[Integration]) -> dict[str, Any]:
    """tmdb/tvdb id → where the title is and how far along, across every Radarr, Sonarr and Seerr."""
    arrs = [r for r in rows if r.type in ("radarr", "sonarr") and _usable(r, "library")]

    async def load(c) -> tuple[list[dict], list[dict]]:
        lib = await c.library()
        try:
            q = await c.memoized("queue:brief", 20, c.queue)
        except ConnectorError:
            q = {"items": []}
        return lib, q["items"]
    seerrs = [r for r in rows if r.type == "seerr" and _usable(r, "pending")]
    (ok, errors), (pend, _) = await asyncio.gather(gather(arrs, load), gather(seerrs, lambda c: c.pending()))
    index: dict[tuple, dict] = {}
    for row, (lib, queue) in ok:
        kind = "movie" if row.type == "radarr" else "series"
        dl: dict[int, list[dict]] = {}
        for q in queue:
            if q.get("media_id"):
                dl.setdefault(q["media_id"], []).append(q)
        for x in lib:
            missing = x.get("missing") or 0
            if x["id"] in dl:
                state = "downloading"
            elif kind == "movie":
                state = "available" if x.get("has_file") else "wanted" if x.get("monitored") else "unmonitored"
            else:
                state = "partial" if x.get("has_file") and missing else "available" if x.get("has_file") else "wanted" if x.get("monitored") else "unmonitored"
            mine = dl.get(x["id"]) or []
            entry = {"state": state, "app": app_ref(row), "item_id": x["id"], "progress": round(sum(q.get("progress") or 0 for q in mine) / len(mine)) if mine else None,
                     "importing": bool(mine) and all(_importing(q) for q in mine), "waiting": bool(mine) and all((q.get("status") or "").lower() in QUEUE_STATE for q in mine),
                     "have": x.get("have"), "want": x.get("want")}
            for idk in ("tmdb", "tvdb"):
                if x.get(f"{idk}_id"):
                    old = index.get((kind, idk, x[f"{idk}_id"]))
                    if not old or RANK[state] > RANK[old["state"]]:
                        index[(kind, idk, x[f"{idk}_id"])] = entry
            if kind == "series" and x.get("title") and not x.get("tmdb_id"):  # older Sonarr: no TMDB id to match on
                index.setdefault((kind, "name", _norm(x["title"]), x.get("year")), entry)
    for row, reqs in pend:
        for r in reqs:
            index.setdefault(("movie" if r["type"] == "movie" else "series", "tmdb", r["tmdb"]),
                             {"state": "pending", "app": app_ref(row), "item_id": None, "progress": None})
    return {"index": index, "errors": errors}


RANK = {"unmonitored": 0, "pending": 1, "wanted": 2, "partial": 3, "downloading": 4, "available": 5}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def status_of(t: dict[str, Any], index: dict) -> dict[str, Any] | None:
    for idk in ("tmdb", "tvdb"):
        if t.get(idk) and (hit := index.get((t["type"], idk, t[idk]))):
            return hit
    return index.get((t["type"], "name", _norm(t["title"]), t.get("year"))) if t["type"] == "series" else None


async def annotate(items: list[dict[str, Any]], rows: list[Integration]) -> tuple[list[dict[str, Any]], list[dict]]:
    lib = await library_index(rows)
    return [{**t, "status": status_of(t, lib["index"])} for t in items], lib["errors"]


# ---- browsing ------------------------------------------------------------------------------------------
async def chart(rows: list[Integration], name: str, page: int = 1, genre: int | None = None) -> dict[str, Any]:
    src = provider(rows)
    if src == "tmdb":
        return await sources.tmdb_chart(name, page, genre)
    if src == "seerr":
        data = await _run(_seerr(rows), lambda c: c.discover(name, page, genre), timeout=15)
        kind = "movie" if name.startswith("movies") else "tv" if name.startswith("shows") else None
        return {"items": [t for t in (sources.from_tmdb(r, kind) for r in (data or {}).get("results") or []) if t], "page": page, "pages": min(data.get("totalPages") or 1, 500)}
    raise sources.SourceError("Add a free TMDB key or connect Seerr to browse")


def charts(rows: list[Integration]) -> list[dict[str, str]]:
    src = provider(rows)
    from ..connectors.seerr import SeerrConnector
    names = list(sources.TMDB_CHARTS) if src == "tmdb" else list(SeerrConnector.DISCOVER) if src == "seerr" else []
    return [{"id": n, "label": CHART_LABELS[n]} for n in names]


async def search(rows: list[Integration], q: str, page: int = 1) -> dict[str, Any]:
    src = provider(rows)
    if src == "tmdb":
        data = await sources.tmdb("/search/multi", ttl=600, query=q, page=page, include_adult="false")
        return {"items": [t for t in (sources.from_tmdb(r) for r in data.get("results") or []) if t], "page": page, "pages": data.get("total_pages") or 1, "source": src}
    if src == "seerr":
        data = await _run(_seerr(rows), lambda c: c.search_titles(q, page), timeout=15)
        return {"items": [t for t in (sources.from_tmdb(r) for r in (data or {}).get("results") or []) if t], "page": page, "pages": data.get("totalPages") or 1, "source": src}
    arrs = {r.type: r for r in reversed(rows) if r.type in ("radarr", "sonarr") and _usable(r, "lookup")}
    if not arrs:
        raise sources.SourceError("Add Radarr, Sonarr or Seerr, or a TMDB key, to search")
    ok, errors = await gather(list(arrs.values()), lambda c: c.lookup(q), timeout=20)
    if errors and not ok:
        raise sources.SourceError("; ".join(f"{e['name']}: {e['message']}" for e in errors))
    lists = [[from_arr(x, row.type) for x in found[:20]] for row, found in ok]
    # Interleave so the best movie and the best show both land at the top.
    merged = [x for i in range(max(map(len, lists), default=0)) for li in lists for x in li[i:i + 1]]
    return {"items": merged, "page": 1, "pages": 1, "source": "arr"}


def _arr_image(x: dict, kind: str) -> str | None:
    img = next((i for i in x.get("images") or [] if i.get("coverType") == kind), {})
    u = urlparse(img.get("remoteUrl") or (x.get("remotePoster") if kind == "poster" else "") or "")
    if u.hostname == "image.tmdb.org":
        return sources.image("/" + u.path.rsplit("/", 1)[-1], "w342" if kind == "poster" else "w780")
    if u.hostname and u.hostname.endswith("thetvdb.com") and TVDB_PATH.match(u.path):
        return f"/api/discover/image?path={u.path}"
    return None


TVDB_PATH = re.compile(r"^/banners/[A-Za-z0-9_\-/]+\.(jpg|jpeg|png)$")
TMDB_PATH = re.compile(r"^/t/p/w(92|154|185|300|342|500|780|1280)/[A-Za-z0-9_\-]+\.(jpg|png)$")


def from_arr(x: dict, app_type: str) -> dict[str, Any]:
    r = x.get("ratings") or {}
    return sources.title("movie" if app_type == "radarr" else "series", x.get("title"), tmdb=x.get("tmdbId") or None, tvdb=x.get("tvdbId") or None, imdb=x.get("imdbId"),
                         year=x.get("year"), date=(x.get("inCinemas") or x.get("firstAired") or "")[:10], overview=x.get("overview"),
                         rating=r.get("value") or (r.get("tmdb") or {}).get("value"), poster=_arr_image(x, "poster"), backdrop=_arr_image(x, "fanart"), genres=x.get("genres"))


async def detail(rows: list[Integration], kind: str, tmdb: int | None, tvdb: int | None = None) -> dict[str, Any]:
    src = provider(rows)
    similar: list[dict] = []
    path = "movie" if kind == "movie" else "tv"
    if src == "tmdb" and tmdb:
        raw = await sources.tmdb(f"/{path}/{tmdb}", ttl=3600, append_to_response="external_ids,credits,videos,recommendations")
        out = sources.details(raw, kind)
        similar = [t for t in (sources.from_tmdb(r, path) for r in (raw.get("recommendations") or {}).get("results") or []) if t]
    elif src == "seerr" and tmdb:
        row = _seerr(rows)

        async def both(c) -> tuple[dict, dict | None]:
            r = await c.soft(raw=c.title(kind, tmdb), similar=c.similar_titles(kind, tmdb))
            if r["raw"] is None:
                raise ConnectorError("bad_response", (c.partial_errors or ["No details"])[0])
            return r["raw"], r["similar"]
        raw, sim = await _run(row, both, timeout=15)
        out = sources.details(raw, kind)
        similar = [t for t in (sources.from_tmdb(r, path) for r in (sim or {}).get("results") or []) if t]
    else:
        row = next((r for r in rows if r.type == ("radarr" if kind == "movie" else "sonarr") and _usable(r, "lookup")), None)
        if not row:
            raise sources.SourceError("Nothing here can look this title up")
        raw = await _run(row, lambda c: c._lookup_one(tmdb, tvdb, None, None), timeout=20)
        out = from_arr(raw, row.type) | {
            "tagline": None, "runtime": raw.get("runtime") or None, "release_status": raw.get("status"), "cast": [], "networks": [n for n in [raw.get("studio") or raw.get("network")] if n],
            "trailer": f"https://www.youtube.com/watch?v={raw['youTubeTrailerId']}" if re.fullmatch(r"[\w-]{6,20}", raw.get("youTubeTrailerId") or "") else None,
            "seasons": [{"season": s.get("seasonNumber"), "episodes": (s.get("statistics") or {}).get("totalEpisodeCount"), "name": None, "date": None}
                        for s in raw.get("seasons") or [] if (s.get("seasonNumber") or 0) > 0]}
    marked, errors = await annotate([out, *similar[:12]], rows)
    out = marked[0]
    out["similar"] = marked[1:]
    out["timeline"] = ref(kind, out["title"], out.get("tmdb"), out.get("tvdb"), out.get("imdb"), out.get("year"))
    return out | {"errors": errors}


async def fill_posters(rows: list[Integration], items: list[dict[str, Any]], limit: int = 60) -> list[dict[str, Any]]:
    """Trakt has no posters: borrow them from TMDB or Seerr. Best effort."""
    src, seerr = provider(rows), _seerr(rows)
    sem = asyncio.Semaphore(6)
    conn = _connector(seerr) if src == "seerr" and seerr else None

    async def one(t: dict) -> dict:
        if t.get("poster") or not t.get("tmdb") or not src:
            return t
        kind = "movie" if t["type"] == "movie" else "tv"
        async with sem:
            try:
                raw = await sources.tmdb(f"/{kind}/{t['tmdb']}", ttl=86400) if src == "tmdb" else await conn.title(kind, t["tmdb"])
            except (sources.SourceError, ConnectorError):
                return t
        full = sources.from_tmdb(raw, kind) or {}
        return {**t, "poster": full.get("poster"), "backdrop": t.get("backdrop") or full.get("backdrop")}
    try:
        return list(await asyncio.gather(*(one(t) for t in items[:limit]))) + items[limit:]
    finally:
        if conn:
            await conn.aclose()


# ---- requesting ------------------------------------------------------------------------------------------
async def choices(rows: list[Integration]) -> dict[str, Any]:
    arrs = [r for r in rows if r.type in ("radarr", "sonarr") and _usable(r, "add_choices")]
    ok, errors = await gather(arrs, lambda c: c.add_choices(), timeout=12)
    return {"apps": [{**app_ref(r), "kind": "movie" if r.type == "radarr" else "series", **v} for r, v in ok], "errors": errors}


async def request_title(rows: list[Integration], t: dict[str, Any], seasons: list[int] | None = None, override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Ask for one title. `t` needs type, title and a tmdb (or, for shows, tvdb) id. Raises RequestError with a readable reason."""
    kind = t["type"]
    override = override or {}
    cfg = {**settings()[kind], **{k: v for k, v in override.items() if v is not None}}
    target = targets(rows)[kind]
    if override.get("app"):  # a specific Radarr/Sonarr was picked
        row = next((r for r in rows if r.id == override["app"] and r.type == ("radarr" if kind == "movie" else "sonarr")), None)
        if not row:
            raise RequestError("That app isn't available")
        target = {"via": "direct", "app": app_ref(row), "problem": None if _writable(row) else f"{row.name} is read-only"}
    if target["problem"]:
        raise RequestError(target["problem"])
    row = next(r for r in rows if r.id == target["app"]["id"])
    try:
        if target["via"] == "seerr":
            if not t.get("tmdb"):
                raise RequestError("Seerr needs a TMDB id, and this title has none")
            res = await _run(row, lambda c: c.create_request(kind, t["tmdb"], seasons), timeout=20)
            waiting = res["status"] == "pending"
            out = {"via": "seerr", "app": app_ref(row), "state": "pending" if waiting else "requested",
                   "message": f"Waiting for approval in {row.name}" if waiting else f"Requested in {row.name}"}
        else:
            tvdb = t.get("tvdb")
            if kind == "series" and not tvdb and t.get("tmdb") and sources.keys().get("tmdb"):
                try:
                    tvdb = (await sources.tmdb(f"/tv/{t['tmdb']}/external_ids", ttl=86400)).get("tvdb_id")
                except sources.SourceError:
                    pass  # Sonarr can still find it by TMDB id or name
            opts = {"monitor": cfg.get("monitor") or "all"} if kind == "series" else {"availability": cfg.get("availability") or "released"}
            res = await _run(row, lambda c: c.add_title(tmdb=t.get("tmdb"), tvdb=tvdb, title=t.get("title"), year=t.get("year"), profile_id=cfg.get("profile_id"),
                                                       root=cfg.get("root"), seasons=seasons, **opts), timeout=30)
            out = {"via": "direct", "app": app_ref(row), "state": "requested", "item_id": res["id"],
                   "message": f"Added to {row.name}" + (f" in {res['profile']}" if res.get("profile") else "") + ", searching now"}
    except ConnectorError as e:
        raise RequestError(f"{row.name}: {e.message}") from e
    except (asyncio.TimeoutError, TimeoutError) as e:
        raise RequestError(f"{row.name} took too long to answer. Check there before trying again.") from e
    poller.poke(row.id)
    from .crossapp import clear_activity_cache
    clear_activity_cache()
    return out


__all__ = ["RequestError", "annotate", "chart", "charts", "choices", "detail", "image_url", "request_title", "search", "settings", "targets"]
