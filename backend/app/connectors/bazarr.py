from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In Bazarr: Settings → General → Security → API Key."


class BazarrConnector(BaseConnector):
    meta = ConnectorMeta(
        type="bazarr", name="Bazarr", description="Finds and downloads subtitles for Sonarr and Radarr.",
        section="media", default_port=6767, accent="#14b8a6", icon="captions", auth_method="X-API-KEY header",
        api_version="v1", docs_url="https://wiki.bazarr.media/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_subtitles=True, has_logs=True),
    )

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-API-KEY": str(self.creds.get("api_key", ""))}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        data = await self.get("/api/system/status")
        status = data.get("data") if isinstance(data, dict) else None
        if not isinstance(status, dict):
            raise ConnectorError("bad_response", "Response does not look like Bazarr")
        return status.get("bazarr_version"), {
            "python_version": status.get("python_version"), "os": status.get("operating_system"),
        }

    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(badges=self.get("/api/badges"), providers=self.get("/api/providers"))
        b = r["badges"] if isinstance(r["badges"], dict) else {}
        prov = r["providers"].get("data") if isinstance(r["providers"], dict) else None
        return {
            "missing_episodes": b.get("episodes"),
            "missing_movies": b.get("movies"),
            "providers_throttled": b.get("providers"),
            "health_issues": b.get("status"),
            "throttled": [{"name": p.get("name"), "status": p.get("status"), "retry": p.get("retry")} for p in (prov or [])][:5],
        }
