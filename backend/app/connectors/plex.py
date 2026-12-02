import asyncio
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

    async def _section_counts(self) -> list[dict]:
        data = await self.get("/library/sections")
        dirs = (data.get("MediaContainer") or {}).get("Directory") or []
        async def count(d: dict) -> dict:
            res = await self.get(f"/library/sections/{d.get('key')}/all",
                                 params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 0})
            mc = res.get("MediaContainer") or {}
            return {"key": d.get("key"), "title": d.get("title"), "type": d.get("type"), "count": mc.get("totalSize", mc.get("size"))}
        return list(await asyncio.gather(*(count(d) for d in dirs)))

    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            sessions=self.get("/status/sessions"),
            sections=self.memoized("sections", 600, self._section_counts),
            recent=self.get("/library/recentlyAdded", params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 8}),
        )
        streams, local_kbps, remote_kbps = [], 0, 0
        meta = ((r["sessions"] or {}).get("MediaContainer") or {}).get("Metadata") or [] if isinstance(r["sessions"], dict) else []
        for m in meta:
            ts = m.get("TranscodeSession") or {}
            sess = m.get("Session") or {}
            player = m.get("Player") or {}
            transcode = "transcode" in (ts.get("videoDecision"), ts.get("audioDecision"))
            decision = "Transcode" if transcode else ("DirectStream" if ts else "DirectPlay")
            bw = int(sess.get("bandwidth") or 0)
            is_local = sess.get("location") == "lan" or player.get("local") is True
            if is_local:
                local_kbps += bw
            else:
                remote_kbps += bw
            duration = m.get("duration") or 0
            is_ep = m.get("type") == "episode"
            streams.append({
                "user": (m.get("User") or {}).get("title"), "device": player.get("title") or player.get("product"),
                "client": player.get("product"), "title": m.get("grandparentTitle") if is_ep else m.get("title"),
                "subtitle": f"S{int(m.get('parentIndex') or 0):02d}E{int(m.get('index') or 0):02d} · {m.get('title')}" if is_ep else str(m.get("year") or ""),
                "progress": round(100 * (m.get("viewOffset") or 0) / duration, 1) if duration else None,
                "paused": player.get("state") == "paused", "transcode": transcode, "method": decision,
                "hw": bool(ts.get("transcodeHwRequested")), "local": is_local, "bandwidth_kbps": bw,
                "transcode_reason": ", ".join(x for x in (ts.get("videoDecision") and f"video {ts['videoDecision']}", ts.get("audioDecision") and f"audio {ts['audioDecision']}") if x) or None,
            })
        recent = []
        rmeta = ((r["recent"] or {}).get("MediaContainer") or {}).get("Metadata") or [] if isinstance(r["recent"], dict) else []
        for m in rmeta:
            kind = m.get("type")
            title = m.get("grandparentTitle") or m.get("parentTitle") if kind in ("episode", "season") else m.get("title")
            sub = m.get("title") if kind in ("episode", "season") else str(m.get("year") or "")
            thumb = m.get("grandparentThumb") or m.get("parentThumb") or m.get("thumb") if kind in ("episode", "season") else m.get("thumb")
            recent.append({"title": title, "subtitle": sub, "type": kind, "added_at": m.get("addedAt"), "image": thumb})
        return {
            "streams": streams, "stream_count": len(streams), "direct": sum(1 for s in streams if not s["transcode"]),
            "transcode": sum(1 for s in streams if s["transcode"]), "bandwidth": {"local_kbps": local_kbps, "remote_kbps": remote_kbps},
            "sections": r["sections"], "latest": recent[:6],
        }
