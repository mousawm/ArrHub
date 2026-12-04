from datetime import datetime, timedelta, timezone
from typing import Any

from .arr import iso, servarr_common, summarize_health, summarize_queue, summarize_storage
from .base import ref
from .media_arr import MediaArrConnector, TimelineMixin, import_common, scan_common
from .base import Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In Sonarr: Settings → General → Security → API Key."


class SonarrConnector(TimelineMixin, MediaArrConnector):
    api_prefix = "/api/v3"
    kind = "series"
    library_path = "/api/v3/series"
    editor_ids_key = "seriesIds"
    history_path = "/api/v3/history/series"
    history_param = "seriesId"
    history_extra = {"includeEpisode": "true"}
    activity_extra = {"includeSeries": "true", "includeEpisode": "true"}
    media_key = "seriesId"
    SETTINGS_CONFIG = ("mediamanagement", "naming", "indexer", "downloadclient", "importlist", "host", "ui")
    SETTINGS_PROVIDERS = ("downloadclient", "indexer", "importlist", "notification", "metadata")
    SETTINGS_RESOURCES = ("delayprofile", "releaseprofile", "remotepathmapping", "importlistexclusion", "tag")
    SETTINGS_FEATURES = ("rootfolders", "profiles", "qualitydefinitions", "customformats")
    COMMANDS = {
        "rss_sync": ("RssSync", None), "refresh_all": ("RefreshSeries", None), "rescan_all": ("RescanSeries", None),
        "search_missing": ("MissingEpisodeSearch", None), "search_cutoff": ("CutoffUnmetEpisodeSearch", None),
        "check_downloads": ("RefreshMonitoredDownloads", None),
    }
    ITEM_COMMANDS = {"search": ("SeriesSearch", "seriesId"), "refresh": ("RefreshSeries", "seriesId"), "rescan": ("RescanSeries", "seriesId")}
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

    def queue_params(self) -> dict[str, Any]:
        return {**super().queue_params(), "includeSeries": "true", "includeEpisode": "true"}

    def queue_media(self, r: dict) -> tuple[str, str, int | None]:
        ep = r.get("episode") or {}
        label = f"S{ep.get('seasonNumber') or 0:02d}E{ep.get('episodeNumber') or 0:02d}" + (f" · {ep['title']}" if ep.get("title") else "") if ep else ""
        return (r.get("series") or {}).get("title") or r.get("title") or "Unknown", label, r.get("seriesId")

    def normalize(self, x: dict, profiles: dict[int, str]) -> dict[str, Any]:
        st = x.get("statistics") or {}
        have, want = st.get("episodeFileCount") or 0, st.get("episodeCount") or 0
        return {
            "id": x.get("id"), "title": x.get("title"), "sort_title": x.get("sortTitle") or (x.get("title") or "").lower(),
            "year": x.get("year"), "monitored": x.get("monitored"), "status": x.get("status"), "network": x.get("network"),
            "poster": self.poster(x.get("images")), "profile": profiles.get(x.get("qualityProfileId")),
            "size": st.get("sizeOnDisk"), "have": have, "want": want, "total_episodes": st.get("totalEpisodeCount"),
            "percent": round(st.get("percentOfEpisodes") or 0, 1), "missing": max(0, want - have), "has_file": have > 0,
            "seasons": st.get("seasonCount"), "added": x.get("added"), "path": x.get("path"), "genres": x.get("genres") or [],
            "tvdb_id": x.get("tvdbId"), "tmdb_id": x.get("tmdbId"), "imdb_id": x.get("imdbId"), "slug": x.get("titleSlug"),
            "overview": x.get("overview"), "runtime": x.get("runtime"), "rating": (x.get("ratings") or {}).get("value"),
            "next_airing": x.get("nextAiring"),
        }

    async def item_extra(self, raw: dict) -> dict[str, Any]:
        eps = await self.get("/api/v3/episode", params={"seriesId": raw.get("id")})
        seasons: dict[int, dict] = {}
        for e in eps or []:
            s = seasons.setdefault(e.get("seasonNumber") or 0, {"season": e.get("seasonNumber") or 0, "episodes": 0, "have": 0, "missing": 0, "monitored": 0})
            s["episodes"] += 1
            s["have"] += 1 if e.get("hasFile") else 0
            s["monitored"] += 1 if e.get("monitored") else 0
            aired = e.get("airDateUtc")
            if e.get("monitored") and not e.get("hasFile") and aired and aired < iso(datetime.now(timezone.utc)):
                s["missing"] += 1
        return {"season_stats": sorted(seasons.values(), key=lambda x: x["season"])}

    def _scan_item(self, x: dict) -> dict[str, Any]:
        series = x.get("series") or {}
        eps = x.get("episodes") or []
        return scan_common(x) | {
            "media_id": series.get("id"), "media_title": series.get("title"),
            "season": x.get("seasonNumber"), "episode_ids": [e.get("id") for e in eps],
            "episodes": [{"id": e.get("id"), "season": e.get("seasonNumber"), "episode": e.get("episodeNumber"), "title": e.get("title")} for e in eps],
            "release_type": x.get("releaseType"),
        }

    def _import_file(self, f: dict) -> dict[str, Any]:
        if not f.get("media_id") or not f.get("episode_ids"):
            raise ConnectorError("config", f"Choose a series and episode(s) for {f.get('path')}")
        out = import_common(f) | {"seriesId": f["media_id"], "episodeIds": f["episode_ids"]}
        if f.get("release_type"):
            out["releaseType"] = f["release_type"]
        return out

    async def episodes(self, series_id: int) -> list[dict[str, Any]]:
        eps = await self.get("/api/v3/episode", params={"seriesId": series_id})
        return [{"id": e.get("id"), "season": e.get("seasonNumber"), "episode": e.get("episodeNumber"), "title": e.get("title"),
                 "has_file": e.get("hasFile"), "air_date": e.get("airDateUtc")} for e in eps or []]

    def _history_label(self, h: dict) -> str:
        s, e = h.get("series") or {}, h.get("episode") or {}
        code = f"S{e.get('seasonNumber') or 0:02d}E{e.get('episodeNumber') or 0:02d}" if e else ""
        return " ".join(b for b in (s.get("title"), code) if b) or h.get("sourceTitle") or "Unknown episode"

    def _history_ref(self, h: dict) -> dict | None:
        s = h.get("series") or {}
        return ref("series", s.get("title"), s.get("tmdbId"), s.get("tvdbId"), s.get("imdbId"), s.get("year"))
