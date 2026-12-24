"""Delete a movie or series everywhere: its downloads, its files and library entry in Sonarr/Radarr, its requests, and
what the media server has of it.

First plan() says what there is, then run() deletes exactly that. A title is only ever matched by its TMDB, TVDB or IMDb
id, never by name, and run() refuses when the plan isn't the one that was agreed to any more.

plan_files() and run_files() do the same for only the files of one title in one app. The title stays in the library.
run_replace() deletes one file that way, blocks the release it came from and has the app search for another.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any

from ..connectors.base import ConnectorError, how_far_text
from ..db import Integration
from .crossapp import STUB_BELOW, _run, _usable, app_ref, gather
from .poller import poller

WRITE_TIMEOUT_S = 120  # deleting big files takes a while on a slow disk
READ_TIMEOUT_S = 30
CLIENTS = ("qbittorrent", "sabnzbd")


class Changed(Exception):
    """What there is to delete isn't what was agreed to any more."""


class Blocked(Exception):
    """It can't be deleted as a whole right now."""


def _read_only(row: Integration) -> bool:
    return bool((row.options or {}).get("read_only"))


def _message(e: BaseException) -> str:
    return e.message if isinstance(e, ConnectorError) else "It took too long to answer" if isinstance(e, (asyncio.TimeoutError, TimeoutError)) else "Unexpected error"


def _parts(path: str | None) -> list[str]:
    return [p for p in re.split(r"[\\/]+", path or "") if p]


def _item(what: str, row: Integration, id_: Any, title: str, detail: str = "", size: float | None = None, keep: str | None = None, **private: Any) -> dict[str, Any]:
    """One thing in one app. `keep` says why it stays; what starts with an underscore is only for run()."""
    return {"key": f"{what}:{row.id}:{id_}", "what": what, "app": app_ref(row), "title": title, "detail": detail, "size": size or None,
            "keep": keep, "_row": row, "_id": id_, **{f"_{k}": v for k, v in private.items()}}


async def _build(rows: list[Integration], r: dict[str, Any]) -> dict[str, Any]:
    r = dict(r)
    kind = r["type"]
    arrs = [x for x in rows if x.type == ("radarr" if kind == "movie" else "sonarr")]
    blocked: str | None = None
    follows: list[dict] = []

    requests: list[dict] = []

    async def ask_seerr() -> None:
        for row in (x for x in rows if x.type == "seerr"):
            ok, errs = await gather([row], lambda c: c.media_record(kind, r["tmdb"])) if _usable(row, "media_record") else ([], [{"message": "It's offline"}])
            if errs:
                requests.append(_item("request", row, "?", "Requests", keep=f"{row.name} can't be reached, so what it has stays there."))
            for _, m in ok:
                r["tvdb"], r["imdb"] = r.get("tvdb") or m["tvdb"], r.get("imdb") or m["imdb"]
                if m["id"] is None:
                    continue
                by = sorted({q for q in m["requested_by"] if q})
                requests.append(_item("request", row, m["id"], f"{m['requests']} request{'' if m['requests'] == 1 else 's'}" if m["requests"] else "Its entry",
                                      f"by {', '.join(by)}" if by else "It can be requested again afterwards", keep=f"{row.name} is in read-only mode." if _read_only(row) else None))

    # Seerr first when it can be: it knows the other ids of a title that's only known by its TMDB id
    seerr_asked = bool(r.get("tmdb"))
    if seerr_asked:
        await ask_seerr()

    # Sonarr/Radarr: the copies, and the downloads each of them asked for
    copies: list[dict] = []
    wanted: dict[str, None] = {}
    for row in arrs:
        if not _usable(row, "owned"):
            blocked = blocked or f"{row.name} can't be reached. ArrHub needs it to know which files and downloads belong to this title, so try again when it's online."
            continue
        ok, errs = await gather([row], lambda c: c.owned(r))
        if errs:
            blocked = blocked or f"{row.name} didn't say what it has: {errs[0]['message']}"
        for _, m in ok:
            if not m:
                continue
            if _read_only(row):
                blocked = blocked or f"{row.name} is in read-only mode (Settings → Integrations), so ArrHub can't delete its files."
            if m["importing"]:
                blocked = blocked or f"{row.name} is importing a file for it right now. Wait until that's done, or the new file could be left behind."
            r = {**r, **{k: r.get(k) or m["ids"].get(k) for k in ("tmdb", "tvdb", "imdb")}}
            r["title"], r["year"] = m["title"], m["year"] or r.get("year")
            wanted.update(dict.fromkeys(d.lower() for d in m["downloads"]))
            bin_ = m["recycle_bin"]
            copies.append(_item("library", row, m["id"], "Files and library entry" if m["size"] else "Library entry, no files yet",
                                m["path"] or "", m["size"], folder=(_parts(m["path"]) or [None])[-1], bin=bin_) | {"recycle_bin": bin_})

    if not seerr_asked:
        if r.get("tmdb"):  # Sonarr/Radarr knew it
            await ask_seerr()
        else:
            requests += [_item("request", x, "?", "Requests", keep=f"{x.name} only knows titles by their TMDB id, and this one's isn't known. Check there yourself.") for x in rows if x.type == "seerr"]

    downloads = await _downloads(rows, wanted) if wanted else []

    # Media servers: what they list disappears with the files, except a file that didn't come from Sonarr/Radarr
    media: list[dict] = []
    folders = {c["_folder"].lower() for c in copies if c["_folder"]}
    for row in (x for x in rows if x.type == "jellyfin"):
        ok, errs = await gather([row], lambda c: c.owned(r)) if _usable(row, "owned") else ([], [{"message": "It's offline"}])
        if errs:
            media.append(_item("media", row, "?", "Its entry", keep=f"{row.name} can't be reached. It drops the title at its next library scan."))
        for _, found in ok:
            for m in found:
                stub = m["stub"] or (kind == "movie" and bool(m["size"]) and m["size"] < STUB_BELOW)
                # a placeholder in a folder of the same name isn't Sonarr's/Radarr's when they have no files at all
                if folders & {p.lower() for p in _parts(m["path"])} and not (stub and not any(c["size"] for c in copies)):
                    follows.append({"app": app_ref(row), "note": "drops it once the files are gone", "_row": row, "_path": m["path"]})
                else:
                    media.append(_item("media", row, m["id"], _media_label(kind, stub, bool(copies)), m["path"] or "", m["size"],
                                       keep=f"{row.name} is in read-only mode." if _read_only(row) else None))
    if copies:
        follows += [{"app": app_ref(x), "note": f"drops it at its next sync with {copies[0]['app']['name']}"} for x in rows if x.type in ("bazarr", "lingarr")]
        follows += [{"app": app_ref(x), "note": "drops it at its next library scan"} for x in rows if x.type == "plex"]

    items = [*downloads, *copies, *requests, *media]
    todo = [i for i in items if not i["keep"]]
    if not todo and not blocked:
        blocked = "There's nothing left of it that ArrHub can delete."
    key = hashlib.sha256("\n".join(sorted(i["key"] for i in todo)).encode()).hexdigest()[:16]
    return {"title": r.get("title"), "year": r.get("year"), "type": kind, "key": key, "blocked": blocked, "items": items, "follows": follows}


def _media_label(kind: str, stub: bool, copies: bool) -> str:
    if stub:
        return "Placeholder file, not the movie" if kind == "movie" else "Placeholder files, not the show"
    return "Another copy of it" if copies else "Its files"


async def _downloads(rows: list[Integration], wanted: dict[str, None]) -> list[dict]:
    """The downloads that are still in a client, by the ids Sonarr/Radarr gave them. One that also holds another title stays."""
    out: list[dict] = []
    for row in (x for x in rows if x.type in CLIENTS):
        ok, errs = await gather([row], lambda c: c.everything(), 20) if _usable(row, "everything") else ([], [{"message": "It's offline"}])
        if errs:
            out.append(_item("download", row, "?", "Downloads", keep=f"{row.name} can't be reached. What it has of this title stays, and ArrHub can't find it afterwards."))
            continue
        rows_ = ok[0][1]
        mine = [d for d in rows_ if d["id"].lower() in wanted]
        paths = {d["path"] for d in mine if d["path"]}
        mine += [d for d in rows_ if d not in mine and d["path"] in paths]  # the same files, added a second time for another tracker
        others = dict(zip((d["id"] for d in mine), await asyncio.gather(*(_others(rows, d["id"]) for d in mine))))
        shared = {d["path"] for d in mine if others[d["id"]] and d["path"]}
        for d in mine:
            why = others[d["id"]] or ("Another download uses the same files." if d["path"] in shared else None)
            out.append(_item("download", row, d["id"], d["name"] or "Download", " · ".join(b for b in (d["label"], None if (d["progress"] or 0) >= 100 else how_far_text(d["progress"])) if b),
                             d["size"], keep=f"{row.name} is in read-only mode." if _read_only(row) else why, history=d["history"]))
    return out


_checks = asyncio.Semaphore(6)


async def _others(rows: list[Integration], did: str) -> str | None:
    """Why a download has to stay: it brought more than one title, or that can't be told."""
    arrs = [x for x in rows if x.type in ("sonarr", "radarr")]
    asked = [x for x in arrs if _usable(x, "titles_of_download")]
    if len(asked) < len(arrs):
        return "It may hold another title too: not every Sonarr and Radarr can be reached to check."
    async with _checks:
        ok, errs = await gather(asked, lambda c: c.titles_of_download(did))
    if errs:
        return f"It may hold another title too: {errs[0]['name']} couldn't check that."
    return "It holds other titles too." if len({t for _, titles in ok for t in titles}) > 1 else None


def _public(x: Any) -> Any:
    if isinstance(x, dict):
        return {k: _public(v) for k, v in x.items() if not k.startswith("_")}
    return [_public(v) for v in x] if isinstance(x, list) else x


async def plan(rows: list[Integration], r: dict[str, Any]) -> dict[str, Any]:
    return _public(await _build(rows, r))


_running = asyncio.Lock()


async def run(rows: list[Integration], r: dict[str, Any], key: str, exclude: bool) -> dict[str, Any]:
    """Delete what the plan with this `key` lists. The downloads go first: which ones are this title's is only written down
    in Sonarr's/Radarr's history, so when one of them can't be deleted the rest is left for another try."""
    async with _running:
        p = await _build(rows, r)
        if p["blocked"]:
            raise Blocked(p["blocked"])
        if p["key"] != key:
            raise Changed
        todo = [i for i in p["items"] if not i["keep"]]
        results: list[dict] = []

        async def do(item: dict, fn: Any) -> bool:
            try:
                await _run(item["_row"], fn, WRITE_TIMEOUT_S)
                error = None
            except Exception as e:  # noqa: BLE001 - one app that fails must not hide what the others did
                error = _message(e)
            results.append({**_public(item), "ok": error is None, "error": error})
            return error is None

        ok = True
        for i in (x for x in todo if x["what"] == "download"):
            ok = await do(i, lambda c, i=i: c.download_action("history_delete" if i["_history"] else "delete", [i["_id"]], True)) and ok
        rest = [x for x in todo if x["what"] != "download"]
        if not ok:
            results += [{**_public(i), "ok": False, "error": "Left for now, because a download couldn't be deleted."} for i in rest]
        else:
            gone = True
            for i in (x for x in rest if x["what"] == "library"):
                gone = await do(i, lambda c, i=i: c.remove_title(i["_id"], exclude)) and gone
            for i in (x for x in rest if x["what"] == "request"):
                await do(i, lambda c, i=i: c.remove_media(i["_id"]))
            for i in (x for x in rest if x["what"] == "media"):
                await do(i, lambda c, i=i: c.remove_item(i["_id"]))
            if gone:  # only a hint so it doesn't take until the next scan: nothing is lost when it fails
                told = [(f["_row"], f["_path"]) for f in p["follows"] if f.get("_path") and not _read_only(f["_row"])]
                await asyncio.gather(*(_run(row, lambda c, path=path: c.path_gone(path)) for row, path in told), return_exceptions=True)
        for row in {i["_row"].id: i["_row"] for i in todo}.values():
            poller.poke(row.id)
        return {"title": p["title"], "year": p["year"], "ok": all(x["ok"] for x in results), "results": results, "kept": _public([i for i in p["items"] if i["keep"]])}


# ---- only the files -----------------------------------------------------------------------
async def _build_files(row: Integration, item_id: int, episode_ids: list[int] | None) -> dict[str, Any]:
    p = await _run(row, lambda c: c.owned_files(item_id, episode_ids), READ_TIMEOUT_S)
    blocked = None
    if _read_only(row):
        blocked = f"{row.name} is in read-only mode (Settings → Integrations), so ArrHub can't delete its files."
    elif not p["files"]:
        blocked = "There's no file to delete any more."
    elif p["importing"]:
        blocked = f"{row.name} is importing a file for it right now. Wait until that's done."
    key = hashlib.sha256("\n".join(sorted(str(f["id"]) for f in p["files"])).encode()).hexdigest()[:16]
    return p | {"blocked": blocked, "key": key}


async def _still_there(rows: list[Integration], wanted: list[str]) -> list[dict[str, Any]]:
    """The downloads these files came from that a client still has. Only to tell: they aren't touched."""
    clients = [x for x in rows if x.type in CLIENTS and _usable(x, "everything")] if wanted else []
    ok, _ = await gather(clients, lambda c: c.everything(), 20)
    return [{"app": app_ref(row), "title": d["name"] or "Download"} for row, all_ in ok for d in all_ if d["id"].lower() in wanted and not d["history"]]


async def plan_files(rows: list[Integration], row: Integration, item_id: int, episode_ids: list[int] | None) -> dict[str, Any]:
    p = await _build_files(row, item_id, episode_ids)
    return {k: p[k] for k in ("title", "year", "key", "blocked", "recycle_bin", "coming")} | {
        "files": [{"id": f["id"], "name": f["name"], "size": f["size"], "episodes": [w["label"] for w in f["parts"]] if row.type == "sonarr" else [],
                   "release": f["release"] and {k: f["release"][k] for k in ("name", "indexer", "others")}} for f in p["files"]],
        "unmonitored": sum(not w["monitored"] for f in p["files"] for w in f["parts"]), "title_monitored": p["title_monitored"],
        "monitored": sum(w["monitored"] for f in p["files"] for w in f["parts"]), "downloads": await _still_there(rows, p["downloads"])}


async def run_files(rows: list[Integration], row: Integration, item_id: int, episode_ids: list[int] | None, key: str, unmonitor: bool) -> dict[str, Any]:
    """Delete the files the plan with this `key` lists. Monitoring goes off first, or the app could fetch one again in between."""
    async with _running:
        p = await _build_files(row, item_id, episode_ids)
        if p["blocked"]:
            raise Blocked(p["blocked"])
        if p["key"] != key:
            raise Changed
        off = {w["id"] for f in p["files"] for w in f["parts"] if w["monitored"]} if unmonitor else set()
        if off:
            await _run(row, lambda c: c.monitor_parts(sorted(off), False), READ_TIMEOUT_S)
        errors: dict[int, str] = {}
        for f in p["files"]:
            try:
                await _run(row, lambda c, f=f: c.delete_file(f["id"]), WRITE_TIMEOUT_S)
            except Exception as e:  # noqa: BLE001 - one file that fails must not keep the others
                errors[f["id"]] = _message(e)
        if errors:
            errors, off = await _sort_out(row, item_id, episode_ids, p["files"], errors, off)
        await _run(row, _forget)
        done = [f for f in p["files"] if f["id"] not in errors]
        if done:
            await _tell_jellyfin(rows, row, p)
        poller.poke(row.id)
        return {"title": p["title"], "year": p["year"], "ok": not errors, "deleted": [f["name"] for f in done], "unmonitored": len(off),
                "failed": [{"name": f["name"], "error": errors[f["id"]]} for f in p["files"] if f["id"] in errors]}


async def run_replace(rows: list[Integration], row: Integration, item_id: int, episode_ids: list[int] | None, key: str, block: bool) -> dict[str, Any]:
    """Delete one file, block the release it came from, and search again. `block` is what was agreed to: without it the
    release isn't known, and it's only deleted and searched for.

    The file goes first: blocking can make the app search by itself, and while the file is there it would turn everything
    down that isn't better. For the same reason its own search is looked for before another is asked for."""
    p = await _build_files(row, item_id, episode_ids)
    if p["blocked"]:
        raise Blocked(p["blocked"])
    if len(p["files"]) != 1:
        raise Blocked("Only one file can be replaced at a time.")
    f = p["files"][0]
    release, ids = f["release"], [w["id"] for w in f["parts"]]
    if p["key"] != key or bool(release) != block:
        raise Changed
    known = await _run(row, lambda c: c.command_ids(), READ_TIMEOUT_S)
    gone = await run_files(rows, row, item_id, episode_ids, key, False)
    out: dict[str, Any] = {"title": p["title"], "year": p["year"], "file": f["name"], "release": release and release["name"], "deleted": gone["ok"], "blocked": False,
                           "monitored": False, "searching": None, "errors": [{"step": "delete", "error": x["error"]} for x in gone["failed"]]}
    if not gone["ok"]:
        return out | {"ok": False}

    async def step(name: str, fn: Any, timeout: float = READ_TIMEOUT_S) -> Any:
        try:
            return await _run(row, fn, timeout)
        except Exception as e:  # noqa: BLE001 - the file is gone, so what didn't work is told and the rest goes on
            out["errors"].append({"step": name, "error": _message(e)})
            return None

    async def monitor(c: Any) -> bool:
        await c.monitor_parts(ids, True)  # the app may have turned it off itself when the file went
        return True

    async def blocking(c: Any) -> bool:
        await c.block_release(item_id, release["id"], release["name"])
        return True

    out["monitored"] = bool(await step("monitor", monitor))
    if release:
        out["blocked"] = bool(await step("block", blocking, WRITE_TIMEOUT_S))
        try:
            out["searching"] = await _run(row, lambda c: c.started_search(item_id, f["parts"], known, p["listens"] and out["monitored"]), READ_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - then it's asked for below; the app doesn't run the same search twice at a time
            pass
    if not out["searching"] and (out["blocked"] or not release):  # with the release not blocked it would only come back
        out["searching"] = await step("search", lambda c: c.search_parts(ids), WRITE_TIMEOUT_S)
    poller.poke(row.id)
    return out | {"ok": not out["errors"]}


async def _forget(c: Any) -> None:
    c.forget_files()


async def _sort_out(row: Integration, item_id: int, episode_ids: list[int] | None, files: list[dict], errors: dict[int, str], off: set[int]) -> tuple[dict[int, str], set[int]]:
    """An app can fail to answer and still delete the file, so look again. What really stayed is monitored again, as it was."""
    try:
        left = {f["id"] for f in (await _run(row, lambda c: c.owned_files(item_id, episode_ids), READ_TIMEOUT_S))["files"]}
        errors = {i: e for i, e in errors.items() if i in left}
        back = off & {w["id"] for f in files if f["id"] in errors for w in f["parts"]}
        if back:
            await _run(row, lambda c: c.monitor_parts(sorted(back), True), READ_TIMEOUT_S)
        return errors, off - back
    except Exception:  # noqa: BLE001 - it can't be told, so what was said stands
        return errors, off


async def _tell_jellyfin(rows: list[Integration], row: Integration, p: dict[str, Any]) -> None:
    """Have it look at the title's folder again now. Only a hint: nothing is lost when it fails."""
    folder = (_parts(p["path"]) or [""])[-1].lower()
    media = [x for x in rows if x.type == "jellyfin" and _usable(x, "owned") and not _read_only(x)]
    ok, _ = await gather(media, lambda c: c.owned({"type": "movie" if row.type == "radarr" else "series", **p["ids"]}))
    told = [(m, i["path"]) for m, found in ok for i in found if folder and folder in (x.lower() for x in _parts(i["path"]))]
    await asyncio.gather(*(_run(m, lambda c, path=path: c.path_gone(path)) for m, path in told), return_exceptions=True)
