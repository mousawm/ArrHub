"""Sonarr/Radarr operations behind ArrHub's generic app API (status, queue, library, actions).

Shared logic lives here; the subclasses only declare the differences (series vs movie).
Every write is an allow-listed command or editor call; nothing arbitrary is proxied.
"""
from __future__ import annotations

import re
import time
from typing import Any, ClassVar

from .arr import ServarrConnector, summarize_storage
from .base import ConnectorError

LOG_LEVELS = {"warn", "error", "fatal"}
POSTER_RE = re.compile(r"/MediaCover/(\d+)/poster(?:-\d+)?\.jpg")


def progress(size: float | None, left: float | None) -> float | None:
    if not size:
        return None
    return round(max(0.0, min(100.0, 100.0 * (size - (left or 0)) / size)), 1)


def messages(r: dict) -> list[str]:
    out = [m for s in (r.get("statusMessages") or []) for m in (s.get("messages") or [])]
    if r.get("errorMessage"):
        out.insert(0, r["errorMessage"])
    return out


class MediaArrConnector(ServarrConnector):
    kind: ClassVar[str]               # "series" | "movie"
    library_path: ClassVar[str]
    editor_ids_key: ClassVar[str]
    # semantic action -> (command name, how to pass ids: None | "seriesId" | "movieIds" ...)
    COMMANDS: ClassVar[dict[str, tuple[str, str | None]]]
    ITEM_COMMANDS: ClassVar[dict[str, tuple[str, str]]]

    # ---- status ------------------------------------------------------------
    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(
            status=self.get(f"{self.api_prefix}/system/status"),
            health=self.get(f"{self.api_prefix}/health"),
            disks=self.get(f"{self.api_prefix}/diskspace"),
            roots=self.get(f"{self.api_prefix}/rootfolder"),
            logs=self.get(f"{self.api_prefix}/log", params={"page": 1, "pageSize": 100, "sortKey": "time", "sortDirection": "descending"}),
            updates=self.get(f"{self.api_prefix}/update"),
        )
        st = r["status"] or {}
        logs = (r["logs"] or {}).get("records") or [] if isinstance(r["logs"], dict) else []
        updates = r["updates"] if isinstance(r["updates"], list) else []
        available = next((u for u in updates if u.get("installable") and not u.get("installed")), None)
        installed = next((u for u in updates if u.get("installed")), None)
        return {
            "system": {k: st.get(k) for k in ("version", "branch", "osName", "osVersion", "isDocker", "runtimeVersion",
                                               "databaseType", "startTime", "appData", "urlBase", "authentication", "instanceName")},
            "health": [{"type": h.get("type"), "source": h.get("source"), "message": h.get("message"), "wiki_url": h.get("wikiUrl")}
                       for h in (r["health"] or [])] if isinstance(r["health"], list) else None,
            "disks": [{"path": d.get("path"), "label": d.get("label"), "free": d.get("freeSpace"), "total": d.get("totalSpace")}
                      for d in (r["disks"] or [])] if isinstance(r["disks"], list) else None,
            "root_folders": summarize_storage(r["roots"], r["disks"]),
            "logs": [{"time": x.get("time"), "level": (x.get("level") or "").lower(), "logger": x.get("logger"),
                      "message": x.get("message"), "exception": (x.get("exception") or "")[:2000]}
                     for x in logs if (x.get("level") or "").lower() in LOG_LEVELS][:30],
            "update": {"available": available.get("version") if available else None,
                       "installed": installed.get("version") if installed else st.get("version")},
            "_partial": self.partial_errors or None,
        }

    async def logs(self, page_size: int = 200) -> list[dict[str, Any]]:
        data = await self.get(f"{self.api_prefix}/log", params={"page": 1, "pageSize": min(page_size, 500), "sortKey": "time", "sortDirection": "descending"})
        return [{"time": x.get("time"), "level": (x.get("level") or "").lower(), "logger": x.get("logger"),
                 "message": x.get("message"), "exception": (x.get("exception") or "")[:4000]} for x in (data or {}).get("records") or []]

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
            items.append({
                "id": r.get("id"), "release": r.get("title"), "media_title": media, "label": label, "media_id": media_id,
                "quality": ((r.get("quality") or {}).get("quality") or {}).get("name"),
                "languages": [lang.get("name") for lang in (r.get("languages") or []) if lang.get("name")],
                "size": r.get("size"), "size_left": r.get("sizeleft"), "progress": progress(r.get("size"), r.get("sizeleft")),
                "time_left": r.get("timeleft"), "eta": r.get("estimatedCompletionTime"),
                "status": (r.get("status") or "").lower(), "tracked_status": tds, "tracked_state": state,
                "attention": tds in ("warning", "error") or state in ("importBlocked", "failedPending"),
                "messages": messages(r), "protocol": r.get("protocol"), "client": r.get("downloadClient"),
                "download_id": r.get("downloadId"), "indexer": r.get("indexer"), "output_path": r.get("outputPath"),
                "added": r.get("added"),
            })
        return {"total": data.get("totalRecords", len(items)), "items": items}

    async def queue_remove(self, ids: list[int], remove_from_client: bool, blocklist: bool, skip_redownload: bool) -> None:
        await self.request("DELETE", f"{self.api_prefix}/queue/bulk", expect_json=False, json={"ids": ids},
                           params={"removeFromClient": str(remove_from_client).lower(), "blocklist": str(blocklist).lower(),
                                   "skipRedownload": str(skip_redownload).lower()})

    async def queue_grab(self, ids: list[int]) -> None:
        await self.request("POST", f"{self.api_prefix}/queue/grab/bulk", expect_json=False, json={"ids": ids})

    # ---- commands ------------------------------------------------------------
    async def run_action(self, action: str, ids: list[int] | None = None) -> dict[str, Any]:
        if ids:
            if action not in self.ITEM_COMMANDS:
                raise ConnectorError("config", f"Unsupported item action '{action}'")
            name, key = self.ITEM_COMMANDS[action]
            body: dict[str, Any] = {"name": name, key: ids if key.endswith("Ids") else ids[0]}
        else:
            if action not in self.COMMANDS:
                raise ConnectorError("config", f"Unsupported action '{action}'")
            body = {"name": self.COMMANDS[action][0]}
        cmd = await self.request("POST", f"{self.api_prefix}/command", json=body)
        return self._command(cmd)

    async def command_status(self, cid: int) -> dict[str, Any]:
        return self._command(await self.get(f"{self.api_prefix}/command/{cid}"))

    @staticmethod
    def _command(c: dict) -> dict[str, Any]:
        return {"id": c.get("id"), "name": c.get("name"), "status": c.get("status"), "result": c.get("result"),
                "message": c.get("message") or (c.get("body") or {}).get("completionMessage"),
                "queued": c.get("queued"), "started": c.get("started"), "ended": c.get("ended")}

    # ---- library -------------------------------------------------------------
    def poster(self, images: list[dict] | None) -> str | None:
        for img in images or []:
            if img.get("coverType") == "poster":
                m = POSTER_RE.search(img.get("url") or "")
                if m:
                    return f"/MediaCover/{m.group(1)}/poster-250.jpg"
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
