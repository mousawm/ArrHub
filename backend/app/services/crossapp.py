"""Cross-app features: Media Timeline, global search and the merged activity feed.

Every call goes through each integration's HTTP API (via its connector). Integrations
that are disabled, offline or lack an operation are skipped; per-app failures are
reported in `errors` instead of failing the whole response.
"""
from __future__ import annotations

import asyncio
import time
from collections import Counter
from urllib.parse import quote
from typing import Any, Awaitable, Callable

from ..connectors import BaseConnector, get_connector_class
from ..connectors.base import ConnectorError, how_far_text, ref
from ..db import Integration
from ..reasons import explain_all, reason, short
from .integrations import connection_config
from .poller import poller

SEARCH_BUDGET_S = 6.0
APP_TIMEOUT_S = 8.0
ACTIVITY_TTL_S = 30.0
ACTIVITY_PER_APP = 8  # keep one chatty app from drowning the feed
ACTIVITY_PER_DOWNLOADER = 3  # finished downloads mostly repeat the *arr "imported" events
_activity_cache: dict[str, tuple[float, Any]] = {}


def _connector(row: Integration) -> BaseConnector:
    return get_connector_class(row.type)(connection_config(row), memo=poller.memo.setdefault(row.id, {}))


def _usable(row: Integration, op: str) -> bool:
    return row.enabled and callable(getattr(get_connector_class(row.type), op, None)) and poller.snapshot(row).state != "offline"


def app_ref(row: Integration) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "type": row.type}


def web_base(row: Integration) -> str:
    return connection_config(row).base_url.rstrip("/")


def link(row: Integration, path: str | None = None, external: str | None = None) -> dict[str, str | None]:
    """ArrHub route for `path` (relative to the app's tab) and absolute URL for `external` (app web UI)."""
    return {"href": f"/app/{row.id}/{path}" if path else None, "external": f"{web_base(row)}{external}" if external else None}


async def _run(row: Integration, fn: Callable[[BaseConnector], Awaitable[Any]], timeout: float = APP_TIMEOUT_S) -> Any:
    c = _connector(row)
    try:
        return await asyncio.wait_for(fn(c), timeout)
    finally:
        await c.aclose()


async def gather(rows: list[Integration], fn: Callable[[BaseConnector], Awaitable[Any]], timeout: float = APP_TIMEOUT_S
                 ) -> tuple[list[tuple[Integration, Any]], list[dict]]:
    """Run fn against each row concurrently; return successes and readable errors."""
    results = await asyncio.gather(*(_run(r, fn, timeout) for r in rows), return_exceptions=True)
    ok, errors = [], []
    for row, res in zip(rows, results):
        if isinstance(res, BaseException):
            msg = res.message if isinstance(res, ConnectorError) else ("Timed out" if isinstance(res, (asyncio.TimeoutError, TimeoutError)) else "Unexpected error")
            errors.append({**app_ref(row), "message": msg, "reasons": explain_all([msg], row.name)})
        else:
            ok.append((row, res))
    return ok, errors


def image_url(row: Integration, image: str | None) -> str | None:
    return f"/api/integrations/{row.id}/image?path={image}" if image else None


# ---- search ------------------------------------------------------------------
async def search(rows: list[Integration], q: str) -> dict[str, Any]:
    rows = [r for r in rows if _usable(r, "search")]
    ok, errors = await gather(rows, lambda c: c.search(q), timeout=SEARCH_BUDGET_S)
    groups = []
    for row, items in ok:
        if not items:
            continue
        groups.append({"app": app_ref(row), "items": [{"title": i.get("title"), "subtitle": i.get("subtitle"),
                                                        "image": image_url(row, i.get("image")), "timeline": i.get("timeline"),
                                                        **link(row, i.get("path"), i.get("external"))} for i in items]})
    order = {r.id: n for n, r in enumerate(rows)}
    groups.sort(key=lambda g: order.get(g["app"]["id"], 0))
    return {"q": q, "groups": groups, "errors": errors}


# ---- activity -----------------------------------------------------------------
async def activity(rows: list[Integration], limit: int = 50) -> dict[str, Any]:
    rows = [r for r in rows if _usable(r, "activity")]
    key = ",".join(str(r.id) for r in rows) + f":{limit}"
    hit = _activity_cache.get(key)
    if hit and time.monotonic() - hit[0] < ACTIVITY_TTL_S:
        return hit[1]
    ok, errors = await gather(rows, lambda c: c.activity(25))
    events = []
    for row, evs in ok:
        evs = _upgrades(evs or [])
        for e in sorted((e for e in evs if e.get("ts") and e.get("kind") != "ignored"), key=lambda e: e["ts"], reverse=True)[:ACTIVITY_PER_DOWNLOADER if row.type in ("qbittorrent", "sabnzbd") else ACTIVITY_PER_APP]:
            why = short(e.get("reasons")) if e["kind"] in ("failed", "declined") else ""
            events.append({**{k: e.get(k) for k in ("ts", "kind", "title", "detail", "timeline")}, "detail": why or e.get("detail"), "app": app_ref(row),
                           **link(row, e.get("path"), e.get("external"))})
    events.sort(key=lambda e: e["ts"], reverse=True)
    out = {"events": events[:limit], "errors": errors}
    _activity_cache[key] = (time.monotonic(), out)
    return out


def _upgrades(evs: list[dict]) -> list[dict]:
    """Sonarr/Radarr log an upgrade twice: the old file is deleted, and once the new one is copied it's imported. That's one thing."""
    out: list[dict] = []
    removed: dict[Any, dict] = {}  # episode or movie -> its old file's removal, until the new file is in
    for e in sorted(evs, key=lambda e: (e.get("ts") or "", e.get("kind") != "deleted")):
        unit = e.get("episode_id") or e.get("media_id")
        if unit and e.get("kind") == "deleted" and e.get("upgrade"):
            old = f"{e['quality']} file" if e.get("quality") else "old file"
            e = removed[unit] = {**e, "kind": "replacing", "detail": f"The {old}, to make room for an upgrade"}
        elif unit and e.get("kind") == "imported" and unit in removed:
            was = removed.pop(unit)
            if _together(was["ts"], e["ts"]):
                out.remove(was)
                e = {**e, "kind": "upgraded", "detail": _swapped(was.get("quality"), e.get("detail") or "")}
        out.append(e)
    return out


def _swapped(old: str | None, new: str) -> str:
    """The file that was there and the one that took its place. `new` starts with its quality."""
    return f"{old} → {new}" if old and new else " · ".join(b for b in (f"Replaced the {old + ' ' if old else 'old '}file", new) if b)


def clear_activity_cache() -> None:
    _activity_cache.clear()
    _journey_cache.clear()


# ---- media timeline ------------------------------------------------------------
STEP_ORDER = ["requested", "grabbed", "downloading", "imported", "subtitles", "translated", "available"]


def _step(key: str, state: str, title: str, detail: str = "", ts: str | None = None, app: dict | None = None,
          href: str | None = None, external: str | None = None, extra: dict | None = None) -> dict[str, Any]:
    return {"key": key, "state": state, "title": title, "detail": detail, "ts": ts, "app": app, "href": href,
            "external": external, **(extra or {})}


async def timeline(rows: list[Integration], r: dict[str, Any]) -> dict[str, Any]:
    """Build the life of one movie/series across every configured app.

    Step states: done | active | waiting | failed | pending | unknown (app offline/error).
    "active" means the app is working on this title right now (searching, downloading, importing,
    translating). "waiting" means something is still outstanding but nothing is running for it.
    Apps that are not configured contribute no step at all.
    """
    kind = r["type"]
    arr_type = "radarr" if kind == "movie" else "sonarr"
    by_type: dict[str, list[Integration]] = {}
    for row in rows:
        by_type.setdefault(row.type, []).append(row)
    errors: list[dict] = []
    meta: dict[str, Any] = {"title": r.get("title"), "year": r.get("year"), "type": kind, "poster": None, "links": []}
    steps: list[dict] = []
    events: list[dict] = []

    # 1) Seerr: request(s) + canonical metadata
    seerr_rows = [x for x in by_type.get("seerr", []) if _usable(x, "media_detail")]
    if seerr_rows and r.get("tmdb"):
        ok, errs = await gather(seerr_rows, lambda c: c.media_detail(kind, r["tmdb"]))
        errors += errs
        found = False
        for row, d in ok:
            if not d:
                continue
            found = True
            meta["title"] = meta["title"] or d["title"]
            meta["year"] = meta["year"] or d["year"]
            meta["overview"] = d.get("overview")
            if d.get("poster") and not meta["poster"]:
                meta["poster"] = image_url(row, d["poster"])
            r["imdb"] = r.get("imdb") or d.get("imdb")
            if kind == "series" and not r.get("tvdb"):
                r["tvdb"] = d.get("tvdb")
            meta["links"].append({"app": app_ref(row), **link(row, "requests", d["external"])})
            for q, earlier in _standing_requests(d["requests"], kind):
                state = {"declined": "failed", "failed": "failed", "pending": "waiting"}.get(q["status"], "done")
                steps.append(_step("requested", state, f"Requested{' (4K)' if q['is4k'] else ''}",
                                   f"by {q['requested_by'] or 'someone'} · {q['status']}" + (f" by {q['modified_by']}" if q.get("modified_by") and q["status"] in ("approved", "declined") else "")
                                   + (f" · an earlier request was {earlier}" if earlier else ""),
                                   q["created_at"], app_ref(row), f"/app/{row.id}/requests", f"{web_base(row)}{d['external']}",
                                   extra={"request_id": q["id"]} if state == "waiting" else {"reasons": q.get("reasons") or []}))
        if not found and not errs:
            steps.append(_step("requested", "pending", "Not requested", "No request in Seerr — added directly or not yet requested", app=app_ref(seerr_rows[0])))
        for e in errs:
            steps.append(_step("requested", "unknown", "Request status unavailable", e["message"], app=e, extra={"reasons": e["reasons"]}))

    # 2) Sonarr/Radarr: library item, history, queue
    arr_rows = [x for x in by_type.get(arr_type, []) if _usable(x, "find_by_ids")]
    item_hits: list[tuple[Integration, dict]] = []
    if arr_rows:
        ok, errs = await gather(arr_rows, lambda c: c.find_by_ids(r.get("tmdb"), r.get("tvdb"), r.get("imdb"), r.get("title"), r.get("year")))
        errors += errs
        item_hits = [(row, it) for row, it in ok if it]
        for e in errs:
            steps.append(_step("grabbed", "unknown", f"{e['name']} unavailable", e["message"], app=e, extra={"reasons": e["reasons"]}))
        if not item_hits and not errs:
            steps.append(_step("grabbed", "pending", f"Not in {arr_rows[0].name}", "This title is not in your library yet", app=app_ref(arr_rows[0])))
    downloads: list[tuple[Integration, dict]] = []
    for row, it in item_hits:
        meta["title"] = meta["title"] or it.get("title")
        meta["year"] = meta["year"] or it.get("year")
        if not meta["poster"] and it.get("poster"):
            meta["poster"] = image_url(row, it["poster"])
        meta["links"].append({"app": app_ref(row), **link(row, f"library?item={it['id']}")})
        arr = {**app_ref(row), "item_id": it["id"], "monitored": it.get("monitored"), "has_file": bool(it.get("has_file") or (it.get("have") or 0) > 0),
               "missing": it.get("missing"), "size": it.get("size"), "have": it.get("have"), "want": it.get("want")}
        meta.setdefault("arr", arr)
        meta.setdefault("arr_items", []).append(arr)
        r["tmdb"] = r.get("tmdb") or it.get("tmdb_id")
        r["imdb"] = r.get("imdb") or it.get("imdb_id")
        hist_q = await gather([row], lambda c, i=it: _hist_and_queue(c, i))
        (res, errs2) = hist_q
        errors += errs2
        if not res:
            continue
        hist, queue, searching = res[0][1]
        for ev in hist:
            events.append({**ev, "app": app_ref(row)})
        steps += _arr_steps(row, hist, queue or [], it, searching)
        if queue is not None and not searching:
            steps += _never_arrived(row, hist, queue, it)
        downloads += [(row, q) for q in queue or []]
        steps.append(_step("added", "done", f"In {row.name}", "monitored" if it.get("monitored") else "not monitored",
                           it.get("added"), app_ref(row), f"/app/{row.id}/library?item={it['id']}"))

    # 3) Download clients: live state for queued download ids
    client_rows = [x for x in rows if x.type in ("qbittorrent", "sabnzbd") and _usable(x, "find_download")]
    asked: set[tuple[str, str]] = set()
    stuck, still = [], {(q.get("download_id") or "").lower() for _, q in downloads if q.get("attention") or _held(q)}  # the ones that aren't getting anywhere
    for arr_row, q in downloads:
        did = q.get("download_id")
        if not did or not client_rows or (q.get("protocol") or "", did) in asked:  # Sonarr lists a season pack once per episode
            continue
        asked.add((q.get("protocol") or "", did))
        cand = [c for c in client_rows if (c.type == "qbittorrent") == (q.get("protocol") == "torrent")] or client_rows
        ok, errs = await gather(cand, lambda c, d=did: c.find_download(d))
        errors += errs
        for crow, d in ok:
            if d:
                st = DOWNLOAD_STATE.get(d.get("group") or "", "waiting")
                label = f"Stuck at {how_far_text(d.get('progress'))}" if d.get("stuck") else d.get("label") or "Downloading"
                if st == "waiting":
                    still.add(did.lower())
                steps.append(_step("downloading", st, f"{label} in {crow.name}",
                                   _client_says(d, st), None, app_ref(crow),
                                   f"/app/{crow.id}/queue?id={d['id']}", extra={"progress": d.get("progress"), "reasons": [*(d.get("reasons") or []), *(d.get("in_line") or [])], "release": d.get("name"), "download_id": did, "stuck": bool(d.get("stuck")), **_client_ref(d, st)}))
                if d.get("stuck"):
                    stuck.append((steps[-1], did))
                break
    for s, did in stuck:
        if better := _instead(did, downloads, still):
            *others, last = s["reasons"]
            s["reasons"] = [*others, reason(f"{last['why']} {better[0]}", better[1])]

    # 4) Bazarr: subtitles
    if item_hits:
        baz_rows = [x for x in by_type.get("bazarr", []) if _usable(x, "subtitles_for")]
        row0, it0 = item_hits[0]
        if baz_rows:
            ok, errs = await gather(baz_rows, lambda c: c.subtitles_for(kind, it0["id"], it0.get("title") or meta["title"] or ""))
            errors += errs
            for brow, s in ok:
                if s is None:
                    steps.append(_step("subtitles", "pending", "Subtitles", "Not known to Bazarr yet", app=app_ref(brow)))
                    continue
                miss = s["missing"]
                if s.get("per_language"):  # a series: how many episodes have each language reads better than a merged list
                    detail = " · ".join(f"{x['name']} {x['have']}/{x['total']}" for x in s["per_language"]) + " episodes"
                else:
                    detail = (f"Have {', '.join(s['have'])}" if s["have"] else "No subtitles yet") + (f" · missing {', '.join(miss)}" if miss else "")
                srch = s.get("searching")
                if srch:
                    state = "active"
                    detail = f"Searching now · {srch.get('message') or 'looking for subtitles'} · " + detail
                elif miss:
                    state = "waiting"
                    detail += f" · {brow.name} isn't searching right now (it retries on its schedule)"
                else:
                    state = "done" if s["have"] else "pending"
                steps.append(_step("subtitles", state, "Searching for subtitles" if srch else "Subtitles", detail,
                                   app=app_ref(brow), href=f"/app/{brow.id}", extra={"progress": (srch or {}).get("progress"), "reasons": s.get("reasons") or []}))
            for e in errs:
                steps.append(_step("subtitles", "unknown", "Subtitles unavailable", e["message"], app=e, extra={"reasons": e["reasons"]}))

    # 5) Lingarr: per-title translation jobs (matched by Radarr/Sonarr id, then title)
    if item_hits:
        ling_rows = [x for x in by_type.get("lingarr", []) if _usable(x, "translation_for")]
        _row0, it0 = item_hits[0]
        title = it0.get("title") or meta["title"] or r.get("title") or ""
        if ling_rows and title:
            ok, errs = await gather(ling_rows, lambda c: c.translation_for(kind, it0.get("id"), title))
            errors += errs
            for lrow, t in ok:
                steps.append(_lingarr_step(lrow, t, title))
            for e in errs:
                steps.append(_step("translated", "unknown", "Translation unavailable", e["message"], app=e, extra={"reasons": e["reasons"]}))

    # 6) Media servers: availability (watch history is per user, so it isn't part of the journey)
    ms_rows = [x for x in rows if x.type in ("jellyfin", "plex") and _usable(x, "find")]
    if ms_rows and (meta["title"] or r.get("title")):
        look = {**r, "title": meta["title"] or r.get("title"), "year": meta["year"] or r.get("year")}
        ok, errs = await gather(ms_rows, lambda c: c.find(look))
        errors += errs
        for mrow, f in ok:
            if not f:
                steps.append(_step("available", "pending", f"Not in {mrow.name} yet", "", app=app_ref(mrow)))
                continue
            state, label, detail = _playable(f.get("file") or {}, kind, mrow.name, None if any(a["has_file"] for a in meta.get("arr_items", [])) else item_hits[0][0].name if item_hits else None)
            steps.append(_step("available", state, label, detail, _ts(f.get("added")), app_ref(mrow),
                               None, f"{web_base(mrow)}{f['external']}" if f.get("external") else None))
            if f.get("external"):
                meta["links"].append({"app": app_ref(mrow), "href": None, "external": f"{web_base(mrow)}{f['external']}"})
        for e in errs:
            steps.append(_step("available", "unknown", f"{e['name']} unavailable", e["message"], app=e, extra={"reasons": e["reasons"]}))

    order = {k: n for n, k in enumerate(["requested", "added", *STEP_ORDER[1:]])}
    live = [s for s in steps if s.get("queue")]
    if live and all(s.get("upgrade") for s in live):  # what you have comes first, then the new file on its way to replace it
        order.update(grabbed=len(order), downloading=len(order) + 1)
    steps.sort(key=lambda s: (order.get(s["key"], 99), s["ts"] or "~"))
    return {"ref": r, "meta": meta, "steps": steps, "events": sorted(events, key=lambda e: e["ts"] or ""), "errors": errors,
            "apps_considered": sorted({x.type for x in rows})}


def _lingarr_step(lrow: Integration, t: dict | None, title: str) -> dict[str, Any]:
    if t is None:
        return _step("translated", "pending", "Translation", "Not in Lingarr yet (it picks titles up on its next Radarr/Sonarr sync)",
                     app=app_ref(lrow), href=f"/app/{lrow.id}/library")
    m, jobs = t.get("media"), t.get("jobs") or []
    latest: dict[str, dict] = {}
    for j in jobs:  # newest first: keep the latest job per target language
        latest.setdefault(j.get("target") or "?", j)
    active = [j for j in latest.values() if j["status"] == "in_progress"]
    queued = [j for j in latest.values() if j["status"] == "pending"]
    failed = [j for j in latest.values() if j["status"] in ("failed", "interrupted")]
    done = [j for j in latest.values() if j["status"] == "completed"]
    names = {x["code"]: x.get("name") or x["code"] for x in t.get("targets") or []}
    lang = lambda js: ", ".join(names.get(j.get("target"), j.get("target") or "?") for j in js)  # noqa: E731
    parts = []
    if done:
        parts.append(f"Translated to {lang(done)}")
    if active:
        prog = next((j.get("progress") for j in active if j.get("progress") is not None), None)
        parts.append(f"Translating to {lang(active)}" + (f" ({prog}%)" if prog is not None else ""))
    if queued:
        parts.append(f"Queued for {lang(queued)}")
    if failed:
        parts.append(f"Failed for {lang(failed)}")
    state = "active" if active else "waiting" if queued else "failed" if failed else "done" if done else "pending"
    if not parts:
        parts.append("No translations yet")
    ts = max((j.get("completed") or j.get("updated") or "" for j in latest.values()), default="") or None
    newest = jobs[0] if jobs else None
    extra: dict[str, Any] = {"jobs": len(jobs)}
    if state == "failed":
        extra["reasons"] = [r for n, j in enumerate(failed) for r in j.get("reasons") or [] if not any(r in (k.get("reasons") or []) for k in failed[:n])]
        extra["failed_jobs"] = [{"id": j["id"], "target": lang([j])} for j in failed]
    if active:
        extra["progress"] = next((j.get("progress") for j in active if j.get("progress") is not None), None)
    if m:
        extra["translate"] = {"integration_id": lrow.id, "media_type": m["media_type"], "media_id": m["id"], "title": m.get("title") or title,
                              "targets": t.get("targets") or [], "done": sorted({j.get("target") for j in done if j.get("target")})}
    return _step("translated", state, "Translation", " · ".join(parts), _ts(ts), app_ref(lrow),
                 f"/app/{lrow.id}/jobs" + (f"?q={quote(title)}" if newest else ""), extra=extra)


def _standing_requests(requests: list[dict], kind: str) -> list[tuple[dict, str | None]]:
    """The requests that still count, each with how an earlier one it replaced ended. Asking again after a request was
    declined or failed settles that one. Requests for a series can be for other seasons, so there every one counts."""
    out: list[tuple[dict, str | None]] = []
    for q in sorted(requests, key=lambda q: q.get("created_at") or ""):
        earlier = None
        if kind == "movie":
            old = [o for o, _ in out if o["is4k"] == q["is4k"] and o["status"] in ("declined", "failed")]
            out = [x for x in out if x[0] not in old]
            earlier = old[-1]["status"] if old else None
        out.append((q, earlier))
    return out


STUB_BELOW = 100 * 1024**2  # no whole movie is this small: it's a trailer or a placeholder


def _playable(file: dict, kind: str, server: str, lacks: str | None) -> tuple[str, str, str]:
    """(state, title, detail) for a title a media server lists. `lacks` names the Sonarr/Radarr that has no file for it:
    then the entry can be a placeholder, so say which file it is instead of promising that it plays."""
    if not lacks:
        return "done", f"Available in {server}", "Ready to play"
    path, size = file.get("path"), file.get("size")
    where = f" {server} has {path}" + (f" ({size / 1024**2:,.0f} MB)" if size else "") + "." if path else ""
    if file.get("stub") or (kind == "movie" and size and size < STUB_BELOW):
        return "pending", f"Only a placeholder in {server}", f"{lacks} has no file for it, and what {server} lists isn't the real thing.{where}"
    return "done", f"Available in {server}", f"{lacks} has no file for it, so it didn't come from there.{where}"


def _ts(v: Any) -> str | None:
    from ..connectors.base import iso_ts
    return iso_ts(v)


async def _hist_and_queue(c: Any, item: dict) -> tuple[list[dict], list[dict] | None, dict | None]:
    """History, what's in the queue (None when that can't be told) and the search that's running."""
    wanted = bool(item.get("missing")) or not (item.get("has_file") or (item.get("have") or 0) > 0)
    hist, queue, srch = await asyncio.gather(c.history_events(item["id"]), c.queue_for(item["id"]), c.searching_for(item["id"], wanted),
                                             return_exceptions=True)
    hist = hist if isinstance(hist, list) else []
    if isinstance(queue, list) and queue:
        await _mark_upgrades(c, item, hist, queue)
    return hist, (queue if isinstance(queue, list) else None), (srch if isinstance(srch, dict) else None)


async def _mark_upgrades(c: Any, item: dict, hist: list[dict], queue: list[dict]) -> None:
    """Say of each download whether there's a file already that it would replace, and what that file is."""
    files: dict[int, dict] = {}
    if item.get("has_file") or (item.get("have") or 0) > 0:
        try:
            files = await c.files_for(item)
        except Exception:  # then the queue still says whether there's a file, only not which
            pass
    packs = Counter(q.get("download_id") for q in queue if q.get("download_id"))
    just_in = {(h.get("download_id"), h["title"]) for h in hist if h["kind"] == "imported" and h.get("download_id")}
    for q in queue:
        code = (q.get("label") or "").split(" · ")[0] if q.get("episode_id") else ""
        if any(d == q.get("download_id") and t.endswith(code) for d, t in just_in):
            continue  # the file on disk is this very download, the queue just hasn't let go of it yet
        f = files.get(q.get("episode_id") or q.get("media_id"))
        if f or q.get("has_file"):
            f = f or {}
            q["upgrade"] = {"have": f.get("quality"), "size": f.get("size"), "file": f.get("file"), "new": q.get("quality"),
                            "new_size": None if packs[q.get("download_id")] > 1 else q.get("size")}  # a season pack lists its whole size for every episode


# Download-client group -> step state. Only groups where the client is moving data count as in progress.
DOWNLOAD_STATE = {"downloading": "active", "checking": "active", "processing": "active", "completed": "done", "seeding": "done",
                  "error": "failed", "stalled": "waiting", "queued": "waiting", "paused": "waiting"}
# Sonarr/Radarr queue status -> (state, label) when not flagged for attention
QUEUE_STATE = {"queued": ("waiting", "Queued in download client"), "paused": ("waiting", "Paused in download client"),
               "delay": ("waiting", "Delayed (delay profile)"), "downloadclientunavailable": ("waiting", "Download client unavailable")}


def _size(n: float) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB"


def _held(q: dict) -> bool:
    return (q.get("status") or "").lower() in QUEUE_STATE


def _instead(did: str, downloads: list[tuple[Integration, dict]], still: set[str]) -> tuple[str, str] | None:
    """What to say about a stuck download that isn't needed: another copy of all of it is coming, or it's on disk already."""
    unit = lambda row, q: (row.id, q.get("media_id"), q.get("episode_id"))  # noqa: E731
    mine = [(row, q) for row, q in downloads if q.get("download_id") == did]
    coming = {unit(row, q) for row, q in downloads if q.get("download_id") and q["download_id"].lower() not in still}
    if mine and all(unit(row, q) in coming for row, q in mine):
        return "Another copy is on its way.", "Remove this one once the other is in your library."
    if mine and all(q.get("upgrade") for _, q in mine):
        return "You already have a file for it.", "Remove this one if you're happy with the file you have. To still get a new one, block this release and search again."
    return None


def _client_says(d: dict, state: str) -> str:
    """How a download is doing in its client: how much is in, how fast, how long still, and who has the file."""
    bits = [how_far_text(d.get("progress")) + (f" of {_size(d['size'])}" if d.get("size") else "")]
    if d.get("stuck") and d.get("size") and d.get("size_left"):
        bits = [f"{_size(d['size_left']) if d['size_left'] >= 1024**2 else 'Less than 1 MB'} of {_size(d['size'])} missing"]
    if state == "active":
        if d.get("dl_speed"):
            bits.append(f"{d['dl_speed'] / 1024**2:.1f} MB/s" if d["dl_speed"] >= 1024**2 else f"{d['dl_speed'] / 1024:.0f} KB/s")
        eta = d.get("eta")
        if isinstance(eta, int) and 0 < eta < 8_640_000:  # qBittorrent's "never"
            h, m = divmod(max(1, round(eta / 60)), 60)
            bits.append(f"{h // 24} d {h % 24} h left" if h >= 24 else f"{h} h {m} min left" if h else f"{m} min left")
        elif d.get("time_left") and d["time_left"] != "0:00:00":
            bits.append(f"{d['time_left']} left")
    seeds, others = d.get("seeds_total"), d.get("peers_total")
    if state in ("active", "waiting") and isinstance(seeds, int) and isinstance(others, int) and (seeds > 0 or others > 0):
        bits.append(f"{max(seeds, 0)} {'seeder' if seeds == 1 else 'seeders'}, {max(others, 0)} still downloading it")
    return " · ".join(bits)


def _client_ref(d: dict, state: str) -> dict:
    """What to pause or resume. Finished downloads, and ones only left in the client's history, have nothing to pause."""
    if state == "done" or not d.get("state"):
        return {}
    return {"download": {"id": d["id"], "name": d.get("name") or "", "paused": d.get("group") in ("paused", "error")}}


def _manual_import(row: Integration, q: dict) -> str | None:
    """Where to import a download by hand, when it's downloaded but Sonarr/Radarr hasn't taken it in."""
    downloaded = q.get("tracked_state") in ("importPending", "importBlocked") or (q.get("attention") and (q.get("status") or "").lower() == "completed")
    return f"/app/{row.id}/manual-import?downloadId={quote(q['download_id'], safe='')}" if downloaded and q.get("download_id") else None


def _never_arrived(row: Integration, hist: list[dict], queue: list[dict], item: dict) -> list[dict]:
    """A release that was grabbed, isn't in the queue any more and was never imported: the board calls that stuck too."""
    from datetime import datetime, timedelta, timezone
    grab = next((h for h in reversed(hist) if h["kind"] == "grabbed"), None)
    missing = item.get("missing") if item.get("want") is not None else not item.get("has_file")
    now = datetime.now(timezone.utc)
    if not grab or not missing or queue or not (now - timedelta(days=JOURNEY_DAYS)).isoformat() < (grab["ts"] or "") < (now - timedelta(hours=STUCK_AFTER_H)).isoformat():
        return []
    after = hist[hist.index(grab) + 1:]
    if any(h["kind"] in ("imported", "failed", "ignored") for h in after) or not grab.get("download_id") or \
            any(h["kind"] != "grabbed" and h.get("download_id") == grab["download_id"] for h in hist) or \
            any(h["kind"] == "imported" and h["title"] == grab["title"] for h in hist):  # it was an upgrade: the file from before is there
        return []
    return [_step("downloading", "failed", "Never arrived", grab.get("title") or "", grab["ts"], app_ref(row), f"/app/{row.id}/library?item={item['id']}",
                  extra={"reasons": [reason(NEVER_ARRIVED.format(app=row.name), "Search for it again.")]})]


def _together(deleted: str | None, imported: str | None) -> bool:
    """Two events that are one: on an upgrade the old file is deleted, then the new one is copied and imported.

    Copying a large file to a slow disk can take a long time, so the import may follow hours later."""
    from datetime import datetime
    try:
        return -600 < (datetime.fromisoformat(imported or "") - datetime.fromisoformat(deleted or "")).total_seconds() < UPGRADE_COPY_S
    except (ValueError, TypeError):
        return False


UPGRADE_COPY_S = 6 * 3600


def _importing(q: dict) -> bool:
    """Whether the download itself is over: what's left is Sonarr/Radarr taking it in."""
    return q.get("tracked_state") in ("importPending", "importing") or (q.get("progress") or 0) >= 100


NEVER_ARRIVED = "{app} grabbed it, but it left the download queue without being imported. It was probably removed from the download client."


def _arr_steps(row: Integration, hist: list[dict], queue: list[dict], item: dict, searching: dict | None = None) -> list[dict]:
    """Collapse Sonarr/Radarr history to the latest grab and import (series: counts)."""
    out = []
    ref_ = app_ref(row)
    href = f"/app/{row.id}/library?item={item['id']}"
    grabs = [h for h in hist if h["kind"] == "grabbed"]
    imports = [h for h in hist if h["kind"] == "imported"]
    fails = [h for h in hist if h["kind"] == "failed"]
    if grabs:
        g = grabs[-1]
        extra = f" · {len(grabs)} grabs" if len(grabs) > 1 else ""
        out.append(_step("grabbed", "done", "Grabbed" + (f" from {g['indexer']}" if g.get("indexer") else ""),
                         (g["detail"] or "").removeprefix(f"from {g['indexer']} · " if g.get("indexer") else "") + extra,
                         g["ts"], ref_, href, extra={"download_id": g.get("download_id")}))
    if fails and (not imports or fails[-1]["ts"] > imports[-1]["ts"]):
        f = fails[-1]
        out.append(_step("downloading", "failed", "Download failed", f.get("title") or "", f["ts"], ref_, href, extra={"reasons": f.get("reasons") or []}))
    if searching:
        complete = item.get("has_file") and not item.get("missing")
        what = {"MissingEpisodeSearch": "missing episodes", "MissingMoviesSearch": "missing movies",
                "CutoffUnmetEpisodeSearch": "upgrades", "CutoffUnmetMoviesSearch": "upgrades"}.get(searching["name"])
        out.append(_step("grabbed", "active", f"Searching indexers{' (queued)' if searching['status'] == 'queued' else ''}",
                         (f"{row.name} is searching all {what}" if what else f"{row.name} is searching for a better version of what you have" if complete else f"{row.name} is searching for this title")
                         + (f" · {searching['message']}" if searching.get("message") else ""), searching.get("started"), ref_, href))
    for q in queue:
        st = (q.get("status") or "").lower()
        if q.get("attention"):
            state, label = "failed", f"In queue · {st or 'needs attention'}"
        elif st in QUEUE_STATE:
            state, label = QUEUE_STATE[st]
        elif q.get("tracked_state") == "importPending":
            state, label = "waiting", "Downloaded · waiting to import"
        elif q.get("tracked_state") == "importing":
            state, label = "active", "Importing"
        elif st in ("", "downloading", "completed"):
            state, label = "active", "Importing" if _importing(q) else "Downloading"
        else:
            state, label = "active", f"In queue · {st}"
        out.append(_step("downloading", state, label,
                         how_far_text(q.get("progress")),
                         None, ref_, f"/app/{row.id}/queue?id={q['id']}", extra={"release": q.get("release") or q.get("label"), "progress": q.get("progress"), "importing": _importing(q), "client": q.get("client"), "manual_import": _manual_import(row, q), "reasons": q.get("reasons") or [], "upgrade": q.get("upgrade"),
                                "queue": {"quality": q.get("quality"), "size": None if q.get("episode_id") else q.get("size"), **{k: q.get(k) or "" for k in ("media_title", "label", "release")}, "id": q["id"], "download_id": q.get("download_id"), "delayed": st == "delay"}}))
    if imports:
        last = imports[-1]
        extra = f" · {len(imports)} files" if len(imports) > 1 else ""
        old = next((h for h in reversed(hist) if h["kind"] == "deleted" and h.get("upgrade") and h["title"] == last["title"] and _together(h["ts"], last["ts"])), None)
        out.append(_step("imported", "done", "Imported as an upgrade" if old else "Imported", (_swapped(old["quality"], last["detail"] or "") if old else last["detail"] or "") + extra, last["ts"], ref_, href))
    elif (item.get("has_file") or (item.get("have") or 0) > 0) and (not queue or any(q.get("upgrade") for q in queue)):
        out.append(_step("imported", "done", "On disk", "Imported before history was kept", None, ref_, href))
    elif not queue and not grabs and not searching:
        out.append(_step("grabbed", "waiting" if item.get("monitored") else "pending", "Waiting for a release",
                         "monitored — will grab when a release shows up on RSS or on the next search" if item.get("monitored") else "not monitored",
                         None, ref_, href))
    return out


# ---- media journeys: every title currently on its way from request to playback ----------------------------
JOURNEY_STAGES = [("requested", "Requested"), ("approved", "Approved"), ("grabbed", "Grabbed"), ("downloading", "Download"),
                  ("imported", "In library")]
_STAGE_INDEX = {k: n for n, (k, _) in enumerate(JOURNEY_STAGES)}
# activity kind -> (stage, state)
KIND_STAGE = {"requested": ("requested", "waiting"), "approved": ("approved", "done"), "declined": ("approved", "failed"),
              "grabbed": ("grabbed", "done"), "ignored": ("ignored", "done"), "failed": ("downloading", "failed"), "imported": ("imported", "done")}
# Only these say which title an event is about. Bazarr, Lingarr and the download clients report a file or release name,
# so their steps are followed on the title's own page instead.
JOURNEY_APPS = ("sonarr", "radarr", "seerr")
# Which section of the board a title belongs in, in the order they're shown
JOURNEY_GROUPS = ("attention", "moving", "finished")
STUCK_AFTER_H = 1  # a grab that is in no queue and wasn't imported for this long is stuck, not just between two steps
JOURNEY_DAYS = 21
JOURNEY_LIMIT = 80
_journey_cache: dict[str, tuple[float, Any]] = {}


def _norm(t: str | None) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _ref_keys(r: dict) -> list[str]:
    t = r.get("type") or "movie"
    keys = [f"{t}:{k}:{r[k]}" for k in ("tmdb", "tvdb", "imdb") if r.get(k)]
    if r.get("title"):
        keys.append(f"{t}:title:{_norm(r['title'])}:{r.get('year') or ''}")
    return keys


async def _journey_sources(c: BaseConnector) -> dict[str, Any]:
    out: dict[str, Any] = {"events": await c.activity(40) if hasattr(c, "activity") else []}
    if hasattr(c, "queue") and hasattr(c, "_history_ref"):
        out["queue"] = (await c.queue()).get("items") or []
        try:  # posters for titles whose events carry none, and what's complete on disk whatever the history remembers
            lib = await c.library()
            out["quality"] = {x["id"]: x.get("file_quality") for x in lib}
            out["on_disk"] = {x["id"] for x in lib if x.get("has_file") and (c.kind == "movie" or not x.get("missing"))}
            out["posters"] = {k: x["poster"] for x in lib if x.get("poster")
                              for k in _ref_keys(ref(c.kind, x.get("title"), x.get("tmdb_id"), x.get("tvdb_id"), x.get("imdb_id"), x.get("year")) or {})}
        except Exception:  # these are a nicety: never let them cost the app its journey
            pass
    return out


def _where_now(es: list[dict], kind: str, stuck_before: str) -> tuple[list[dict], dict, str] | None:
    """(what the title went through this time, the entry that says where it is now, its group) from its entries, oldest first.

    Every episode (or movie copy) is followed on its own, and the one that needs you most speaks for the title. That way
    an episode that arrived doesn't hide another that's stuck. None when nothing is left to follow."""
    units: dict[Any, list[dict]] = {}
    asks = []
    for e in es:
        if e.get("unit"):
            units.setdefault(e["unit"], []).append(e)
        else:
            asks.append(e)
    lanes = [x for x in (_unit_now(u, stuck_before) for u in units.values()) if x]
    ask = _ask_now(asks)
    # once Sonarr/Radarr is on it, the request has had its answer; one that still waits for approval is about something else
    if ask and (not lanes or ask[1]["state"] == "waiting" or (ask[2] != "finished" and (ask[1]["ts"] or "") > max(run[-1]["ts"] or "" for run, _, _ in lanes))):
        lanes.append(ask)
    if not lanes:
        return None

    def rank(lane: tuple[list[dict], dict, str]) -> tuple:
        _, cur, group = lane
        return (JOURNEY_GROUPS.index(group), not cur.get("live"), {"failed": 0, "active": 1}.get(cur["state"], 2) if cur.get("live") else -_STAGE_INDEX[cur["stage"]])

    lanes.sort(key=lambda x: x[1]["ts"] or "", reverse=True)
    run, cur, group = min(lanes, key=rank)
    if cur.get("live"):
        cur = _live_now([c for _, c, _ in lanes if c.get("live")], kind)
    elif kind == "series" and cur.get("code") and cur["stage"] != "requested":
        same = sum(c["stage"] == cur["stage"] and g == group for _, c, g in lanes)
        which = cur["code"] + (f" and {same - 1} more" if same > 1 and group != "finished" else "")
        cur = {**cur, "detail": " · ".join(b for b in (which, cur["detail"]) if b)}
    return run, cur, group


def _unit_now(es: list[dict], stuck_before: str) -> tuple[list[dict], dict, str] | None:
    """Where one episode, or one Sonarr/Radarr copy of a movie, is now."""
    arrived = next((e for e in reversed(es) if e["stage"] == "imported"), None)
    live = [e for e in es if e.get("live")]
    if live and not (arrived and (arrived["ts"] or "") > (live[-1]["ts"] or "")):  # the queue can still list it for a moment after the import
        cur = live[-1]
        if cur["state"] == "waiting":  # grabbed twice: the copy that's getting somewhere counts, not one that's stuck next to it
            cur = max((e for e in live if e["state"] != "failed"), key=lambda e: (e["state"] == "active", bool(e.get("importing"))))
        return es, cur, "attention" if cur["state"] == "failed" else "moving"
    es = [e for e in es if not e.get("live")]
    cur = es[-1]
    if cur["stage"] == "imported":
        return es, cur, "finished"
    if arrived:  # an upgrade that was dropped or failed: the file from before is still there
        fallback = (es[:es.index(arrived) + 1], arrived, "finished")
    elif cur["on_disk"]:
        there = {**cur, "stage": "imported", "state": "done", "detail": "", "upgrade": False}
        fallback = ([there], there, "finished")
    else:
        fallback = None
    if cur["stage"] == "ignored":  # someone told Sonarr/Radarr to forget this download
        return fallback
    run = es[max((n for n, e in enumerate(es) if e["stage"] == "grabbed"), default=0):]
    if cur["stage"] == "grabbed" and (cur["ts"] or "") >= stuck_before:
        return run, cur, "moving"  # just grabbed: the queue may not list it yet
    if fallback:
        return fallback
    if cur["stage"] == "grabbed":
        cur = {**cur, "state": "waiting", "detail": NEVER_ARRIVED.format(app=cur["app"]["name"]) + (f" · {cur['detail']}" if cur["detail"] else "")}
    return run, cur, "attention"


def _ask_now(es: list[dict]) -> tuple[list[dict], dict, str] | None:
    """Where the title's Seerr requests are: one that waits for approval first, then the newest."""
    if not es:
        return None
    cur = next((e for e in reversed(es) if e["state"] == "waiting"), es[-1])
    if cur["state"] == "waiting":
        return es, cur, "moving"
    if cur["state"] == "failed":
        return es, cur, "finished" if cur["stage"] == "approved" else "attention"  # declined is an answer, a failed request isn't
    if cur["here"]:  # imported before the history we can see
        there = {**cur, "stage": "imported", "detail": "Already in your library"}
        return [*es, there], there, "finished"
    return es, cur, "finished" if cur["stage"] == "requested" else "moving"


def _live_now(live: list[dict], kind: str) -> dict:
    """One entry for everything a title has in the queue, led by the download that's worst off."""
    rank = {"failed": 0, "active": 1, "waiting": 2}
    cur = min(live, key=lambda e: rank[e["state"]])
    if len(live) == 1:
        return cur
    bad = [e for e in live if e["state"] == "failed"]
    done = [e["progress"] for e in live if e.get("progress") is not None]
    ups = sum(bool(e.get("upgrade")) for e in live)
    detail = f"{len(live)} {'downloads' if kind == 'movie' else 'episodes'}"  # Sonarr lists a season pack once per episode
    if bad:
        detail += f" · {len(bad)} need{'s' if len(bad) == 1 else ''} attention" + (f": {bad[0]['problem']}" if bad[0].get("problem") else "")
    else:
        detail += f" · {cur['what']}" if cur["state"] == "waiting" else f" · {sum(e['state'] == 'active' for e in live)} in progress"
    if 0 < ups < len(live):
        detail += f" · {ups} of them {'is an upgrade' if ups == 1 else 'are upgrades'}"
    return {**cur, "detail": detail, "progress": sum(done) / len(done) if done else None, "upgrade": ups == len(live),
            "importing": all(e["importing"] for e in live if e["state"] == cur["state"])}


async def journeys(rows: list[Integration]) -> dict[str, Any]:
    """Group recent activity and live queues by title, and say where each title is now and whether it needs attention."""
    from datetime import datetime, timedelta, timezone
    has_requests = any(r.type == "seerr" for r in rows)
    rows = [r for r in rows if r.type in JOURNEY_APPS and _usable(r, "activity")]
    key = ",".join(str(r.id) for r in rows) + f":{has_requests}"
    hit = _journey_cache.get(key)
    if hit and time.monotonic() - hit[0] < ACTIVITY_TTL_S:
        return hit[1]
    ok, errors = await gather(rows, _journey_sources)
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=JOURNEY_DAYS)).isoformat()
    stuck_before = (now - timedelta(hours=STUCK_AFTER_H)).isoformat()

    parent: dict[str, str] = {}

    def find(k: str) -> str:
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(keys: list[str]) -> str | None:
        if not keys:
            return None
        root = find(keys[0])
        for k in keys[1:]:
            parent[find(k)] = root
        return root

    entries: list[tuple[str, dict]] = []  # (first key, entry)
    posters: dict[str, str | None] = {}
    for row, src in ok:
        for k, p in (src.get("posters") or {}).items():
            posters.setdefault(k, image_url(row, p))
        on_disk, quality = src.get("on_disk") or (), src.get("quality") or {}
        replaced = [(e.get("episode_id") or e.get("media_id"), e.get("ts")) for e in src.get("events") or [] if e.get("upgrade")]
        for e in src.get("events") or []:
            if (e.get("ts") or "") < since or e.get("kind") not in KIND_STAGE:
                continue
            stage, state = KIND_STAGE[e["kind"]]
            done = e.get("request_status") == "completed"
            # "partially available" says nothing about this request: it can be for another season than the ones that are here
            here = e.get("media_status") == "available" or (done and e.get("media_status") == "partially available")
            if e["kind"] == "requested" and e.get("request_status") != "pending":
                state = "failed" if e.get("request_status") == "failed" else "done"
                if e.get("request_status") == "approved" and not here and e.get("media_status") == "processing":
                    stage = "approved"
            unit = None if row.type == "seerr" else (row.id, e.get("episode_id") or e.get("media_id") or e.get("title"))
            code = (e.get("title") or "").removeprefix((e.get("timeline") or {}).get("title") or "").strip() if row.type == "sonarr" else ""
            entry = {"stage": stage, "state": state, "ts": e.get("ts"), "detail": (short(e.get("reasons")) if state == "failed" else "") or e.get("detail") or "", "title": e.get("title"),
                     "image": image_url(row, e.get("image")), "app": app_ref(row), "progress": None, "here": here, "unit": unit, "code": code,
                     "on_disk": e.get("media_id") in on_disk,
                     "upgrade": e["kind"] == "imported" and any(u == (e.get("episode_id") or e.get("media_id")) and _together(ts, e.get("ts")) for u, ts in replaced)
                     or (e["kind"] == "grabbed" and e.get("media_id") in on_disk), **link(row, e.get("path"), e.get("external"))}
            tl = e.get("timeline")
            if tl:
                keys = _ref_keys(tl)
                union(keys)
                entries.append((keys[0], {**entry, "ref": tl}))
        for q in src.get("queue") or []:
            tl = q.get("timeline")
            if not tl:
                continue
            st = (q.get("status") or "").lower()
            if q.get("attention"):  # the state already says it needs attention, so the detail says why
                state, what = "failed", short(q.get("reasons")) or st
            elif q.get("tracked_state") == "importPending":
                state, what = "waiting", "Downloaded"  # the page says the rest: waiting to import, importing
            elif q.get("tracked_state") == "importing":
                state, what = "active", "Downloaded"
            elif st in QUEUE_STATE:
                state, what = QUEUE_STATE[st]
            else:
                state, what = "active", ""
            upgrade = bool(q.get("has_file") or (q.get("episode_id") is None and q.get("media_id") in on_disk))
            have = quality.get(q.get("media_id")) if upgrade and q.get("episode_id") is None else None
            swap = _swapped(have, q["quality"]) if have and q.get("quality") else have and f"you have {have}"
            keys = _ref_keys(tl)
            union(keys)
            entries.append((keys[0], {"stage": "downloading", "upgrade": upgrade, "state": state, "ts": q.get("added") or now.isoformat(),
                                      "detail": " · ".join(b for b in (what, q.get("episode_id") and q.get("label"), swap, q.get("client")) if b),
                                      "what": " · ".join(b for b in (what, q.get("client")) if b),  # for several at once, where one episode's name would mislead
                                      "title": q.get("media_title"), "image": image_url(row, q.get("image")), "app": app_ref(row),
                                      "progress": q.get("progress"), "importing": _importing(q), "live": True, "unit": (row.id, q.get("episode_id") or q.get("media_id") or q["id"]), "problem": short(q.get("reasons")), "ref": tl, **link(row, f"queue?id={q['id']}")}))

    groups: dict[str, list[dict]] = {}
    for k, entry in entries:
        groups.setdefault(find(k), []).append(entry)
    items = []
    for g, es in groups.items():
        es.sort(key=lambda e: (e["ts"] or "", e.get("live", False)))
        refm: dict[str, Any] = {}
        for e in es:  # merge ids from every source
            for k, v in (e["ref"] or {}).items():
                if v and not refm.get(k):
                    refm[k] = v
        now_at = _where_now(es, refm.get("type") or "movie", stuck_before)
        if not now_at:
            continue
        run, cur, group = now_at
        at = _STAGE_INDEX[cur["stage"]]
        reached = sorted((k for k in {e["stage"] for e in run} | ({e["stage"] for e in es} & {"requested", "approved"}) if _STAGE_INDEX[k] <= at),
                         key=lambda k: _STAGE_INDEX[k])
        image = next((e["image"] for e in reversed(es) if e.get("image")), None) or \
            next((posters[k] for k in _ref_keys(refm) if posters.get(k)), None)
        title = refm.get("title") or cur.get("title")
        items.append({"key": g, "ref": refm, "type": refm.get("type") or "movie", "title": title, "year": refm.get("year"), "image": image,
                      "stage": cur["stage"], "state": cur["state"], "detail": cur["detail"], "ts": max(e["ts"] or "" for e in es) or None,
                      "progress": cur.get("progress"), "app": cur["app"], "href": cur.get("href"), "reached": reached,
                      # first files on their way, per app: what's missing without these is what nothing is being done about
                      "coming": Counter(u[0] for u in {e["unit"] for e in es if e.get("live") and not e.get("upgrade") and e["state"] != "failed"}),
                      "events": len(es), "group": group, "upgrade": bool(cur.get("upgrade")), "importing": bool(cur.get("importing"))})
    items.sort(key=lambda i: i["ts"] or "", reverse=True)
    items.sort(key=lambda i: JOURNEY_GROUPS.index(i["group"]))  # so the limit only ever drops finished titles first
    stages = [(k, label) for k, label in JOURNEY_STAGES if has_requests or k not in ("requested", "approved")]
    out = {"stages": [{"key": k, "label": label} for k, label in stages], "items": items[:JOURNEY_LIMIT], "errors": errors,
           "days": JOURNEY_DAYS}
    _journey_cache[key] = (time.monotonic(), out)
    return out


def clear_journey_cache() -> None:
    _journey_cache.clear()


# ---- the whole library: every movie or show in Radarr/Sonarr, with its journey stage when on its way --------
GAPS_TIMEOUT_S = 5.0  # what's missing is an extra: a slow app may not keep the library waiting
LIBRARY_KEYS = ("id", "title", "sort_title", "year", "monitored", "status", "have", "want", "missing", "percent", "has_file",
                "available", "seasons", "added", "size", "file_quality", "next_airing", "network", "studio")


async def library(rows: list[Integration], kind: str) -> dict[str, Any]:
    """Every title in every Radarr (movies) or Sonarr (series), one entry per title across instances, with what each copy
    misses: files, episodes Sonarr isn't looking for, and subtitles. `unchecked` says which of that couldn't be looked up."""
    arr_type = "radarr" if kind == "movie" else "sonarr"
    arr_rows = [r for r in rows if r.type == arr_type and _usable(r, "library")]
    baz = [r for r in rows if r.type == "bazarr" and r.enabled][:1]
    baz_off = [r for r in baz if not _usable(r, "missing_subtitles")]
    (ok, errors), flight, (subs_ok, unchecked) = await asyncio.gather(
        gather(arr_rows, lambda c: c.library()), journeys(rows),
        gather([r for r in baz if r not in baz_off], lambda c: c.missing_subtitles(kind), GAPS_TIMEOUT_S))
    off_ok, off_errors = await gather([r for r, _ in ok if _usable(r, "not_monitored")], lambda c: c.not_monitored(), GAPS_TIMEOUT_S)
    unchecked = unchecked + off_errors + [{**app_ref(r), "message": "It's offline", "reasons": []} for r in baz_off]
    not_monitored = {r.id: x for r, x in off_ok}
    subs = subs_ok[0][1] if subs_ok else None
    on_way: dict[str, dict] = {}
    for j in flight["items"]:
        if j["type"] == kind:
            for k in _ref_keys(j["ref"]):
                on_way.setdefault(k, j)
    items: dict[str, dict] = {}
    for row, lib in ok:
        for x in lib or []:
            r = ref(kind, x.get("title"), x.get("tmdb_id"), x.get("tvdb_id"), x.get("imdb_id"), x.get("year"))
            if not r:
                continue
            keys = _ref_keys(r)
            j = next((on_way[k] for k in keys if k in on_way), None)
            no_subs = (subs or {}).get(x.get("id"))
            if no_subs and len(arr_rows) > 1 and no_subs["title"] != x.get("title"):
                no_subs = None  # Bazarr follows one Sonarr/Radarr, and another one gives the same number to another title
            copy = {**{k: x.get(k) for k in LIBRARY_KEYS}, "app": app_ref(row), "coming": j["coming"].get(row.id, 0) if j else 0,
                    "not_monitored": not_monitored[row.id].get(x.get("id"), 0) if row.id in not_monitored else None,
                    "no_subtitles": {"count": no_subs["count"], "languages": no_subs["languages"]} if no_subs else None}
            hit = next((items[k] for k in keys if k in items), None)
            if hit:
                hit["copies"].append(copy)
                continue
            entry = {"key": keys[0], "ref": r, "title": x.get("title"), "sort_title": x.get("sort_title") or "", "year": x.get("year"),
                     "image": image_url(row, x.get("poster")), "copies": [copy],
                     "journey": {k: j[k] for k in ("stage", "state", "detail", "progress", "ts", "group", "upgrade", "importing")} if j else None}
            for k in keys:
                items[k] = entry
    out = sorted({id(e): e for e in items.values()}.values(), key=lambda e: e["sort_title"])
    return {"type": kind, "items": out, "errors": errors + [e for e in flight["errors"] if e["type"] == arr_type], "unchecked": unchecked,
            "stages": flight["stages"], "apps": [app_ref(r) for r in arr_rows]}



# ---- coverage: per episode (or movie), which subtitle languages and translations it has or misses ----------
async def coverage(rows: list[Integration], kind: str, iid: int, item_id: int) -> dict[str, Any]:
    """Bazarr's subtitles and Lingarr's translations for one Sonarr series / Radarr movie, keyed like
    "season:episode" (or "movie") so the page can lay them over the episode list it already has."""
    arr_type = "radarr" if kind == "movie" else "sonarr"
    arr = next((r for r in rows if r.id == iid and r.type == arr_type), None)
    if not arr:
        raise ConnectorError("config", f"No enabled {arr_type.title()} with id {iid}")
    ok, errors = await gather([arr], lambda c: c.get(f"{c.library_path}/{item_id}"))
    if not ok:
        raise ConnectorError("unreachable", errors[0]["message"] if errors else f"{arr.name} didn't answer")
    title = ok[0][1].get("title") or ""
    baz = [r for r in rows if r.type == "bazarr" and _usable(r, "subtitle_coverage")][:1]
    ling = [r for r in rows if r.type == "lingarr" and _usable(r, "translation_coverage")][:1]
    (b_ok, b_err), (l_ok, l_err) = await asyncio.gather(
        gather(baz, lambda c: c.subtitle_coverage(kind, item_id)),
        gather(ling, lambda c: c.translation_coverage(kind, item_id, title)))
    subs = b_ok[0][1] if b_ok else {}
    tr = l_ok[0][1] if l_ok else None
    items: dict[str, dict[str, Any]] = {}
    for k, v in subs.items():
        items[k] = {"bazarr_id": v["id"], "subs": v["subs"], "has": v["has"], "files": v["files"], "lingarr_id": None, "translations": []}
    for k, v in ((tr or {}).get("items") or {}).items():
        items.setdefault(k, {"bazarr_id": None, "subs": [], "has": [], "files": [], "lingarr_id": None, "translations": []})
        items[k]["lingarr_id"] = v["lingarr_id"]
        items[k]["translations"] = v["translations"]
    names: dict[str, str] = {}
    for v in items.values():
        for sub in v["subs"]:
            names.setdefault(sub["code"], sub["name"])
    for t in (tr or {}).get("targets") or []:
        names.setdefault(str(t["code"]).lower(), t.get("name") or t["code"])
    return {
        "title": title, "items": items, "errors": b_err + l_err,
        "languages": [{"code": c, "name": n} for c, n in sorted(names.items(), key=lambda x: x[1].lower())],
        "bazarr": app_ref(b_ok[0][0]) if b_ok else None,
        "lingarr": {**app_ref(l_ok[0][0]), "media_id": tr.get("media_id"),
                    "targets": [str(t["code"]).lower() for t in tr.get("targets") or []],
                    "sources": [str(t["code"]).lower() for t in tr.get("sources") or []]} if l_ok and tr else None,
    }