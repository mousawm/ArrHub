import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .arr import iso, servarr_common, summarize_health, summarize_queue, summarize_storage
from .base import ref
from .media_arr import MediaArrConnector, TimelineMixin, import_common, scan_common
from .base import Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In Sonarr: Settings → General → Security → API Key."
NOT_MONITORED_TTL_S = 1800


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
    file_resource = "episodefile"
    mapped_key = "mappedSeriesId"
    exclusion_param = "addImportListExclusion"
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
            "queue": summarize_queue(common["queue"], self.meta.name),
            "upcoming_count": len(cal) if r["calendar"] is not None else None,
            "upcoming": [{"title": (e.get("series") or {}).get("title") or "Unknown series",
                          "subtitle": f"S{e.get('seasonNumber') or 0:02d}E{e.get('episodeNumber') or 0:02d}" + (f" · {e['title']}" if e.get("title") else ""),
                          "date": e.get("airDateUtc"), "has_file": e.get("hasFile")} for e in cal[:5]],
            "health": summarize_health(common["health"]),
            "storage": summarize_storage(common["roots"], common["disks"], [
                (s.get("path") or "", bool((s.get("statistics") or {}).get("episodeFileCount"))) for s in (r["series"] if isinstance(r["series"], list) else [])]),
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
            "poster": self.poster(x.get("images"), x.get("id")), "profile": profiles.get(x.get("qualityProfileId")),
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

    async def season_list(self, raw: dict) -> list[dict[str, Any]]:
        """A season has its own switch in Sonarr, and so has every episode in it: they can say different things. Sonarr looks for
        an episode when the episode's is on; the season's decides about new episodes and whether a search of the show covers it."""
        counts = {s["season"]: s for s in (await self.item_extra(raw))["season_stats"]}
        none = {"episodes": 0, "have": 0, "missing": 0, "monitored": 0}
        return sorted(({**counts.get(s.get("seasonNumber") or 0, none), "season": s.get("seasonNumber") or 0, "on": bool(s.get("monitored"))}
                       for s in raw.get("seasons") or []), key=lambda s: (s["season"] == 0, s["season"]))  # specials last

    async def _save_title(self, item_id: int, change: dict[str, Any], seasons: dict[int, bool]) -> str | None:
        if not seasons:
            return await super()._save_title(item_id, change, seasons)
        series = await self.get(f"/api/v3/series/{item_id}")
        flags = {s.get("seasonNumber"): s for s in series.get("seasons") or []}
        if gone := sorted(seasons.keys() - flags.keys()):
            raise ConnectorError("config", f"Sonarr doesn't have season {gone[0]} of this show any more")
        eps = await self.get("/api/v3/episode", params={"seriesId": item_id})
        flip = {n for n, on in seasons.items() if bool(flags[n].get("monitored")) != on}
        if flip or change:
            for n in flip:
                flags[n]["monitored"] = seasons[n]
            await self.request("PUT", f"/api/v3/series/{item_id}", json={**series, **change})
        # Sonarr brings a season's episodes in line only when the season's own switch changes
        for on in (True, False):
            ids = [e["id"] for e in eps or [] if (n := e.get("seasonNumber")) not in flip and seasons.get(n) is on and bool(e.get("monitored")) != on]
            if ids:
                try:
                    await self.monitor_parts(ids, on)
                except ConnectorError as e:
                    if not flip and not change:
                        raise
                    return f"The rest is saved, but {len(ids)} episode{'' if len(ids) == 1 else 's'} couldn't be changed: {e.message}"
        return None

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
        """Every episode of a series: what's on disk (quality, size), what's downloading, and what's still missing."""
        eps = await self.get("/api/v3/episode", params={"seriesId": series_id})
        r = await self.soft(files=self.get("/api/v3/episodefile", params={"seriesId": series_id}), queue=self.queue())
        files = {f.get("id"): f for f in r["files"] or [] if isinstance(f, dict)}
        queue = {q["episode_id"]: q for q in (r["queue"] or {}).get("items") or [] if q.get("episode_id") is not None and q.get("media_id") == series_id}
        now = iso(datetime.now(timezone.utc))
        out = []
        for e in eps or []:
            f = files.get(e.get("episodeFileId")) if e.get("hasFile") else None
            q = queue.get(e.get("id"))
            out.append({
                "id": e.get("id"), "season": e.get("seasonNumber"), "episode": e.get("episodeNumber"), "title": e.get("title"),
                "absolute": e.get("absoluteEpisodeNumber"),  # counted through the whole show, the way anime files are often named
                "has_file": e.get("hasFile"), "air_date": e.get("airDateUtc"), "monitored": bool(e.get("monitored")),
                "aired": bool(e.get("airDateUtc") and e["airDateUtc"] <= now),
                "quality": ((f.get("quality") or {}).get("quality") or {}).get("name") if f else None,
                "size": f.get("size") if f else None, "file": f.get("relativePath") if f else None,
                "download": {"quality": q.get("quality"), "progress": q.get("progress"), "status": q.get("status"), "state": q.get("tracked_state"),
                             "attention": q.get("attention"), "messages": q.get("messages"), "reasons": q.get("reasons")} if q else None,
            })
        return out

    async def not_monitored(self) -> dict[int, int]:
        """Series id -> episodes that are out, have no file, and that Sonarr isn't looking for. It leaves these out of what it
        calls missing. Specials don't count: hardly anyone has all of them."""
        series = await self.memoized("library", 60, lambda: self.get(self.library_path)) or []
        numbers = [(s.get("id"), bool(s.get("monitored")), *((s.get("statistics") or {}).get(k) or 0 for k in ("totalEpisodeCount", "episodeCount", "episodeFileCount")))
                   for s in series]
        if not any(total > want or (want > have and not on) for _, on, total, want, have in numbers):
            return {}
        hit = self.memo.get("not_monitored")  # asked again when Sonarr's own counts change, or after a while: another episode can have aired
        if hit and hit[1] == numbers and time.monotonic() - hit[0] < NOT_MONITORED_TTL_S:
            return hit[2]
        off = {sid for sid, on, *_ in numbers if not on}
        out: dict[int, int] = {}
        page, seen, total = 1, 0, 1
        while seen < total and page <= 20:
            data = await self.get("/api/v3/wanted/missing", params={"page": page, "pageSize": 1000, "monitored": "false"}) or {}
            rows = data.get("records") or []
            for e in rows:  # checked here too: a version that ignored the filter would return what it does look for
                sid = e.get("seriesId")
                if (e.get("seasonNumber") or 0) > 0 and (sid in off or not e.get("monitored")):
                    out[sid] = out.get(sid, 0) + 1
            if not rows:
                break
            page, seen, total = page + 1, seen + len(rows), data.get("totalRecords") or 0
        self.memo["not_monitored"] = (time.monotonic(), numbers, out)
        return out

    async def fetch_missing(self, series_id: int, episode_ids: list[int] | None = None, season: int | None = None) -> dict[str, Any]:
        """Get the episodes a series is missing: monitor them (and the series) so Sonarr keeps looking, and search now for
        the ones that have aired. Without episode ids, takes every missing episode (of one season, or of all regular seasons)."""
        eps = await self.get("/api/v3/episode", params={"seriesId": series_id})
        wanted = set(episode_ids or [])
        pick = [e for e in eps or [] if not e.get("hasFile") and (
            e.get("id") in wanted if episode_ids else (e.get("seasonNumber") == season if season is not None else (e.get("seasonNumber") or 0) > 0))]
        if not pick:
            raise ConnectorError("config", "Nothing is missing there")
        now = iso(datetime.now(timezone.utc))
        aired = [e["id"] for e in pick if e.get("airDateUtc") and e["airDateUtc"] <= now]
        unmonitored = [e["id"] for e in pick if not e.get("monitored")]
        series = await self.get(f"/api/v3/series/{series_id}")
        series_monitored_now = not series.get("monitored")
        if series_monitored_now:
            await self.request("PUT", "/api/v3/series/editor", json={"seriesIds": [series_id], "monitored": True})
        if unmonitored:
            await self.request("PUT", "/api/v3/episode/monitor", json={"episodeIds": unmonitored, "monitored": True})
        cmd = await self.request("POST", "/api/v3/command", json={"name": "EpisodeSearch", "episodeIds": aired}) if aired else None
        self.memo.pop("library", None)
        return {"episodes": len(pick), "searching": len(aired), "upcoming": len(pick) - len(aired), "monitored": len(unmonitored),
                "series_monitored": series_monitored_now, "command": self._command(cmd) if cmd else None}

    async def _all_files(self) -> list[dict]:
        raw = await self.memoized("library", 60, lambda: self.get(self.library_path))
        some = [s["id"] for s in raw or [] if (s.get("statistics") or {}).get("episodeFileCount")]
        sem = asyncio.Semaphore(6)  # Sonarr only gives files one show at a time

        async def one(sid: int) -> list[dict]:
            async with sem:
                return await self.get("/api/v3/episodefile", params={"seriesId": sid}) or []
        return [f for files in await asyncio.gather(*(one(s) for s in some)) for f in files]

    async def files_for(self, item: dict) -> dict[int, dict]:
        params = {"seriesId": item["id"]}
        eps = await self.get("/api/v3/episode", params=params)
        files = {f.get("id"): f for f in (await self.soft(f=self.get("/api/v3/episodefile", params=params)))["f"] or []}
        out = {}
        for e in eps or []:
            if e.get("hasFile"):
                f = files.get(e.get("episodeFileId")) or {}
                out[e.get("id")] = {"quality": ((f.get("quality") or {}).get("quality") or {}).get("name"), "size": f.get("size"), "file": f.get("relativePath")}
        return out

    async def _owned_files(self, raw: dict, episode_ids: set[int] | None) -> list[dict[str, Any]]:
        params = {"seriesId": raw["id"]}
        files = {f.get("id"): f for f in await self.get("/api/v3/episodefile", params=params) or []}
        by_file: dict[int, list[dict]] = {}
        for e in await self.get("/api/v3/episode", params=params) or []:
            if e.get("hasFile") and e.get("episodeFileId") in files:
                by_file.setdefault(e["episodeFileId"], []).append(e)
        out = []
        for fid, eps in by_file.items():
            if episode_ids is not None and not episode_ids & {e["id"] for e in eps}:
                continue
            eps.sort(key=lambda e: (e.get("seasonNumber") or 0, e.get("episodeNumber") or 0))
            f = files[fid]
            out.append({"id": fid, "name": f.get("relativePath") or f.get("path") or "File", "path": f.get("path"), "size": f.get("size"),
                        "order": (eps[0].get("seasonNumber") or 0, eps[0].get("episodeNumber") or 0),
                        "parts": [{"id": e["id"], "label": f"S{e.get('seasonNumber') or 0:02d}E{e.get('episodeNumber') or 0:02d}", "season": e.get("seasonNumber") or 0,
                                   "monitored": bool(e.get("monitored"))} for e in eps]})
        return sorted(out, key=lambda f: f.pop("order"))

    def _listens(self, raw: dict) -> bool:
        return bool(raw.get("monitored"))

    async def monitor_parts(self, ids: list[int], monitored: bool) -> None:
        await self.request("PUT", "/api/v3/episode/monitor", json={"episodeIds": ids, "monitored": monitored})

    def _release_target(self, item_id: int, episode_id: int | None, season: int | None) -> dict[str, int]:
        if episode_id is not None:
            return {"episodeId": episode_id}
        if season is None:
            raise ConnectorError("config", "Choose a season or an episode to search for")
        return {"seriesId": item_id, "seasonNumber": season}

    WHOLE_SEASON_MAX = 3

    async def one_by_one(self, item_id: int, season: int) -> list[dict[str, Any]]:
        """Sonarr has no single search for a season of anime or for the specials: it asks every indexer again for each episode, one
        after another, and holds on to all it finds. Up to version 4 it even keeps that until it restarts (Sonarr issue 9022, about
        140 KB for each release), so a long season takes ages and can use up its memory."""
        return await self.memoized(f"one_by_one:{item_id}:{season}", 60, lambda: self._one_by_one(item_id, season))  # a window that waits its turn keeps asking

    async def _one_by_one(self, item_id: int, season: int) -> list[dict[str, Any]]:
        series, eps = await asyncio.gather(self.get(f"/api/v3/series/{item_id}"), self.get("/api/v3/episode", params={"seriesId": item_id, "seasonNumber": season}))
        anime = series.get("seriesType") == "anime"
        if season and not anime:
            return []
        now = iso(datetime.now(timezone.utc))
        eps = [e for e in eps or [] if e.get("seasonNumber") == season and (not anime or (e.get("airDateUtc") and e["airDateUtc"] <= now))]
        if len(eps) <= self.WHOLE_SEASON_MAX:
            return []
        return [{"id": e["id"], "season": season, "episode": e.get("episodeNumber") or 0, "title": e.get("title"), "has_file": bool(e.get("hasFile"))}
                for e in sorted(eps, key=lambda e: e.get("episodeNumber") or 0)]

    def _release_covers(self, x: dict) -> dict[str, Any]:
        """What Sonarr made of it counts, and else what its name says."""
        mapped = x.get("mappedEpisodeNumbers") or []
        season = x.get("mappedSeasonNumber") if mapped else x.get("seasonNumber")
        return {"season": season, "episodes": mapped or x.get("episodeNumbers") or [], "whole_season": bool(x.get("fullSeason"))}

    def _search_covers(self, c: dict, item_id: int, parts: list[dict], listens: bool) -> bool:
        """After a release is blocked, Sonarr searches for its episodes, or for the season when it was all of one. The
        first finds what isn't monitored too, the second doesn't."""
        body = c.get("body") or {}
        if c.get("name") == "EpisodeSearch":
            return {w["id"] for w in parts} <= set(body.get("episodeIds") or [])
        return listens and c.get("name") == "SeasonSearch" and body.get("seriesId") == item_id and {w["season"] for w in parts} == {body.get("seasonNumber")}

    async def search_parts(self, ids: list[int]) -> dict[str, Any]:
        return self._command(await self.request("POST", "/api/v3/command", json={"name": "EpisodeSearch", "episodeIds": ids}))

    def _history_label(self, h: dict) -> str:
        s, e = h.get("series") or {}, h.get("episode") or {}
        code = f"S{e.get('seasonNumber') or 0:02d}E{e.get('episodeNumber') or 0:02d}" if e else ""
        return " ".join(b for b in (s.get("title"), code) if b) or h.get("sourceTitle") or "Unknown episode"

    def _history_ref(self, h: dict) -> dict | None:
        s = h.get("series") or {}
        return ref("series", s.get("title"), s.get("tmdbId"), s.get("tvdbId"), s.get("imdbId"), s.get("year"))
