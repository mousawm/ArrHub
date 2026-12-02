from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, api_key_field

WHERE = "In Jellyfin: Dashboard → Advanced → API Keys → '+' to create a key named ArrHub."


class JellyfinConnector(BaseConnector):
    meta = ConnectorMeta(
        type="jellyfin", name="Jellyfin", description="Free software media server.",
        section="requests", default_port=8096, accent="#a855f7", icon="play-circle",
        auth_method="Authorization: MediaBrowser Token", api_version="10.x", docs_url="https://api.jellyfin.org/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_sessions=True, has_library=True, has_logs=True),
        feature_toggles=[FeatureToggle(key="allow_stop_playback", label="Allow stopping playback / sending messages",
                                       help="Lets ArrHub stop a user's stream.", danger=True)],
    )

    def default_headers(self) -> dict[str, str]:
        key = str(self.creds.get("api_key", ""))
        return {**super().default_headers(),
                "Authorization": f'MediaBrowser Client="ArrHub", Device="ArrHub", DeviceId="arrhub", Version="1.0", Token="{key}"'}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        info = await self.get("/System/Info")
        if not isinstance(info, dict) or "Version" not in info:
            raise ConnectorError("bad_response", "Response does not look like Jellyfin")
        return info.get("Version"), {
            "server_name": info.get("ServerName"), "os": info.get("OperatingSystem"),
            "update_available": info.get("HasUpdateAvailable"),
        }
