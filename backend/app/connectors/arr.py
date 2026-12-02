"""Shared base for Servarr apps (Sonarr, Radarr, Prowlarr) – X-Api-Key + /api/vN."""
from __future__ import annotations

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
