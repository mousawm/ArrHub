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

