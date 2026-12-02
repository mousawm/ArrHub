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

    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            sessions=self.get("/Sessions", params={"activeWithinSeconds": 960}),
            counts=self.memoized("counts", 600, lambda: self.get("/Items/Counts")),
            latest=self.get("/Items", params={"SortBy": "DateCreated", "SortOrder": "Descending", "Recursive": "true",
                                              "IncludeItemTypes": "Movie,Series,Episode", "Limit": 8, "Fields": "DateCreated",
                                              "ImageTypeLimit": 1, "EnableImageTypes": "Primary"}),
        )
        streams = []
        for s in r["sessions"] if isinstance(r["sessions"], list) else []:
            item = s.get("NowPlayingItem")
            if not item:
                continue
            play = s.get("PlayState") or {}
            method = (play.get("PlayMethod") or "DirectPlay")
            ticks = item.get("RunTimeTicks") or 0
            title = item.get("SeriesName") or item.get("Name")
            sub = (f"S{item.get('ParentIndexNumber') or 0:02d}E{item.get('IndexNumber') or 0:02d} · {item.get('Name')}"
                   if item.get("SeriesName") else str(item.get("ProductionYear") or ""))
            streams.append({
                "user": s.get("UserName"), "device": s.get("DeviceName"), "client": s.get("Client"), "title": title, "subtitle": sub,
                "progress": round(100 * (play.get("PositionTicks") or 0) / ticks, 1) if ticks else None,
                "paused": play.get("IsPaused"), "transcode": method == "Transcode", "method": method,
                "bitrate": (s.get("TranscodingInfo") or {}).get("Bitrate"),
            })
        c = r["counts"] if isinstance(r["counts"], dict) else {}
        latest = []
        for it in ((r["latest"] or {}).get("Items") or []) if isinstance(r["latest"], dict) else []:
            latest.append({"title": it.get("SeriesName") or it.get("Name"),
                           "subtitle": it.get("Name") if it.get("SeriesName") else str(it.get("ProductionYear") or ""),
                           "type": it.get("Type"), "added_at": it.get("DateCreated"),
                           "image": f"/Items/{it.get('SeriesId') or it.get('Id')}/Images/Primary" if it.get("Id") else None})
        return {
            "streams": streams, "stream_count": len(streams), "direct": sum(1 for s in streams if not s["transcode"]),
            "transcode": sum(1 for s in streams if s["transcode"]),
            "counts": {"movies": c.get("MovieCount"), "series": c.get("SeriesCount"), "episodes": c.get("EpisodeCount")} if c else None,
            "latest": latest[:6],
        }
