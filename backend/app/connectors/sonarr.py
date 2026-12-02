from datetime import datetime, timedelta, timezone
from typing import Any

from .arr import ServarrConnector, iso, servarr_common, summarize_health, summarize_queue, summarize_storage
from .base import Capabilities, ConnectorMeta, api_key_field

WHERE = "In Sonarr: Settings → General → Security → API Key."


class SonarrConnector(ServarrConnector):
    api_prefix = "/api/v3"
    meta = ConnectorMeta(
        type="sonarr", name="Sonarr", description="TV series collection manager and PVR.",
        section="media", default_port=8989, accent="#0ea5e9", icon="tv", auth_method="X-Api-Key header",
        api_version="v3", docs_url="https://sonarr.tv/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_queue=True, has_library=True, has_settings=True,
                                  has_logs=True, has_manual_import=True),
    )

    async def fetch_summary(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        common = await servarr_common(self)
        r = await self.soft(
            series=self.memoized("series", 300, lambda: self.get("/api/v3/series")),
            missing=self.get("/api/v3/wanted/missing", params={"page": 1, "pageSize": 1, "monitored": "true"}),
            calendar=self.get("/api/v3/calendar", params={"start": iso(now), "end": iso(now + timedelta(days=7)), "includeSeries": "true"}),
        )
        cal = r["calendar"] if isinstance(r["calendar"], list) else []
        return {
            "series": len(r["series"]) if isinstance(r["series"], list) else None,
            "missing": r["missing"].get("totalRecords") if isinstance(r["missing"], dict) else None,
            "queue": summarize_queue(common["queue"]),
            "upcoming_count": len(cal) if r["calendar"] is not None else None,
            "upcoming": [{"title": (e.get("series") or {}).get("title") or "Unknown series",
                          "subtitle": f"S{e.get('seasonNumber') or 0:02d}E{e.get('episodeNumber') or 0:02d}" + (f" · {e['title']}" if e.get("title") else ""),
                          "date": e.get("airDateUtc"), "has_file": e.get("hasFile")} for e in cal[:5]],
            "health": summarize_health(common["health"]),
            "storage": summarize_storage(common["roots"], common["disks"]),
        }
