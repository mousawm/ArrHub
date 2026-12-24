import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from .arr import iso, servarr_common, summarize_health, summarize_queue, summarize_storage
from .base import ref
from .media_arr import MediaArrConnector, TimelineMixin, import_common, scan_common
from .base import Capabilities, ConnectorError, ConnectorMeta, api_key_field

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


class RadarrConnector(TimelineMixin, MediaArrConnector):
    api_prefix = "/api/v3"
    kind = "movie"
    library_path = "/api/v3/movie"
    editor_ids_key = "movieIds"
    history_path = "/api/v3/history/movie"
    history_param = "movieId"
    history_extra: dict = {}
    activity_extra = {"includeMovie": "true"}
    media_key = "movieId"
    file_resource = "moviefile"
    mapped_key = "mappedMovieId"
    exclusion_param = "addImportExclusion"
    SETTINGS_CONFIG = ("mediamanagement", "naming", "indexer", "downloadclient", "importlist", "metadata", "host", "ui")
    SETTINGS_PROVIDERS = ("downloadclient", "indexer", "importlist", "notification", "metadata")
    SETTINGS_RESOURCES = ("delayprofile", "remotepathmapping", "exclusions", "tag")
    SETTINGS_FEATURES = ("rootfolders", "profiles", "qualitydefinitions", "customformats")
    COMMANDS = {
        "rss_sync": ("RssSync", None), "refresh_all": ("RefreshMovie", None), "rescan_all": ("RescanMovie", None),
        "search_missing": ("MissingMoviesSearch", None), "search_cutoff": ("CutoffUnmetMoviesSearch", None),
        "check_downloads": ("RefreshMonitoredDownloads", None),
    }
    ITEM_COMMANDS = {"search": ("MoviesSearch", "movieIds"), "refresh": ("RefreshMovie", "movieIds"), "rescan": ("RescanMovie", "movieId")}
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
            "queue": summarize_queue(common["queue"], self.meta.name),
            "upcoming_count": len(upcoming) if r["calendar"] is not None else None,
            "upcoming": upcoming[:5],
            "health": summarize_health(common["health"]),
            "storage": summarize_storage(common["roots"], common["disks"], [(m.get("path") or "", bool(m.get("hasFile"))) for m in movies or []]),
        }

    def queue_params(self) -> dict[str, Any]:
        return {**super().queue_params(), "includeMovie": "true"}

    def queue_media(self, r: dict) -> tuple[str, str, int | None]:
        m = r.get("movie") or {}
        return m.get("title") or r.get("title") or "Unknown", str(m.get("year") or ""), r.get("movieId")

    def normalize(self, x: dict, profiles: dict[int, str]) -> dict[str, Any]:
        f = x.get("movieFile") or {}
        return {
            "id": x.get("id"), "title": x.get("title"), "sort_title": x.get("sortTitle") or (x.get("title") or "").lower(),
            "year": x.get("year"), "monitored": x.get("monitored"), "status": x.get("status"), "studio": x.get("studio"),
            "poster": self.poster(x.get("images"), x.get("id")), "profile": profiles.get(x.get("qualityProfileId")),
            "size": x.get("sizeOnDisk"), "has_file": bool(x.get("hasFile")), "available": x.get("isAvailable"),
            "missing": 1 if (x.get("monitored") and not x.get("hasFile") and x.get("isAvailable")) else 0,
            "percent": 100.0 if x.get("hasFile") else 0.0,
            "file_quality": ((f.get("quality") or {}).get("quality") or {}).get("name"),
            "file_resolution": ((f.get("mediaInfo") or {}).get("resolution")), "file_path": f.get("relativePath"),
            "added": x.get("added"), "path": x.get("path"), "genres": x.get("genres") or [],
            "tmdb_id": x.get("tmdbId"), "imdb_id": x.get("imdbId"), "slug": x.get("titleSlug"), "overview": x.get("overview"),
            "runtime": x.get("runtime"), "rating": ((x.get("ratings") or {}).get("tmdb") or {}).get("value"),
            "in_cinemas": x.get("inCinemas"), "digital_release": x.get("digitalRelease"), "physical_release": x.get("physicalRelease"),
        }

    def _scan_item(self, x: dict) -> dict[str, Any]:
        movie = x.get("movie") or {}
        return scan_common(x) | {"media_id": movie.get("id"), "media_title": movie.get("title"), "media_year": movie.get("year")}

    def _import_file(self, f: dict) -> dict[str, Any]:
        if not f.get("media_id"):
            raise ConnectorError("config", f"Choose a movie for {f.get('path')}")
        return import_common(f) | {"movieId": f["media_id"]}

    async def fetch_missing(self, movie_id: int, episode_ids: list[int] | None = None, season: int | None = None) -> dict[str, Any]:
        """Get a movie that has no file: monitor it so Radarr keeps looking, and search now if it has been released."""
        m = await self.get(f"/api/v3/movie/{movie_id}")
        if m.get("hasFile"):
            raise ConnectorError("config", f"{m.get('title') or 'This movie'} already has a file")
        monitored_now = not m.get("monitored")
        if monitored_now:
            await self.request("PUT", "/api/v3/movie/editor", json={"movieIds": [movie_id], "monitored": True})
        released = bool(m.get("isAvailable"))
        cmd = await self.request("POST", "/api/v3/command", json={"name": "MoviesSearch", "movieIds": [movie_id]}) if released else None
        self.memo.pop("library", None)
        return {"episodes": 0, "searching": 1 if released else 0, "upcoming": 0 if released else 1, "monitored": 1 if monitored_now else 0,
                "series_monitored": False, "command": self._command(cmd) if cmd else None}

    async def _all_files(self) -> list[dict]:
        raw = await self.memoized("library", 60, lambda: self.get(self.library_path))
        return [m["movieFile"] for m in raw or [] if m.get("hasFile") and m.get("movieFile")]

    async def files_for(self, item: dict) -> dict[int, dict]:
        return {item["id"]: {"quality": item.get("file_quality"), "size": item.get("size"), "file": item.get("file_path")}} if item.get("has_file") else {}

    async def files_by_id(self, media_id: int) -> dict[int, dict]:
        return await self.files_for(next((m for m in await self.library() if m["id"] == media_id), {}))

    async def _owned_files(self, raw: dict, episode_ids: set[int] | None) -> list[dict[str, Any]]:
        return [{"id": f["id"], "name": f.get("relativePath") or f.get("path") or "File", "path": f.get("path"), "size": f.get("size"),
                 "parts": [{"id": raw["id"], "label": raw.get("title") or "Movie", "season": None, "monitored": bool(raw.get("monitored"))}]}
                for f in await self.get("/api/v3/moviefile", params={"movieId": raw["id"]}) or []]

    def _listens(self, raw: dict) -> bool:
        return bool(raw.get("isAvailable"))  # until then only a search that's asked for finds anything

    async def monitor_parts(self, ids: list[int], monitored: bool) -> None:
        await self.request("PUT", "/api/v3/movie/editor", json={"movieIds": ids, "monitored": monitored})

    def _release_target(self, item_id: int, episode_id: int | None, season: int | None) -> dict[str, int]:
        return {"movieId": item_id}

    def _search_covers(self, c: dict, item_id: int, parts: list[dict], listens: bool) -> bool:
        return listens and c.get("name") == "MoviesSearch" and item_id in ((c.get("body") or {}).get("movieIds") or [])

    OWN_SEARCH_CHECKS, OWN_SEARCH_WAIT_S = 20, 2.0

    async def search_parts(self, ids: list[int]) -> dict[str, Any]:
        # A search Radarr began by itself passes over a movie that isn't out yet, and asking for the same one while it runs
        # only gets that one back. So that one goes first.
        for _ in range(self.OWN_SEARCH_CHECKS):
            if not any(c.get("name") == "MoviesSearch" and (c.get("body") or {}).get("movieIds") == ids and str(c.get("trigger") or "manual").lower() != "manual"
                       and str(c.get("status") or "").lower() in ("queued", "started") for c in await self.get("/api/v3/command") or []):
                break
            await asyncio.sleep(self.OWN_SEARCH_WAIT_S)
        return self._command(await self.request("POST", "/api/v3/command", json={"name": "MoviesSearch", "movieIds": ids}))

    def _history_label(self, h: dict) -> str:
        m = h.get("movie") or {}
        return f"{m['title']} ({m['year']})" if m.get("title") and m.get("year") else (m.get("title") or h.get("sourceTitle") or "Unknown movie")

    def _history_ref(self, h: dict) -> dict | None:
        m = h.get("movie") or {}
        return ref("movie", m.get("title"), m.get("tmdbId"), None, m.get("imdbId"), m.get("year"))
