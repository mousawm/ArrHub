from datetime import datetime, timedelta, timezone
from typing import Any

from .arr import ServarrConnector, iso, servarr_common, summarize_health, summarize_queue, summarize_storage
from .base import Capabilities, ConnectorMeta, api_key_field

WHERE = "In Radarr: Settings → General → Security → API Key."


def release_in_window(m: dict, start: datetime, end: datetime) -> tuple[str | None, str]:
    for key, label in (("digitalRelease", "Digital"), ("physicalRelease", "Physical"), ("inCinemas", "In cinemas")):
        v = m.get(key)
        if not v:
            continue
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            continue
        if start <= d <= end:
            return v, label
    return None, ""


class RadarrConnector(ServarrConnector):
    api_prefix = "/api/v3"
    meta = ConnectorMeta(
        type="radarr", name="Radarr", description="Movie collection manager and PVR.",
        section="media", default_port=7878, accent="#f59e0b", icon="clapperboard", auth_method="X-Api-Key header",
        api_version="v3", docs_url="https://radarr.video/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_queue=True, has_library=True, has_settings=True,
                                  has_logs=True, has_manual_import=True),
    )

    async def fetch_summary(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=30)
        common = await servarr_common(self)
        r = await self.soft(
            movies=self.memoized("movies", 300, lambda: self.get("/api/v3/movie")),
            calendar=self.get("/api/v3/calendar", params={"start": iso(now), "end": iso(end)}),
        )
        movies = r["movies"] if isinstance(r["movies"], list) else None
        upcoming = []
        for m in r["calendar"] if isinstance(r["calendar"], list) else []:
            date, kind = release_in_window(m, now, end)
            if date:
                upcoming.append({"title": m.get("title"), "subtitle": f"{kind}" + (f" · {m['year']}" if m.get("year") else ""),
                                 "date": date, "has_file": m.get("hasFile")})
        upcoming.sort(key=lambda x: x["date"])
        return {
            "movies": len(movies) if movies is not None else None,
            "missing": sum(1 for m in movies if m.get("monitored") and not m.get("hasFile") and m.get("isAvailable")) if movies is not None else None,
            "queue": summarize_queue(common["queue"]),
            "upcoming_count": len(upcoming) if r["calendar"] is not None else None,
            "upcoming": upcoming[:5],
            "health": summarize_health(common["health"]),
            "storage": summarize_storage(common["roots"], common["disks"]),
        }
