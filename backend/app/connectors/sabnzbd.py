from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In SABnzbd: Config (gear) → General → Security → API Key (not the NZB key)."


class SABnzbdConnector(BaseConnector):
    meta = ConnectorMeta(
        type="sabnzbd", name="SABnzbd", description="Usenet binary newsreader / download client.",
        section="indexers", default_port=8080, accent="#facc15", icon="newspaper", auth_method="apikey query parameter",
        api_version="4.x", docs_url="https://sabnzbd.org/wiki/configuration/4.3/api",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_downloads=True, has_queue=True),
    )

    async def api(self, mode: str, **params: Any) -> Any:
        data = await self.get("/api", params={"mode": mode, "output": "json", "apikey": self.creds.get("api_key", ""), **params})
        if isinstance(data, dict) and data.get("status") is False:
            err = str(data.get("error", ""))
            kind = "auth" if "key" in err.lower() else "bad_response"
            raise ConnectorError(kind, f"SABnzbd: {err}")
        return data

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        ver = await self.api("version")
        if not isinstance(ver, dict) or "version" not in ver:
            raise ConnectorError("bad_response", "Response does not look like SABnzbd")
        queue = await self.api("queue", limit=1)  # validates the key
        q = queue.get("queue", {}) if isinstance(queue, dict) else {}
        return ver["version"], {"paused": q.get("paused"), "speed": q.get("speed")}

    async def fetch_summary(self) -> dict[str, Any]:
        q = (await self.api("queue", limit=50)).get("queue", {})
        slots = q.get("slots") or []
        try:
            speed = float(q.get("kbpersec") or 0) * 1024
        except ValueError:
            speed = None
        return {
            "dl_speed": speed, "paused": bool(q.get("paused")), "status": q.get("status"),
            "items": int(q.get("noofslots") or len(slots)), "downloading": sum(1 for s in slots if s.get("status") == "Downloading"),
            "queued": sum(1 for s in slots if s.get("status") in ("Queued", "Paused")), "time_left": q.get("timeleft"),
            "speed_limit": q.get("speedlimit"), "size_left": q.get("sizeleft"),
            "top": [{"name": s.get("filename"), "progress": float(s.get("percentage") or 0), "eta": s.get("timeleft"),
                     "state": s.get("status"), "category": s.get("cat")} for s in slots[:3]],
        }
