"""Sonarr/Radarr operations behind Discover, list sync and the Brain (D41–D43): look a title up, add it,
prove that a download was imported, and search for what's still missing in small batches."""
from __future__ import annotations

from collections import Counter
from typing import Any

from .base import ConnectorError, ref

MONITOR = ("all", "future", "missing", "firstSeason", "latestSeason", "pilot", "none")
AVAILABILITY = ("announced", "inCinemas", "released")


class ArrAutomationMixin:
    """Mixed into the Sonarr and Radarr connectors."""

    # ---- adding titles -----------------------------------------------------------------------
    async def lookup(self: Any, term: str) -> list[dict[str, Any]]:
        """Search the app's own metadata source (works without any TMDB key)."""
        rows = await self.get(f"{self.library_path}/lookup", params={"term": term})
        return [r for r in rows or [] if isinstance(r, dict)]

    async def _lookup_one(self: Any, tmdb: int | None, tvdb: int | None, title: str | None, year: int | None) -> dict[str, Any]:
        if self.kind == "movie":
            if not tmdb:
                raise ConnectorError("config", "Radarr needs the movie's TMDB id")
            hit = await self.get(f"{self.library_path}/lookup/tmdb", params={"tmdbId": tmdb})
            hit = hit[0] if isinstance(hit, list) and hit else hit
            if not isinstance(hit, dict) or not hit.get("title"):
                raise ConnectorError("not_found", "Radarr can't find this movie")
            return hit
        if tvdb:
            hit = next((r for r in await self.lookup(f"tvdb:{tvdb}") if r.get("tvdbId") == tvdb), None)
            if hit:
                return hit
        # Newer Sonarr versions know TMDB ids; older ones only find the show by name.
        rows = await self.lookup(title) if title else []
        hit = next((r for r in rows if tmdb and r.get("tmdbId") == tmdb), None)
        if not hit and title:
            same = [r for r in rows if (r.get("title") or "").lower() == title.lower()]
            hit = next((r for r in same if year and r.get("year") == year), None) or (same[0] if len(same) == 1 and not year else None)
        if not hit:
            raise ConnectorError("not_found", "Sonarr can't find this show")
        return hit

    async def add_choices(self: Any) -> dict[str, Any]:
        """Quality profiles and root folders, with sensible defaults: the profile most titles already use, and the
        root folder with the most titles (then the most free space)."""
        r = await self.soft(library=self.memoized("library", 60, lambda: self.get(self.library_path)),
                            roots=self.get(f"{self.api_prefix}/rootfolder"))
        profiles = await self._profiles()
        lib = r["library"] or []
        used = Counter(x.get("qualityProfileId") for x in lib)
        roots = [{"path": x.get("path"), "free": x.get("freeSpace"),
                  "titles": sum(1 for m in lib if (m.get("rootFolderPath") or "").rstrip("/") == (x.get("path") or "").rstrip("/"))}
                 for x in r["roots"] or [] if x.get("accessible", True)]
        best_profile = max(profiles, key=lambda p: used.get(p, 0), default=None)
        best_root = max(roots, key=lambda x: (x["titles"], x["free"] or 0), default=None)
        return {"profiles": [{"id": k, "name": v, "titles": used.get(k, 0)} for k, v in profiles.items()], "root_folders": roots,
                "default_profile": best_profile, "default_root": (best_root or {}).get("path")}

    async def add_title(self: Any, *, tmdb: int | None = None, tvdb: int | None = None, title: str | None = None, year: int | None = None,
                        profile_id: int | None = None, root: str | None = None, seasons: list[int] | None = None,
                        monitor: str = "all", availability: str = "released", search: bool = True) -> dict[str, Any]:
        """Add a movie or show and start looking for it."""
        if monitor not in MONITOR or availability not in AVAILABILITY:
            raise ConnectorError("config", "Invalid monitoring choice")
        found, choices = await self._lookup_one(tmdb, tvdb, title, year), await self.add_choices()
        if found.get("id"):
            raise ConnectorError("config", f"{found.get('title')} is already in {self.meta.name}")
        profile_id = profile_id if profile_id in {p["id"] for p in choices["profiles"]} else choices["default_profile"]
        root = root if root in {r["path"] for r in choices["root_folders"]} else choices["default_root"]
        if not profile_id:
            raise ConnectorError("config", f"{self.meta.name} has no quality profile")
        if not root:
            raise ConnectorError("config", f"{self.meta.name} has no root folder. Add one in its settings first.")
        body = {**found, "id": 0, "qualityProfileId": profile_id, "rootFolderPath": root, "monitored": True, "tags": found.get("tags") or []}
        if self.kind == "movie":
            body |= {"minimumAvailability": availability, "addOptions": {"monitor": "movieOnly", "searchForMovie": search}}
        else:
            opts: dict[str, Any] = {"searchForMissingEpisodes": search}
            if seasons:  # explicit seasons: Sonarr keeps the per-season flags as sent when no monitor type is given
                want = set(seasons)
                body["seasons"] = [{**s, "monitored": s.get("seasonNumber") in want} for s in found.get("seasons") or []]
                opts["ignoreEpisodesWithFiles"] = True
            else:
                opts["monitor"] = monitor
            body |= {"seasonFolder": True, "seriesType": found.get("seriesType") or "standard", "addOptions": opts}
        made = await self.request("POST", self.library_path, json=body)
        self.memo.pop("library", None)
        return {"id": (made or {}).get("id"), "title": found.get("title"), "year": found.get("year"),
                "profile": next((p["name"] for p in choices["profiles"] if p["id"] == profile_id), None), "root": root}

    # ---- proof of import -------------------------------------------------------------------------
    async def import_evidence(self: Any, download_id: str) -> dict[str, Any]:
        """What the app's history says happened to one download."""
        params: dict[str, Any] = {"page": 1, "pageSize": 200, "sortKey": "date", "sortDirection": "descending", "downloadId": download_id.upper(),
                                  **self.activity_extra}
        data = await self.get(f"{self.api_prefix}/history", params=params)
        # Never trust the filter alone: a version that ignored it would return everybody's imports.
        rows = [h for h in (data or {}).get("records") or [] if (h.get("downloadId") or "").upper() == download_id.upper()]
        kinds = Counter(h.get("eventType") for h in rows)
        done = [h for h in rows if h.get("eventType") == "downloadFolderImported"]
        first = (done or rows or [{}])[0]
        media = first.get("movie") or first.get("series") or {}
        return {"known": bool(rows), "imported": len(done), "ignored": kinds.get("downloadIgnored", 0), "imported_at": max((h.get("date") or "" for h in done), default=None),
                "in_place": any((h.get("data") or {}).get("importedPath") and (h["data"].get("importedPath") == h["data"].get("droppedPath")) for h in done),
                "paths": [(h.get("data") or {}).get("importedPath") for h in done if (h.get("data") or {}).get("importedPath")],
                "title": media.get("title"), "year": media.get("year"), "image": self.poster(media.get("images"), first.get(self.media_key)),
                "timeline": self._history_ref(first) if media else None}

    # ---- looking for what's missing ----------------------------------------------------------------
    async def wanted_units(self: Any, upgrades: bool = False) -> list[dict[str, Any]]:
        """What can be searched for, one entry per search: a movie, an episode, or a season with several gaps."""
        params: dict[str, Any] = {"page": 1, "pageSize": 1000, "monitored": "true"}
        if self.kind == "series":
            params["includeSeries"] = "true"
        out: list[dict[str, Any]] = []
        for what in ("missing", *(("cutoff",) if upgrades else ())):
            rows = (await self.get(f"{self.api_prefix}/wanted/{what}", params=params) or {}).get("records") or []
            if self.kind == "movie":
                out += [{"key": f"movie:{m.get('id')}", "label": f"{m.get('title')} ({m.get('year')})", "ids": [m.get("id")], "season": None, "what": what,
                         "last": m.get("lastSearchTime"), "timeline": ref("movie", m.get("title"), m.get("tmdbId"), None, m.get("imdbId"), m.get("year"))}
                        for m in rows if m.get("id") and (what == "cutoff" or m.get("isAvailable", True))]
                continue
            groups: dict[tuple[int, int], list[dict]] = {}
            for e in rows:
                if e.get("id") and e.get("seriesId"):
                    groups.setdefault((e["seriesId"], e.get("seasonNumber") or 0), []).append(e)
            for (sid, season), eps in groups.items():
                s = eps[0].get("series") or {}
                name, one = s.get("title") or f"Series {sid}", len(eps) == 1
                out.append({"key": f"ep:{eps[0]['id']}" if one else f"season:{sid}:{season}", "what": what, "ids": [e["id"] for e in eps], "series_id": sid,
                            "anime": s.get("seriesType") == "anime",
                            "season": None if one else season,
                            "label": f"{name} S{season:02d}E{eps[0].get('episodeNumber') or 0:02d}" if one else f"{name} season {season} ({len(eps)} episodes)",
                            "last": min((e.get("lastSearchTime") or "" for e in eps), default="") or None,
                            "timeline": ref("series", s.get("title"), s.get("tmdbId"), s.get("tvdbId"), s.get("imdbId"), s.get("year"))})
        return out

    async def search_unit(self: Any, unit: dict[str, Any]) -> None:
        if self.kind == "movie":
            body: dict[str, Any] = {"name": "MoviesSearch", "movieIds": unit["ids"]}
        elif unit.get("season") is not None and not unit.get("anime"):  # for anime Sonarr goes through every episode anyway, and only lets go of what it found at the end
            body = {"name": "SeasonSearch", "seriesId": unit["series_id"], "seasonNumber": unit["season"]}
        else:
            body = {"name": "EpisodeSearch", "episodeIds": unit["ids"]}
        await self.request("POST", f"{self.api_prefix}/command", json=body)
