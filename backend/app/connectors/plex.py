from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, FieldSpec

WHERE = ("Sign in to Plex Web, open any media item → ⋯ → Get Info → View XML. The URL ends with "
         "'X-Plex-Token=…' – copy that value. (Or read PlexOnlineToken from Preferences.xml on the server.)")


class PlexConnector(BaseConnector):
    meta = ConnectorMeta(
        type="plex", name="Plex", description="Plex Media Server.",
        section="requests", default_port=32400, accent="#eab308", icon="tv-2", auth_method="X-Plex-Token header",
        api_version="PMS", docs_url="https://www.plexopedia.com/plex-media-server/api/",
        fields=[FieldSpec(key="token", label="X-Plex-Token", type="password", secret=True,
                          placeholder="20-character token", where_to_find=WHERE)],
        capabilities=Capabilities(has_sessions=True, has_library=True),
        feature_toggles=[FeatureToggle(key="allow_terminate_session", label="Allow terminating sessions",
                                       help="Requires Plex Pass on the server.", danger=True)],
    )

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-Plex-Token": str(self.creds.get("token", "")),
                "X-Plex-Client-Identifier": "arrhub", "X-Plex-Product": "ArrHub"}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        data = await self.get("/")
        mc = data.get("MediaContainer") if isinstance(data, dict) else None
        if not isinstance(mc, dict):
            raise ConnectorError("bad_response", "Response does not look like Plex Media Server")
        return mc.get("version"), {
            "server_name": mc.get("friendlyName"), "platform": mc.get("platform"),
            "plex_pass": mc.get("myPlexSubscription"), "transcoder_sessions": mc.get("transcoderActiveVideoSessions"),
        }
