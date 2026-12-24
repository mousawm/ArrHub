"""Sonarr/Radarr operations behind ArrHub's generic app API (status, queue, library, actions).

Shared logic lives here; the subclasses only declare the differences (series vs movie).
Every write is an allow-listed command or editor call; nothing arbitrary is proxied.
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, ClassVar

from ..reasons import explain, explain_all, reason
from ..redact import mask_secrets
from .arr import ServarrConnector, messages
from .arr_automation import ArrAutomationMixin
from .arr_releases import ArrReleasesMixin, came_from
from .arr_settings import ArrSettingsMixin
from .base import ConnectorError, event, how_far, ref, same_title

MAX_FILE_LOOKUPS = 20  # titles whose files are looked up for the queue page
HASH_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")
POSTER_RE = re.compile(r"/MediaCover/(\d+)/poster(?:-\d+)?\.jpg")


def progress(size: float | None, left: float | None) -> float | None:
    if not size:
        return None
    return how_far(100.0 * (size - (left or 0)) / size, left)


def queue_reasons(r: dict, attention: bool, app: str) -> list[dict]:
    """Why a queue item is held up, also when the app itself doesn't say."""
    found = explain_all(messages(r), app)
    if found or not attention:
        if not found and (r.get("status") or "").lower() == "downloadclientunavailable":
            return [reason(f"{app} can't reach its download client, so it doesn't know how far this is.",
                           f"Check that the client is running, then test it in {app} (Settings → Download clients).")]
        return found
    if r.get("trackedDownloadState") == "importBlocked":
        return [reason(f"{app} won't import it without you, but doesn't say why.", "Scan it, check what each file is and import it by hand.")]
    if r.get("trackedDownloadState") == "failedPending":
        return [reason(f"The download failed. {app} is about to deal with it.", "Wait a minute, then refresh.")]
    return [reason(f"{app} flagged this download without saying why.", f"Look at it in {r.get('downloadClient') or 'the download client'}.")]


class MediaArrConnector(ArrReleasesMixin, ArrAutomationMixin, ArrSettingsMixin, ServarrConnector):
    kind: ClassVar[str]               # "series" | "movie"
    library_path: ClassVar[str]
    editor_ids_key: ClassVar[str]
    # semantic action -> (command name, how to pass ids: None | "seriesId" | "movieIds" ...)
    COMMANDS: ClassVar[dict[str, tuple[str, str | None]]]
    ITEM_COMMANDS: ClassVar[dict[str, tuple[str, str]]]

    async def download_clients(self) -> list[dict[str, Any]]:
        """Download clients configured in this *arr app, with host/port and category fields."""
        data = await self.memoized("downloadclients", 600, lambda: self.get(f"{self.api_prefix}/downloadclient"))
        out = []
        for c in data or []:
            fields = {f.get("name"): f.get("value") for f in c.get("fields") or []}
            out.append({
                "name": c.get("name"), "implementation": (c.get("implementation") or "").lower(), "enabled": c.get("enable", True),
                "host": fields.get("host"), "port": fields.get("port"),
                "categories": [str(v) for k, v in fields.items() if k and k.lower().endswith("category") and v],
            })
        return out

    # ---- queue ---------------------------------------------------------------
    def queue_params(self) -> dict[str, Any]:
        return {"page": 1, "pageSize": 500, "sortKey": "timeleft", "sortDirection": "ascending"}

    def queue_media(self, r: dict) -> tuple[str, str, int | None]:  # (media title, label, media id)
        raise NotImplementedError

    async def queue(self) -> dict[str, Any]:
        data = await self.get(f"{self.api_prefix}/queue", params=self.queue_params())
        items = []
        for r in data.get("records") or []:
            media, label, media_id = self.queue_media(r)
            tds = (r.get("trackedDownloadStatus") or "ok").lower()
            state = r.get("trackedDownloadState") or ""
            attention = tds in ("warning", "error") or state in ("importBlocked", "failedPending")
            items.append({
                "id": r.get("id"), "release": r.get("title"), "media_title": media, "label": label, "media_id": media_id,
                "quality": ((r.get("quality") or {}).get("quality") or {}).get("name"),
                "languages": [lang.get("name") for lang in (r.get("languages") or []) if lang.get("name")],
                "size": r.get("size"), "size_left": r.get("sizeleft"), "progress": progress(r.get("size"), r.get("sizeleft")),
                "time_left": r.get("timeleft"), "eta": r.get("estimatedCompletionTime"),
                "status": (r.get("status") or "").lower(), "tracked_status": tds, "tracked_state": state,
                "attention": attention, "reasons": queue_reasons(r, attention, self.meta.name),
                "messages": messages(r), "protocol": r.get("protocol"), "client": r.get("downloadClient"),
                "download_id": r.get("downloadId"), "indexer": r.get("indexer"), "output_path": r.get("outputPath"),
                "added": r.get("added"), "episode_id": r.get("episodeId"),
                # already on disk: this download would replace the file
                "has_file": bool(r.get("episodeHasFile") or (r.get("episode") or r.get("movie") or {}).get("hasFile")),
                "timeline": self._history_ref(r) if hasattr(self, "_history_ref") else None,
                "image": self.poster(((r.get("series") or r.get("movie") or {}).get("images")), r.get(getattr(self, "media_key", "") or "")),
            })
        return {"total": data.get("totalRecords", len(items)), "items": items}

    async def queue_view(self: Any) -> dict[str, Any]:
        """The queue for its own page: with the file each upgrade replaces."""
        q = await self.queue()
        # A queued movie doesn't always say it has a file, so the library is asked. An imported download is itself the file on disk.
        ups = [i for i in q["items"] if i.get("media_id") and i["tracked_state"] != "imported" and (i["has_file"] or not i.get("episode_id"))]
        ids = sorted({i["media_id"] for i in ups})[:MAX_FILE_LOOKUPS]
        got = await asyncio.gather(*(self.memoized(f"files:{m}", 60, lambda m=m: self.files_by_id(m)) for m in ids), return_exceptions=True)
        files = {m: f for m, f in zip(ids, got) if isinstance(f, dict)}  # without it the row still says it's an upgrade
        for i in ups:
            i["have"] = (files.get(i["media_id"]) or {}).get(i.get("episode_id") or i["media_id"])
        for i in q["items"]:
            i["has_file"] = bool(i.get("have") or i["has_file"]) and i["tracked_state"] != "imported"
        return q

    async def queue_remove(self, ids: list[int], remove_from_client: bool, blocklist: bool, skip_redownload: bool) -> None:
        await self.request("DELETE", f"{self.api_prefix}/queue/bulk", expect_json=False, json={"ids": ids},
                           params={"removeFromClient": str(remove_from_client).lower(), "blocklist": str(blocklist).lower(),
                                   "skipRedownload": str(skip_redownload).lower()})

    async def queue_grab(self, ids: list[int]) -> None:
        await self.request("POST", f"{self.api_prefix}/queue/grab/bulk", expect_json=False, json={"ids": ids})

    # ---- library -------------------------------------------------------------
    def poster(self, images: list[dict] | None, media_id: Any = None) -> str | None:
        """Local /MediaCover path of the poster. History and queue records carry the series/movie with remote image
        URLs only, so fall back to the cover the app keeps under its own id."""
        for img in images or []:
            if img.get("coverType") == "poster":
                m = POSTER_RE.search(img.get("url") or "")
                if m:
                    return f"/MediaCover/{m.group(1)}/poster-250.jpg"
                if isinstance(media_id, int) and media_id > 0:
                    return f"/MediaCover/{media_id}/poster-250.jpg"
        return None

    def normalize(self, raw: dict, profiles: dict[int, str]) -> dict[str, Any]:
        raise NotImplementedError

    async def _profiles(self) -> dict[int, str]:
        data = await self.memoized("profiles", 300, lambda: self.get(f"{self.api_prefix}/qualityprofile"))
        return {p.get("id"): p.get("name") for p in data or []}

    async def library(self) -> list[dict[str, Any]]:
        raw, profiles = await self.memoized("library", 60, lambda: self.get(self.library_path)), await self._profiles()
        return [self.normalize(x, profiles) for x in raw or []]

    async def item(self, item_id: int) -> dict[str, Any]:
        raw = await self.get(f"{self.library_path}/{item_id}")
        out = self.normalize(raw, await self._profiles())
        out.update(await self.item_extra(raw))
        return out

    async def item_extra(self, raw: dict) -> dict[str, Any]:
        return {}

    # ---- managing one title: quality profile, monitoring, seasons ---------------
    async def manage_view(self, item_id: int) -> dict[str, Any]:
        """What can be changed about a title, and what it can be changed to."""
        raw = await self.get(f"{self.library_path}/{item_id}")
        self.memo.pop("profiles", None)  # a profile made a minute ago has to be there to pick
        profiles = await self._profiles()
        return self.normalize(raw, profiles) | {"profile_id": raw.get("qualityProfileId"), "profiles": [{"id": k, "name": v} for k, v in profiles.items()],
                                                "season_list": await self.season_list(raw)}

    async def season_list(self, raw: dict) -> list[dict[str, Any]]:
        return []

    async def manage_save(self, item_id: int, profile_id: int | None = None, monitored: bool | None = None,
                          seasons: dict[int, bool] | None = None) -> dict[str, Any]:
        """Change only what's given. Files stay where they are and nothing is searched for."""
        change: dict[str, Any] = {} if monitored is None else {"monitored": monitored}
        name = None
        if profile_id is not None:
            self.memo.pop("profiles", None)
            name = (await self._profiles()).get(profile_id)
            if name is None:
                raise ConnectorError("config", f"{self.meta.name} doesn't have that quality profile any more")
            change["qualityProfileId"] = profile_id
        if not change and not seasons:
            raise ConnectorError("config", "Nothing to change")
        try:
            return {"profile": name, "warning": await self._save_title(item_id, change, seasons or {})}
        finally:
            self.memo.pop("library", None)

    async def _save_title(self, item_id: int, change: dict[str, Any], seasons: dict[int, bool]) -> str | None:
        """Returns what didn't work, when the rest was saved."""
        if seasons:
            raise ConnectorError("config", f"{self.meta.name} has no seasons")
        await self.request("PUT", f"{self.library_path}/editor", json={self.editor_ids_key: [item_id], **change})
        return None

    # ---- manual import ---------------------------------------------------------
    SCAN_TTL: ClassVar[int] = 3600

    async def filesystem(self, path: str = "") -> dict[str, Any]:
        """Browse folders on the *arr host (what Sonarr/Radarr can see, not ArrHub's container)."""
        data = await self.get(f"{self.api_prefix}/filesystem",
                              params={"path": path, "includeFiles": "false", "allowFoldersWithoutTrailingSlashes": "true"})
        dirs = [{"name": d.get("name"), "path": d.get("path")} for d in (data or {}).get("directories") or []
                if d.get("type", "folder") in ("folder", "drive")]
        r = await self.soft(roots=self.get(f"{self.api_prefix}/rootfolder"), queue=self.get(f"{self.api_prefix}/queue", params={"pageSize": 200}))
        shortcuts = [{"label": "Root folder", "path": x.get("path")} for x in (r["roots"] or [])]
        seen: set[str] = set()
        for q in (r["queue"] or {}).get("records") or [] if isinstance(r["queue"], dict) else []:
            out = q.get("outputPath") or ""
            parent = out.rsplit("/", 1)[0] if "/" in out else out
            if parent and parent not in seen:
                seen.add(parent)
                shortcuts.append({"label": "Download folder", "path": parent})
        return {"path": path, "parent": (data or {}).get("parent"), "directories": dirs, "shortcuts": shortcuts}

    def _scan_item(self, x: dict) -> dict[str, Any]:
        raise NotImplementedError

    async def manual_import_scan(self, folder: str | None = None, download_id: str | None = None) -> dict[str, Any]:
        if not folder and not download_id:
            raise ConnectorError("config", "Choose a folder or a download to scan")
        params: dict[str, Any] = {"filterExistingFiles": "true"}
        if download_id:
            params["downloadId"] = download_id
        else:
            params["folder"] = folder
        data = await self.get(f"{self.api_prefix}/manualimport", params=params)
        items = [self._scan_item(x) for x in data or []]
        for it in items:
            it["rejections"] = [{**x, **explain(x["reason"], self.meta.name)} for x in it["rejections"]]
        # Remember scanned paths: only these may be submitted for import.
        allowed = self.memo.get("scan_paths", (0, {}))[1]
        now = time.monotonic()
        allowed = {p: t for p, t in allowed.items() if now - t < self.SCAN_TTL}
        for it in items:
            allowed[it["path"]] = now
        self.memo["scan_paths"] = (now, allowed)
        return {"folder": folder, "download_id": download_id, "items": items}

    async def manual_import_options(self) -> dict[str, Any]:
        r = await self.soft(
            qualities=self.memoized("qualitydefs", 3600, lambda: self.get(f"{self.api_prefix}/qualitydefinition")),
            languages=self.memoized("languages", 3600, lambda: self.get(f"{self.api_prefix}/language")),
        )
        quals = [{"id": (q.get("quality") or {}).get("id"), "name": (q.get("quality") or {}).get("name"),
                  "resolution": (q.get("quality") or {}).get("resolution")} for q in r["qualities"] or []]
        return {"qualities": [q for q in quals if q["id"] is not None],
                "languages": [{"id": x.get("id"), "name": x.get("name")} for x in r["languages"] or [] if x.get("id") is not None]}

    def _import_file(self, f: dict) -> dict[str, Any]:
        raise NotImplementedError

    async def manual_import(self, files: list[dict], import_mode: str) -> dict[str, Any]:
        if import_mode not in ("auto", "move", "copy"):
            raise ConnectorError("config", "Import mode must be auto, move or copy")
        allowed = self.memo.get("scan_paths", (0, {}))[1]
        now = time.monotonic()
        bad = [f.get("path") for f in files if now - allowed.get(f.get("path") or "", -1e9) > self.SCAN_TTL]
        if bad:
            raise ConnectorError("config", f"Scan the folder again before importing ({len(bad)} file(s) not from a recent scan)")
        payload = [self._import_file(f) for f in files]
        cmd = await self.request("POST", f"{self.api_prefix}/command",
                                 json={"name": "ManualImport", "importMode": import_mode, "files": payload})
        self.memo.pop("library", None)
        return self._command(cmd)

    async def set_monitored(self, ids: list[int], monitored: bool) -> None:
        await self.request("PUT", f"{self.library_path}/editor", json={self.editor_ids_key: ids, "monitored": monitored})
        self.memo.pop("library", None)




def _quality(q: dict | None) -> dict | None:
    """Pass the *arr quality model through, normalizing to {quality:{id,name}, revision}."""
    if not q:
        return None
    inner = q.get("quality") or {}
    return {"quality": {"id": inner.get("id"), "name": inner.get("name")},
            "revision": q.get("revision") or {"version": 1, "real": 0, "isRepack": False}}


def scan_common(x: dict) -> dict[str, Any]:
    q = x.get("quality") or {}
    return {
        "id": x.get("id"), "path": x.get("path"), "relative_path": x.get("relativePath") or x.get("name"),
        "folder_name": x.get("folderName"), "size": x.get("size"), "release_group": x.get("releaseGroup"),
        "quality": _quality(q), "quality_name": (q.get("quality") or {}).get("name"),
        "languages": [{"id": lang.get("id"), "name": lang.get("name")} for lang in x.get("languages") or []],
        "download_id": x.get("downloadId"), "indexer_flags": x.get("indexerFlags") or 0,
        "rejections": [{"reason": r.get("reason"), "type": r.get("type")} for r in x.get("rejections") or []],
    }


def import_common(f: dict) -> dict[str, Any]:
    if not f.get("path"):
        raise ConnectorError("config", "Every file needs a path")
    if not f.get("quality"):
        raise ConnectorError("config", f"Choose a quality for {f.get('path')}")
    return {"path": f["path"], "folderName": f.get("folder_name"), "quality": _quality(f["quality"]),
            "languages": f.get("languages") or [], "releaseGroup": f.get("release_group"),
            "downloadId": f.get("download_id"), "indexerFlags": f.get("indexer_flags") or 0}


HISTORY_KINDS = {"grabbed": "grabbed", "downloadFolderImported": "imported", "downloadFailed": "failed",
                 "movieFileDeleted": "deleted", "episodeFileDeleted": "deleted", "downloadIgnored": "ignored"}


def _history_detail(kind: str, h: dict) -> str:
    d = h.get("data") or {}
    q = ((h.get("quality") or {}).get("quality") or {}).get("name")
    if kind == "grabbed":
        bits = [d.get("indexer") and f"from {d['indexer']}", d.get("downloadClientName") or d.get("downloadClient"), q]
        return " · ".join(b for b in bits if b)
    if kind == "imported":
        dest = (d.get("importedPath") or "").rsplit("/", 1)[-1]
        return " · ".join(b for b in (q, dest) if b)
    if kind == "failed":
        return mask_secrets(str(d.get("message") or "Download failed"))
    return h.get("sourceTitle") or ""


def _replaced(h: dict) -> dict:
    """Of a deleted file: whether an upgrade took its place, and what quality it was."""
    return {"upgrade": str((h.get("data") or {}).get("reason") or "").lower() == "upgrade",
            "quality": ((h.get("quality") or {}).get("quality") or {}).get("name")}


class TimelineMixin:
    """History / lookup ops used by the Media Timeline, global search and activity feed."""

    async def find_by_ids(self: Any, tmdb: int | None = None, tvdb: int | None = None, imdb: str | None = None,
                          title: str | None = None, year: int | None = None) -> dict | None:
        lib = await self.library()
        for key, val in (("tmdb_id", tmdb), ("tvdb_id", tvdb), ("imdb_id", imdb)):
            if val:
                hit = next((x for x in lib if x.get(key) and str(x.get(key)) == str(val)), None)
                if hit:
                    return hit
        if title:
            t = title.strip().lower()
            return next((x for x in lib if (x.get("title") or "").lower() == t and (not year or not x.get("year") or x["year"] == year)), None)
        return None

    async def history_events(self: Any, item_id: int) -> list[dict]:
        rows = await self.get(self.history_path, params={self.history_param: item_id, **self.history_extra})
        out = []
        for h in rows or []:
            kind = HISTORY_KINDS.get(h.get("eventType") or "")
            if not kind:
                continue
            label = self._history_label(h)
            ev = event(h.get("date"), kind, label, _history_detail(kind, h), path=f"library?item={item_id}")
            ev["download_id"] = h.get("downloadId")
            if kind == "failed":
                ev["reasons"] = explain_all([ev["detail"]], self.meta.name)
            if kind == "deleted":
                ev.update(_replaced(h))
            ev["indexer"] = (h.get("data") or {}).get("indexer")
            ev["client"] = (h.get("data") or {}).get("downloadClientName") or (h.get("data") or {}).get("downloadClient")
            out.append(ev)
        return sorted(out, key=lambda e: e["ts"] or "")

    # ---- deleting a title everywhere (services/removal.py) ----
    async def owned(self: Any, r: dict) -> dict | None:
        """The title with exactly these ids as it is now: its files, and every download it ever asked for."""
        self.memo.pop("library", None)
        it = next((x for x in await self.library() if same_title(r, {"tmdb": x.get("tmdb_id"), "tvdb": x.get("tvdb_id"), "imdb": x.get("imdb_id")}, self.kind)), None)
        if not it:
            return None
        hist, queue = await self.get(self.history_path, params={self.history_param: it["id"]}), await self.queue_for(it["id"])
        try:
            bin_ = (await self.get(f"{self.api_prefix}/config/mediamanagement") or {}).get("recycleBin") or None
        except ConnectorError:
            bin_ = None
        return {"id": it["id"], "title": it.get("title"), "year": it.get("year"), "path": it.get("path"), "size": it.get("size"), "recycle_bin": bin_,
                "ids": {"tmdb": it.get("tmdb_id"), "tvdb": it.get("tvdb_id"), "imdb": it.get("imdb_id")},
                "importing": any(q.get("tracked_state") == "importing" for q in queue),
                "downloads": list(dict.fromkeys(d for d in (h.get("downloadId") for h in [*(hist or []), *({"downloadId": q.get("download_id")} for q in queue)]) if d))}

    async def titles_of_download(self: Any, download_id: str) -> set[tuple[str, int]]:
        """Which titles a download brought something for."""
        did = download_id.upper() if HASH_RE.match(download_id) else download_id  # torrents are kept in capitals, SABnzbd's ids as they are
        data = await self.get(f"{self.api_prefix}/history", params={"page": 1, "pageSize": 500, "downloadId": did})
        found = {h.get(self.media_key) for h in (data or {}).get("records") or [] if (h.get("downloadId") or "").lower() == did.lower()}
        queue = await self.memoized("queue-titles", 10, self.queue)  # asked for every download of a title, one after the other
        found |= {q.get("media_id") for q in queue["items"] if (q.get("download_id") or "").lower() == did.lower()}
        return {(self.kind, i) for i in found if i}

    async def remove_title(self: Any, item_id: int, exclude: bool) -> None:
        """Delete a title with its folder, and keep import lists from adding it again if asked."""
        path = (await self.get(f"{self.library_path}/{int(item_id)}") or {}).get("path")
        await self.request("DELETE", f"{self.library_path}/{int(item_id)}", expect_json=False, timeout=60,
                           params={"deleteFiles": "true", self.exclusion_param: str(bool(exclude)).lower()})
        self.forget_files()
        # it answers before the files are gone, and only its log says when that didn't work
        for _ in range(self.FOLDER_CHECKS):
            if not path or not await self._folder_there(path):
                return
            await asyncio.sleep(1)
        raise ConnectorError("bad_response", f"{self.meta.name} took it out of the library, but {path} is still on the disk. It may still be deleting it, or it isn't allowed to.")

    # ---- Statistics ----
    async def _all_files(self: Any) -> list[dict]:
        raise NotImplementedError

    async def file_qualities(self: Any) -> dict[int, dict[str, int]]:
        """How many files there are of each resolution (0: not known), and how much they take. Looked up at most once an hour."""
        async def load() -> dict[int, dict[str, int]]:
            out: dict[int, dict[str, int]] = {}
            for f in await self._all_files():
                res = int(((f.get("quality") or {}).get("quality") or {}).get("resolution") or 0)
                b = out.setdefault(res, {"files": 0, "size": 0})
                b["files"] += 1
                b["size"] += f.get("size") or 0
            return out
        return await self.memoized("file-qualities", 3600, load)

    async def imports_since(self: Any, since: str) -> list[str]:
        """When each download came in, upgrades included. The app forgets this for titles that were deleted from it."""
        rows = await self.memoized(f"imports:{since}", 900, lambda: self.get(f"{self.api_prefix}/history/since", params={"date": since, "eventType": "downloadFolderImported"}))
        return [h["date"] for h in rows or [] if h.get("eventType") == "downloadFolderImported" and h.get("date")]

    # ---- deleting only files (services/removal.py) ----
    file_resource: str  # "moviefile" / "episodefile"

    async def owned_files(self: Any, item_id: int, episode_ids: list[int] | None = None) -> dict[str, Any]:
        """A title's files as they are now (of some episodes, or all of them), and what else has to do with them."""
        raw = await self.get(f"{self.library_path}/{int(item_id)}")
        files = await self._owned_files(raw, set(episode_ids) if episode_ids is not None else None)
        parts = {w["id"] for f in files for w in f["parts"]}
        mine = lambda episode: self.kind == "movie" or episode in parts  # noqa: E731
        hist, queue = await self.get(self.history_path, params={self.history_param: raw["id"]}), await self.queue_for(raw["id"])
        queue = [q for q in queue if mine(q.get("episode_id"))]
        new = {(q.get("download_id") or "").lower() for q in queue if q.get("tracked_state") != "imported"}  # not where these files came from
        try:
            bin_ = (await self.get(f"{self.api_prefix}/config/mediamanagement") or {}).get("recycleBin") or None
        except ConnectorError:
            bin_ = None
        for f in files:
            f["release"] = came_from(f, hist or [])
        return {"title": raw.get("title"), "year": raw.get("year"), "path": raw.get("path"), "recycle_bin": bin_, "files": files, "listens": self._listens(raw),
                "title_monitored": bool(raw.get("monitored")),
                "ids": {"tmdb": raw.get("tmdbId"), "tvdb": raw.get("tvdbId"), "imdb": raw.get("imdbId")},
                "importing": any(q.get("tracked_state") == "importing" for q in queue), "coming": bool(new),
                "downloads": list(dict.fromkeys(i for i in ((h.get("downloadId") or "").lower() for h in hist or [] if mine(h.get("episodeId"))) if i and i not in new))}

    async def _owned_files(self: Any, raw: dict, episode_ids: set[int] | None) -> list[dict[str, Any]]:
        """[{"id", "name", "path", "size", "parts": [{"id", "label", "season", "monitored"}]}]: a file can hold more than one episode."""
        raise NotImplementedError

    def _listens(self: Any, raw: dict) -> bool:
        """Whether a search the app starts by itself does anything for a part of this title that's monitored."""
        raise NotImplementedError

    async def monitor_parts(self: Any, ids: list[int], monitored: bool) -> None:
        """Turn monitoring of episodes (Sonarr) or movies (Radarr) on or off."""
        raise NotImplementedError

    async def delete_file(self: Any, file_id: int) -> None:
        await self.request("DELETE", f"{self.api_prefix}/{self.file_resource}/{int(file_id)}", expect_json=False, timeout=60)

    def forget_files(self: Any) -> None:
        for k in [k for k in self.memo if k in ("library", "movies", "series") or k.startswith("files:")]:
            self.memo.pop(k, None)

    FOLDER_CHECKS = 20

    async def _folder_there(self: Any, path: str) -> bool:
        clean = path.rstrip("/\\")
        parent = clean[:max(clean.rfind("/"), clean.rfind("\\")) + 1]
        try:
            data = await self.get(f"{self.api_prefix}/filesystem", params={"path": parent, "includeFiles": "false"})
        except ConnectorError:
            return False  # it can't be checked, so there's nothing to say about it
        return any((d.get("path") or "").rstrip("/\\") == clean for d in (data or {}).get("directories") or [])

    async def searching_for(self: Any, item_id: int, wanted: bool) -> dict | None:
        """A search command Sonarr/Radarr is running (or has queued) right now that covers this item.

        Matches item searches by id (SeriesSearch/SeasonSearch/MoviesSearch/EpisodeSearch) and, when the item
        still wants files, the app-wide Missing/Cutoff-unmet searches. RSS sync is not counted: it is passive."""
        cmds = await self.get(f"{self.api_prefix}/command")
        live = [c for c in cmds or [] if str(c.get("status") or "").lower() in ("queued", "started")]
        episode_cmds = [c for c in live if c.get("name") == "EpisodeSearch"]
        episode_ids: set[int] = set()
        if episode_cmds and self.kind == "series":
            eps = await self.get(f"{self.api_prefix}/episode", params={"seriesId": item_id})
            episode_ids = {e.get("id") for e in eps or []}
        for c in live:
            name, body = c.get("name") or "", c.get("body") or {}
            ids = set(body.get("movieIds") or []) | ({body["seriesId"]} if body.get("seriesId") is not None else set())
            hit = (name in ("SeriesSearch", "SeasonSearch", "MoviesSearch") and item_id in ids) or \
                  (name == "EpisodeSearch" and episode_ids & set(body.get("episodeIds") or [])) or \
                  (wanted and name in ("MissingEpisodeSearch", "CutoffUnmetEpisodeSearch", "MissingMoviesSearch", "CutoffUnmetMoviesSearch"))
            if hit:
                return {"name": name, "status": str(c.get("status")).lower(), "started": c.get("started") or c.get("queued"),
                        "message": mask_secrets(c.get("message"))}
        return None

    async def queue_for(self: Any, item_id: int) -> list[dict]:
        q = await self.queue()
        return [i for i in q["items"] if i.get("media_id") == item_id]

    async def files_for(self: Any, item: dict) -> dict[int, dict]:
        """What's on disk for a title, by episode id (Sonarr) or movie id (Radarr): {"quality", "size", "file"}."""
        raise NotImplementedError

    async def files_by_id(self: Any, media_id: int) -> dict[int, dict]:
        """files_for, when only the title's id is known."""
        return await self.files_for({"id": media_id})

    async def activity(self: Any, limit: int = 25) -> list[dict]:
        data = await self.get(f"{self.api_prefix}/history", params={"page": 1, "pageSize": limit, "sortKey": "date",
                                                                   "sortDirection": "descending", **self.activity_extra})
        out = []
        for h in (data or {}).get("records") or []:
            kind = HISTORY_KINDS.get(h.get("eventType") or "")
            if not kind:
                continue
            media_id = h.get(self.media_key)
            ev = event(h.get("date"), kind, self._history_label(h), _history_detail(kind, h),
                       path=f"library?item={media_id}" if media_id else None, timeline=self._history_ref(h))
            ev["image"] = self.poster((h.get("series") or h.get("movie") or {}).get("images"), media_id)
            ev["media_id"], ev["episode_id"] = media_id, h.get("episodeId")
            if kind == "failed":
                ev["reasons"] = explain_all([ev["detail"]], self.meta.name)
            if kind == "deleted":
                ev.update(_replaced(h))
            out.append(ev)
        return out

    async def search(self: Any, q: str) -> list[dict]:
        needle = q.strip().lower()
        hits = [x for x in await self.library() if needle in (x.get("title") or "").lower()]
        hits.sort(key=lambda x: (not (x.get("title") or "").lower().startswith(needle), x.get("sort_title") or ""))
        return [{"title": x["title"], "subtitle": " · ".join(str(b) for b in (x.get("year"), "monitored" if x.get("monitored") else "not monitored",
                 "downloaded" if x.get("has_file") and not x.get("missing") else ("missing" if x.get("missing") else None)) if b),
                 "image": x.get("poster"), "path": f"library?item={x['id']}",
                 "timeline": ref(self.kind, x.get("title"), x.get("tmdb_id"), x.get("tvdb_id"), x.get("imdb_id"), x.get("year"))} for x in hits[:8]]
