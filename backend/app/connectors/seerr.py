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
