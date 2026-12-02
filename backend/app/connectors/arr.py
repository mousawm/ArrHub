"""Shared base for Servarr apps (Sonarr, Radarr, Prowlarr) – X-Api-Key + /api/vN."""
from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from .base import BaseConnector, ConnectorError


class ServarrConnector(BaseConnector):
    api_prefix: ClassVar[str] = "/api/v3"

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


# ---- shared Servarr summary helpers -------------------------------------------------
ATTENTION_STATUSES = {"warning", "error"}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def summarize_health(items: Any) -> list[dict]:
    if not isinstance(items, list):
        return []
    return [{"type": h.get("type"), "source": h.get("source"), "message": h.get("message"), "wiki_url": h.get("wikiUrl")}
            for h in items if h.get("type") in ("warning", "error")]


def summarize_queue(q: Any) -> dict:
    if not isinstance(q, dict):
        return {"total": None, "attention": None, "attention_items": []}
    records = q.get("records") or []
    bad = [r for r in records if (r.get("trackedDownloadStatus") or "").lower() in ATTENTION_STATUSES
           or (r.get("trackedDownloadState") or "") in ("importBlocked", "failedPending")]
    return {
        "total": q.get("totalRecords", len(records)),
        "attention": len(bad),
        "attention_items": [{"title": r.get("title"), "state": r.get("trackedDownloadState"),
                             "message": "; ".join(m for s in (r.get("statusMessages") or []) for m in (s.get("messages") or []))[:300]}
                            for r in bad[:5]],
    }


def summarize_storage(roots: Any, disks: Any) -> list[dict]:
    """Free space for the disks that actually hold root folders."""
    if not isinstance(roots, list):
        return []
    disks = disks if isinstance(disks, list) else []
    out: dict[str, dict] = {}
    for r in roots:
        path = r.get("path") or ""
        match = max((d for d in disks if path.startswith(d.get("path") or "\0")), key=lambda d: len(d.get("path") or ""), default=None)
        free = (match or {}).get("freeSpace", r.get("freeSpace"))
        total = (match or {}).get("totalSpace", r.get("totalSpace"))
        key = (match or {}).get("path") or path
        out[key] = {"path": path, "free": free, "total": total}
    return list(out.values())


async def servarr_common(c: Any) -> dict:
    """Health, queue and storage: identical endpoints in Sonarr and Radarr v3."""
    return await c.soft(
        health=c.get(f"{c.api_prefix}/health"),
        queue=c.get(f"{c.api_prefix}/queue", params={"page": 1, "pageSize": 50}),
        roots=c.get(f"{c.api_prefix}/rootfolder"),
        disks=c.get(f"{c.api_prefix}/diskspace"),
    )
