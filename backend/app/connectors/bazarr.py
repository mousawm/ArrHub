from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field, event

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

    # ---- cross-app (timeline / activity). Field names read defensively; Bazarr tabs arrive in Stage 10.
    async def subtitles_for(self, kind: str, arr_id: int) -> dict[str, Any] | None:
        if kind == "movie":
            data = await self.get("/api/movies", params={"radarrid[]": arr_id})
            rows = (data or {}).get("data") or []
            if not rows:
                return None
            m = rows[0]
            return {"have": sorted({s.get("name") or s.get("code2") for s in m.get("subtitles") or [] if s.get("path") or s.get("name")}),
                    "missing": sorted({s.get("name") or s.get("code2") for s in m.get("missing_subtitles") or []}), "episodes_missing": None}
        data = await self.get("/api/episodes", params={"seriesid[]": arr_id})
        eps = (data or {}).get("data") or []
        if not eps:
            return None
        have = {s.get("name") or s.get("code2") for e in eps for s in e.get("subtitles") or [] if s.get("path") or s.get("name")}
        missing = {s.get("name") or s.get("code2") for e in eps for s in e.get("missing_subtitles") or []}
        return {"have": sorted(x for x in have if x), "missing": sorted(x for x in missing if x),
                "episodes_missing": sum(1 for e in eps if e.get("missing_subtitles"))}

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        r = await self.soft(movies=self.get("/api/history/movies", params={"start": 0, "length": limit}),
                            series=self.get("/api/history/series", params={"start": 0, "length": limit}))
        out = []
        for key in ("movies", "series"):
            for h in ((r[key] or {}).get("data") or []) if isinstance(r[key], dict) else []:
                title = h.get("title") or h.get("seriesTitle") or "Unknown"
                if h.get("episode_number"):
                    title = f"{h.get('seriesTitle') or title} {h['episode_number']}"
                lang = (h.get("language") or {}).get("name") if isinstance(h.get("language"), dict) else h.get("language")
                ts = h.get("parsed_timestamp") or h.get("timestamp")
                out.append(event(ts, "subtitle", title, " · ".join(str(b) for b in (lang, h.get("provider"), h.get("description")) if b)[:160], path="wanted"))
        return out
