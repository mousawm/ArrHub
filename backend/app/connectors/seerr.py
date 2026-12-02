from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In Seerr: Settings → General → API Key (copy the key shown there)."


class SeerrConnector(BaseConnector):
    meta = ConnectorMeta(
        type="seerr", name="Seerr", description="Media requests for Jellyfin/Plex (formerly Jellyseerr/Overseerr).",
        section="requests", default_port=5055, accent="#6366f1", icon="inbox", auth_method="X-Api-Key header",
        api_version="v1", docs_url="https://docs.seerr.dev/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_requests=True, has_library=True),
    )

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-Api-Key": str(self.creds.get("api_key", ""))}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        status = await self.get("/api/v1/status")  # public
        if not isinstance(status, dict) or "version" not in status:
            raise ConnectorError("bad_response", "Response does not look like Seerr/Overseerr")
        counts = await self.get("/api/v1/request/count")  # requires a valid key
        return status.get("version"), {
            "update_available": status.get("updateAvailable"),
            "pending_requests": counts.get("pending") if isinstance(counts, dict) else None,
        }

    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            count=self.get("/api/v1/request/count"),
            latest=self.get("/api/v1/request", params={"take": 3, "skip": 0, "sort": "added", "filter": "all"}),
        )
        c = r["count"] if isinstance(r["count"], dict) else {}
        latest = []
        for q in (r["latest"] or {}).get("results", []) if isinstance(r["latest"], dict) else []:
            media = q.get("media") or {}
            latest.append({
                "id": q.get("id"), "type": q.get("type"), "status": REQUEST_STATUS.get(q.get("status"), "unknown"),
                "media_status": MEDIA_STATUS.get(media.get("status"), "unknown"),
                "requested_by": (q.get("requestedBy") or {}).get("displayName"), "created_at": q.get("createdAt"),
                "tmdb_id": media.get("tmdbId"), "tvdb_id": media.get("tvdbId"),
            })
        return {k: c.get(k) for k in ("total", "pending", "approved", "processing", "available", "declined")} | {"latest": latest}


REQUEST_STATUS = {1: "pending", 2: "approved", 3: "declined", 4: "failed", 5: "completed"}
MEDIA_STATUS = {1: "unknown", 2: "pending", 3: "processing", 4: "partially available", 5: "available", 6: "blocklisted", 7: "deleted"}
