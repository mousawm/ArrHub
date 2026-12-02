from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec


class QBittorrentConnector(BaseConnector):
    meta = ConnectorMeta(
        type="qbittorrent", name="qBittorrent", description="BitTorrent download client (Web API v2).",
        section="indexers", default_port=8080, accent="#3b82f6", icon="magnet", auth_method="Username / password (cookie)",
        api_version="v2", docs_url="https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-4.1)",
        fields=[
            FieldSpec(key="username", label="Username", required=False, placeholder="admin",
                      where_to_find="qBittorrent → Tools → Options → Web UI → Authentication. Leave empty if 'Bypass authentication for clients in whitelisted IP subnets' covers ArrHub."),
            FieldSpec(key="password", label="Password", type="password", secret=True, required=False),
        ],
        capabilities=Capabilities(has_downloads=True, has_queue=True),
    )

    async def _login(self) -> None:
        if not self.creds.get("username"):
            return
        resp = await self.request("POST", "/api/v2/auth/login", expect_json=False,
                                  data={"username": self.creds.get("username", ""), "password": self.creds.get("password", "")},
                                  headers={"Referer": self.cfg.base_url})
        if resp.text.strip() != "Ok.":
            raise ConnectorError("auth", "qBittorrent rejected the username/password")

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        await self._login()
        ver = (await self.get("/api/v2/app/version", expect_json=False)).text.strip()
        api = (await self.get("/api/v2/app/webapiVersion", expect_json=False)).text.strip()
        if not ver.startswith("v") and not ver[:1].isdigit():
            raise ConnectorError("bad_response", "Response does not look like qBittorrent")
        return ver.lstrip("v"), {"webapi_version": api}


    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(transfer=self.get("/api/v2/transfer/info"),
                            torrents=self.get("/api/v2/torrents/info", params={"filter": "all"}),
                            alt=self.get("/api/v2/transfer/speedLimitsMode", expect_json=False))
        t = r["transfer"] if isinstance(r["transfer"], dict) else {}
        torrents = r["torrents"] if isinstance(r["torrents"], list) else []
        states = [x.get("state", "") for x in torrents]
        incomplete = [x for x in torrents if (x.get("progress") or 0) < 1]
        top = sorted(incomplete, key=lambda x: (x.get("dlspeed") or 0, x.get("progress") or 0), reverse=True)[:3]
        return {
            "dl_speed": t.get("dl_info_speed"), "ul_speed": t.get("up_info_speed"),
            "downloading": sum(1 for s in states if s in ("downloading", "forcedDL", "metaDL", "forcedMetaDL")),
            "stalled": sum(1 for s in states if s == "stalledDL"),
            "paused": sum(1 for s in states if s in ("pausedDL", "stoppedDL", "pausedUP", "stoppedUP")),
            "seeding": sum(1 for s in states if s in ("uploading", "stalledUP", "forcedUP")),
            "errored": sum(1 for s in states if s in ("error", "missingFiles")),
            "total": len(torrents) if r["torrents"] is not None else None,
            "alt_speed": (r["alt"].text.strip() == "1") if r["alt"] is not None else None,
            "top": [{"name": x.get("name"), "progress": round(100 * (x.get("progress") or 0), 1), "speed": x.get("dlspeed"),
                     "eta": x.get("eta"), "state": x.get("state"), "category": x.get("category")} for x in top],
        }
