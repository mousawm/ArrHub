"""Shared base for Servarr apps (Sonarr, Radarr, Prowlarr) – X-Api-Key + /api/vN."""
from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from ..reasons import explain_all
from ..redact import mask_secrets
from .base import BaseConnector, ConnectorError


LOG_LEVELS = {"warn", "error", "fatal"}


class ServarrConnector(BaseConnector):
    """Shared by Sonarr, Radarr and Prowlarr: status, logs and allow-listed commands."""
    api_prefix: ClassVar[str] = "/api/v3"
    STATUS_STORAGE: ClassVar[bool] = True  # Prowlarr has no root folders / disk space
    # semantic action -> (command name, id parameter); item actions take ids
    COMMANDS: ClassVar[dict[str, tuple[str, str | None]]] = {}
    ITEM_COMMANDS: ClassVar[dict[str, tuple[str, str]]] = {}

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-Api-Key": str(self.creds.get("api_key", ""))}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        data = await self.get(f"{self.api_prefix}/system/status")
        if not isinstance(data, dict) or "version" not in data:
            raise ConnectorError("bad_response", "Response does not look like a Servarr system status")
        app = (data.get("appName") or "").lower()
        if app and app != self.meta.type:
            raise ConnectorError("bad_response", f"This looks like {data.get('appName')}, not {self.meta.name}")
        return data.get("version"), {
            "app_name": data.get("appName"), "instance_name": data.get("instanceName"),
            "branch": data.get("branch"), "os": data.get("osName"), "is_docker": data.get("isDocker"),
            "url_base": data.get("urlBase"),
        }

    # ---- status ------------------------------------------------------------
    async def app_status(self) -> dict[str, Any]:
        storage = {"disks": self.get(f"{self.api_prefix}/diskspace"), "roots": self.get(f"{self.api_prefix}/rootfolder")} if self.STATUS_STORAGE else {}
        r = await self.soft(
            status=self.get(f"{self.api_prefix}/system/status"),
            health=self.get(f"{self.api_prefix}/health"),
            **storage,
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
            "health": [{"type": h.get("type"), "source": h.get("source"), "message": mask_secrets(h.get("message")), "wiki_url": h.get("wikiUrl")}
                       for h in (r["health"] or [])] if isinstance(r["health"], list) else None,
            "disks": [{"path": d.get("path"), "label": d.get("label"), "free": d.get("freeSpace"), "total": d.get("totalSpace")}
                      for d in (r.get("disks") or [])] if isinstance(r.get("disks"), list) else None,
            "root_folders": summarize_storage(r.get("roots"), r.get("disks")),
            "logs": [{"time": x.get("time"), "level": (x.get("level") or "").lower(), "logger": x.get("logger"),
                      "message": mask_secrets(x.get("message")), "exception": mask_secrets(x.get("exception") or "")[:2000]}
                     for x in logs if (x.get("level") or "").lower() in LOG_LEVELS][:30],
            "update": {"available": available.get("version") if available else None,
                       "installed": installed.get("version") if installed else st.get("version"),
                       **self._update_mechanism(st, available)},
            "_partial": self.partial_errors or None,
        }

    # ---- self-update -----------------------------------------------------------
    # Servarr apps can only update themselves with their built-in updater (or a configured script). Docker images,
    # distro packages and similar installs report another mechanism and must be updated from outside.
    SELF_UPDATE_MECHANISMS: ClassVar[set[str]] = {"builtin", "script"}

    @classmethod
    def _update_mechanism(cls, st: dict, available: dict | None) -> dict[str, Any]:
        mech = str(st.get("packageUpdateMechanism") or "").strip()
        self_update = (mech.lower() in cls.SELF_UPDATE_MECHANISMS) if mech else not st.get("isDocker")
        if st.get("isDocker"):
            self_update = False
        why = None
        if available and not self_update:
            why = (st.get("packageUpdateMechanismMessage")
                   or ("This app runs in Docker: update it by pulling the new image and recreating the container."
                       if st.get("isDocker") or mech.lower() == "docker"
                       else f"This install is updated by {mech or 'an external package manager'}, not by the app itself."))
        return {"mechanism": mech or None, "can_install": bool(available) and self_update, "blocked_reason": why}

    async def install_update(self) -> dict[str, Any]:
        """Start the app's built-in updater for the newest installable version (the same as System → Updates →
        Install Latest). The app downloads the update, then restarts itself."""
        st, updates = await self.get(f"{self.api_prefix}/system/status"), await self.get(f"{self.api_prefix}/update")
        available = next((u for u in updates or [] if u.get("installable") and not u.get("installed")), None)
        if not available:
            raise ConnectorError("config", f"{self.meta.name} reports no installable update")
        mech = self._update_mechanism(st or {}, available)
        if not mech["can_install"]:
            raise ConnectorError("config", mech["blocked_reason"] or f"{self.meta.name} can't update itself")
        # installMajorUpdate: newer Servarr versions skip major upgrades unless asked explicitly; older ones ignore it.
        cmd = await self.request("POST", f"{self.api_prefix}/command", json={"name": "ApplicationUpdate", "installMajorUpdate": True})
        return {"command": self._command(cmd), "from_version": (st or {}).get("version"), "to_version": available.get("version")}

    async def logs(self, page_size: int = 200) -> list[dict[str, Any]]:
        data = await self.get(f"{self.api_prefix}/log", params={"page": 1, "pageSize": min(page_size, 500), "sortKey": "time", "sortDirection": "descending"})
        return [{"time": x.get("time"), "level": (x.get("level") or "").lower(), "logger": x.get("logger"),
                 "message": mask_secrets(x.get("message")), "exception": mask_secrets(x.get("exception") or "")[:4000]} for x in (data or {}).get("records") or []]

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
                "message": mask_secrets(c.get("message") or (c.get("body") or {}).get("completionMessage")),
                "queued": c.get("queued"), "started": c.get("started"), "ended": c.get("ended")}


# ---- shared Servarr summary helpers -------------------------------------------------
ATTENTION_STATUSES = {"warning", "error"}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def summarize_health(items: Any) -> list[dict]:
    if not isinstance(items, list):
        return []
    return [{"type": h.get("type"), "source": h.get("source"), "message": mask_secrets(h.get("message")), "wiki_url": h.get("wikiUrl")}
            for h in items if h.get("type") in ("warning", "error")]


def messages(r: dict) -> list[str]:
    """What the app says about a queue item. A status message is {title: file, messages: [...]}, or only a title when the
    problem is about the whole download ("One or more episodes expected in this release were not imported…")."""
    out = [r["errorMessage"]] if r.get("errorMessage") else []
    for s in r.get("statusMessages") or []:
        out += s.get("messages") or ([s["title"]] if s.get("title") else [])
    return list(dict.fromkeys(mask_secrets(m) for m in out if m))


def summarize_queue(q: Any, app: str = "The app") -> dict:
    if not isinstance(q, dict):
        return {"total": None, "attention": None, "attention_items": []}
    records = q.get("records") or []
    bad = [r for r in records if (r.get("trackedDownloadStatus") or "").lower() in ATTENTION_STATUSES
           or (r.get("trackedDownloadState") or "") in ("importBlocked", "failedPending")]
    return {
        "total": q.get("totalRecords", len(records)),
        "attention": len(bad),
        "attention_items": [{"title": r.get("title"), "state": r.get("trackedDownloadState"),
                             "message": "; ".join(messages(r))[:300], "reasons": explain_all(messages(r), app)}
                            for r in bad[:5]],
    }


def inside(path: str, folder: str) -> bool:
    """Whether path is folder or lies in it. "/data2" isn't in "/data"."""
    path, folder = (x.replace("\\", "/").rstrip("/") + "/" for x in (path, folder))
    return path.startswith(folder)


def folders_in_use(roots: list[dict], library: list[tuple[str, bool]]) -> list[dict]:
    """The root folders that hold media, from (title's path, has files). A folder that was added once and never used
    says nothing about the media disks. Before anything is stored: those with titles, or else all of them."""
    stored, assigned = set(), set()
    for path, has_files in library:
        root = max((r.get("path") or "" for r in roots if r.get("path") and inside(path, r["path"])), key=len, default=None)
        if root:
            assigned.add(root)
            if has_files:
                stored.add(root)
    keep = stored or assigned
    return [r for r in roots if r.get("path") in keep] if keep else roots


def summarize_storage(roots: Any, disks: Any, library: list[tuple[str, bool]] | None = None) -> list[dict]:
    """Free space for the disks that actually hold root folders (with a library: only the folders media is stored in).

    The app says how much is free at each root folder, but only its disk list has the total. That list can miss a disk
    (some container mounts), and then the best match is the system disk: a different free space gives that away."""
    if not isinstance(roots, list):
        return []
    disks = disks if isinstance(disks, list) else []
    roots = folders_in_use(roots, library or [])
    out: dict[str, dict] = {}
    for r in roots:
        path = r.get("path") or ""
        match = max((d for d in disks if d.get("path") and inside(path, d["path"])), key=lambda d: len(d["path"]), default=None) or {}
        free = r.get("freeSpace")
        if free is None:
            free = match.get("freeSpace")
        elif match and abs(free - (match.get("freeSpace") or 0)) > 0.01 * (match.get("totalSpace") or 0):
            match = {}
        out[match.get("path") or path] = {"path": path, "free": free, "total": match.get("totalSpace", r.get("totalSpace"))}
    return list(out.values())


async def servarr_common(c: Any) -> dict:
    """Health, queue and storage: identical endpoints in Sonarr and Radarr v3."""
    return await c.soft(
        health=c.get(f"{c.api_prefix}/health"),
        queue=c.get(f"{c.api_prefix}/queue", params={"page": 1, "pageSize": 50}),
        roots=c.get(f"{c.api_prefix}/rootfolder"),
        disks=c.get(f"{c.api_prefix}/diskspace"),
    )
