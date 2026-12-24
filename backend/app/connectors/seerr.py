import asyncio
from typing import Any

from ..reasons import explain, reason
from .seerr_settings import SeerrSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field, event, info_section, ref

WHERE = "In Seerr: Settings → General → API Key (copy the key shown there)."

REQUEST_STATUS = {1: "pending", 2: "approved", 3: "declined", 4: "failed", 5: "completed"}
MEDIA_STATUS = {1: "unknown", 2: "pending", 3: "processing", 4: "partially available", 5: "available", 6: "blocklisted", 7: "deleted"}
FILTERS = {"all", "pending", "approved", "processing", "available", "failed", "unavailable", "completed"}
ADMIN = 2  # Seerr permission bit
USER_TYPES = {1: "Plex", 2: "Local", 3: "Jellyfin", 4: "Emby"}


def poster(path: str | None, size: str = "w300") -> str | None:
    """TMDB poster path -> ArrHub image-proxy path (served via /api/integrations/{id}/image)."""
    return f"/t/p/{size}{path}" if path and path.startswith("/") else None


class SeerrConnector(SeerrSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="seerr", name="Seerr", description="Media requests for Jellyfin/Plex (formerly Jellyseerr/Overseerr).",
        section="requests", default_port=5055, accent="#6366f1", icon="inbox", auth_method="X-Api-Key header",
        api_version="v1", docs_url="https://docs.seerr.dev/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_requests=True, has_library=True, has_users=True, has_settings=True),
    )

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-Api-Key": str(self.creds.get("api_key", ""))}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        status = await self.get("/api/v1/status")  # public
        if not isinstance(status, dict) or "version" not in status:
            raise ConnectorError("bad_response", "Response does not look like Seerr/Overseerr")
        counts = await self.get("/api/v1/request/count")  # requires a valid key
        return status.get("version"), {
            "update_available": status.get("updateAvailable"),
            "pending_requests": counts.get("pending") if isinstance(counts, dict) else None,
        }

    # ---- TMDB details via Seerr (cached a day) -------------------------------------
    async def _media_info(self, media_type: str, tmdb_id: int | None) -> dict[str, Any]:
        if not tmdb_id:
            return {}
        kind = "movie" if media_type == "movie" else "tv"

        async def load() -> dict[str, Any]:
            d = await self.get(f"/api/v1/{kind}/{tmdb_id}")
            date = d.get("releaseDate") or d.get("firstAirDate") or ""
            return {"title": d.get("title") or d.get("name"), "year": int(date[:4]) if date[:4].isdigit() else None,
                    "poster": poster(d.get("posterPath")), "overview": (d.get("overview") or "")[:600]}
        try:
            return await self.memoized(f"tmdb:{kind}:{tmdb_id}", 86400, load)
        except ConnectorError:
            return {}

    async def _enrich(self, items: list[dict]) -> list[dict]:
        sem = asyncio.Semaphore(8)

        async def one(it: dict) -> dict:
            async with sem:
                return it | await self._media_info(it.get("type") or "movie", it.get("tmdb_id"))
        return list(await asyncio.gather(*(one(i) for i in items)))

    @staticmethod
    def _request(q: dict) -> dict[str, Any]:
        media = q.get("media") or {}
        by = q.get("requestedBy") or {}
        return {
            "id": q.get("id"), "type": q.get("type") or media.get("mediaType"), "is4k": bool(q.get("is4k")),
            "status": REQUEST_STATUS.get(q.get("status"), "unknown"),
            "media_status": MEDIA_STATUS.get(media.get("status4k" if q.get("is4k") else "status"), "unknown"),
            "requested_by": by.get("displayName"), "requested_by_id": by.get("id"),
            "modified_by": (q.get("modifiedBy") or {}).get("displayName"), "created_at": q.get("createdAt"), "updated_at": q.get("updatedAt"),
            "seasons": sorted(s.get("seasonNumber") for s in q.get("seasons") or [] if s.get("seasonNumber") is not None),
            "tmdb_id": media.get("tmdbId"), "tvdb_id": media.get("tvdbId"), "media_id": media.get("id"),
        }

    async def _with_reasons(self, requests: list[dict]) -> list[dict]:
        """Why a request was declined or failed. Seerr keeps no reason on the request itself, but it logs what went wrong
        when it sent the title to Sonarr or Radarr."""
        failed = [q for q in requests if q["status"] == "failed"]
        rows: list[dict] = []
        if failed:
            async def load() -> list[dict]:
                data = await self.get("/api/v1/settings/logs", params={"take": 100, "skip": 0, "filter": "warn"}, retry=False)
                return [x for x in (data or {}).get("results") or [] if isinstance(x, dict)]
            try:
                rows = await self.memoized("problem-logs", 120, load)
            except ConnectorError:
                pass
        for q in requests:
            if q["status"] == "declined":
                q["reasons"] = [reason(f"{q.get('modified_by') or 'An admin'} declined it in Seerr.", "Request it again, or add it to Sonarr or Radarr directly.")]
            elif q["status"] == "failed":
                q["reasons"] = [self._send_failed(q, rows)]
            else:
                q["reasons"] = []
        return requests

    @staticmethod
    def _send_failed(q: dict, rows: list[dict]) -> dict:
        app = "Sonarr" if q.get("type") == "tv" else "Radarr"
        hit = next((x for x in rows if isinstance(x.get("data"), dict) and x["data"].get("requestId") == q["id"]), None)
        said = None
        if hit:
            near = [x for x in rows if x.get("label") == app and str(x.get("timestamp") or "")[:16] == str(hit.get("timestamp") or "")[:16]]
            said = next((str(x["data"]["errorMessage"]) for x in [hit, *near] if isinstance(x.get("data"), dict) and x["data"].get("errorMessage")), None) \
                or str(hit.get("message") or "") or None
        known = explain(said, app)
        return reason(f"Seerr couldn't hand it to {app}." + (f" {known['why']}" if known["why"] else ""),
                      f"Test {app} in Seerr (Settings → Services), then retry the request there or add the title to {app} directly.", said)

    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            count=self.get("/api/v1/request/count"),
            latest=self.get("/api/v1/request", params={"take": 3, "skip": 0, "sort": "added", "filter": "all"}),
        )
        c = r["count"] if isinstance(r["count"], dict) else {}
        latest = [self._request(q) for q in (r["latest"] or {}).get("results", [])] if isinstance(r["latest"], dict) else []
        return {k: c.get(k) for k in ("total", "pending", "approved", "processing", "available", "declined")} | {"latest": await self._enrich(latest)}

    # ---- generic app API -------------------------------------------------------------
    async def requests(self, filter: str = "all", page: int = 1, take: int = 24) -> dict[str, Any]:
        if filter not in FILTERS:
            raise ConnectorError("config", f"Unknown filter '{filter}'")
        page, take = max(1, page), max(1, min(take, 100))
        r = await self.soft(
            data=self.get("/api/v1/request", params={"take": take, "skip": (page - 1) * take, "filter": filter, "sort": "added", "sortDirection": "desc"}),
            count=self.get("/api/v1/request/count"),
        )
        if r["data"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't list requests")
        info = r["data"].get("pageInfo") or {}
        items = await self._with_reasons(await self._enrich([self._request(q) for q in r["data"].get("results") or []]))
        return {"items": items, "page": page, "pages": info.get("pages") or 1, "total": info.get("results", len(items)),
                "counts": r["count"] or {}}

    async def request_action(self, ids: list[int], action: str) -> None:
        if action not in ("approve", "decline"):
            raise ConnectorError("config", f"Unsupported request action '{action}'")
        for rid in ids:  # sequential: Seerr starts a search per approval
            await self.request("POST", f"/api/v1/request/{int(rid)}/{action}")

    async def users(self) -> list[dict[str, Any]]:
        data = await self.get("/api/v1/user", params={"take": 100, "skip": 0, "sort": "displayname"})
        users = (data or {}).get("results") or []
        sem = asyncio.Semaphore(8)

        async def quota(uid: int) -> dict | None:
            async with sem:
                try:
                    return await self.get(f"/api/v1/user/{uid}/quota")
                except ConnectorError:
                    return None
        quotas = await asyncio.gather(*(quota(u.get("id")) for u in users))

        def q(part: dict | None) -> dict | None:
            if not part:
                return None
            return {"limit": part.get("limit"), "days": part.get("days"), "used": part.get("used"),
                    "remaining": part.get("remaining"), "restricted": bool(part.get("restricted"))}
        return [{
            "id": u.get("id"), "name": u.get("displayName") or u.get("username") or f"User {u.get('id')}",
            "type": USER_TYPES.get(u.get("userType"), "Local"), "admin": bool((u.get("permissions") or 0) & ADMIN),
            "requests": u.get("requestCount"), "created_at": u.get("createdAt"),
            "quota": {"movie": q((qu or {}).get("movie")), "tv": q((qu or {}).get("tv"))},
        } for u, qu in zip(users, quotas)]

    async def recently_added(self) -> list[dict[str, Any]]:
        data = await self.get("/api/v1/media", params={"take": 24, "skip": 0, "filter": "allavailable", "sort": "mediaAdded"})
        items = [{"id": m.get("id"), "type": m.get("mediaType"), "tmdb_id": m.get("tmdbId"), "tvdb_id": m.get("tvdbId"),
                  "status": MEDIA_STATUS.get(m.get("status"), "unknown"), "added_at": m.get("mediaAddedAt") or m.get("createdAt")}
                 for m in (data or {}).get("results") or []]
        return await self._enrich(items)

    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(status=self.get("/api/v1/status"), about=self.get("/api/v1/settings/about"), count=self.get("/api/v1/request/count"))
        st, ab, c = r["status"] or {}, r["about"] or {}, r["count"] or {}
        notices = []
        if st.get("updateAvailable"):
            notices.append({"tone": "info", "text": f"Update available ({st.get('commitsBehind') or 'new'} commits behind)."})
        if st.get("restartRequired"):
            notices.append({"tone": "warn", "text": "Seerr needs a restart to apply settings changes."})
        return {"sections": [
            info_section("Server", [("Version", st.get("version")), ("Commit", (st.get("commitTag") or "")[:12]),
                                    ("Time zone", ab.get("tz")), ("App data", ab.get("appDataPath"))]),
            info_section("Requests", [("Total", ab.get("totalRequests") or c.get("total")), ("Pending", c.get("pending"), "warn" if c.get("pending") else None),
                                      ("Approved", c.get("approved")), ("Processing", c.get("processing")), ("Available", c.get("available")),
                                      ("Declined", c.get("declined")), ("Media items tracked", ab.get("totalMediaItems"))]),
        ], "notices": notices, "_partial": self.partial_errors or None}

    # ---- Discover (D42): Seerr as the catalogue and the way requests go --------------------------------
    DISCOVER = {"trending": "/discover/trending", "movies_popular": "/discover/movies", "shows_popular": "/discover/tv",
                "movies_upcoming": "/discover/movies/upcoming", "shows_upcoming": "/discover/tv/upcoming"}

    async def discover(self, chart: str, page: int = 1, genre: int | None = None) -> dict[str, Any]:
        if chart not in self.DISCOVER:
            raise ConnectorError("config", f"Seerr has no '{chart}' list")
        params: dict[str, Any] = {"page": page}
        if genre and chart in ("movies_popular", "shows_popular"):
            params["genre"] = str(int(genre))
        return await self.memoized(f"discover:{chart}:{page}:{genre}", 1800, lambda: self.get(f"/api/v1{self.DISCOVER[chart]}", params=params))

    async def search_titles(self, q: str, page: int = 1) -> dict[str, Any]:
        from urllib.parse import quote
        return await self.get(f"/api/v1/search?query={quote(q)}&page={int(page)}")  # Seerr rejects '+' for spaces

    async def title(self, kind: str, tmdb_id: int) -> dict[str, Any]:
        path = f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{int(tmdb_id)}"
        return await self.memoized(f"title:{path}", 300, lambda: self.get(path))

    async def similar_titles(self, kind: str, tmdb_id: int) -> dict[str, Any]:
        path = f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{int(tmdb_id)}/recommendations"
        return await self.memoized(f"similar:{path}", 3600, lambda: self.get(path, params={"page": 1}))

    async def pending(self) -> list[dict[str, Any]]:
        """Requests waiting for approval (TMDB ids only, no poster lookups)."""
        data = await self.memoized("pending", 20, lambda: self.get("/api/v1/request", params={"take": 100, "skip": 0, "filter": "pending", "sort": "added"}))
        return [{"type": r["type"], "tmdb": r["tmdb_id"], "id": r["id"]} for r in (self._request(q) for q in (data or {}).get("results") or []) if r["tmdb_id"]]

    async def arrived_requests(self) -> list[dict[str, Any]]:
        """Every requested title that can be watched by now (all of it, or some episodes), once per title."""
        async def load() -> list[dict[str, Any]]:
            out: dict[tuple, dict[str, Any]] = {}
            skip = 0
            while skip < 5000:
                data = await self.get("/api/v1/request", params={"take": 100, "skip": skip, "filter": "all", "sort": "added"}) or {}
                rows = data.get("results") or []
                for q in (self._request(x) for x in rows):
                    if q["media_status"] in ("available", "partially available") and q["tmdb_id"]:
                        out.setdefault((q["type"], q["tmdb_id"]), {k: q[k] for k in ("type", "tmdb_id", "tvdb_id", "created_at")})
                skip += 100
                if len(rows) < 100:
                    break
            return list(out.values())
        return await self.memoized("arrived", 300, load)

    async def create_request(self, kind: str, tmdb_id: int, seasons: list[int] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"mediaType": "movie" if kind == "movie" else "tv", "mediaId": int(tmdb_id)}
        if kind != "movie":
            body["seasons"] = sorted({int(x) for x in seasons}) if seasons else "all"
        try:
            data = await self.request("POST", "/api/v1/request", json=body)
        except ConnectorError as e:
            if e.status_code == 409:
                raise ConnectorError("config", "Seerr already has a request for this title") from e
            raise
        for k in [k for k in self.memo if k == "pending" or k.startswith("title:")]:
            self.memo.pop(k, None)
        return {"id": (data or {}).get("id"), "status": REQUEST_STATUS.get((data or {}).get("status"), "unknown")}

    # ---- cross-app (timeline / search / activity) -----------------------------------------
    async def media_detail(self, kind: str, tmdb_id: int) -> dict[str, Any] | None:
        kind = "tv" if kind in ("tv", "series") else "movie"
        try:
            d = await self.get(f"/api/v1/{kind}/{int(tmdb_id)}")
        except ConnectorError as e:
            if e.kind == "not_found":
                return None
            raise
        mi = d.get("mediaInfo") or {}
        reqs = [{"id": r.get("id"), "status": REQUEST_STATUS.get(r.get("status"), "unknown"), "is4k": bool(r.get("is4k")),
                 "requested_by": (r.get("requestedBy") or {}).get("displayName"), "modified_by": (r.get("modifiedBy") or {}).get("displayName"),
                 "created_at": r.get("createdAt"), "updated_at": r.get("updatedAt"), "type": kind} for r in mi.get("requests") or []]
        await self._with_reasons(reqs)
        date = d.get("releaseDate") or d.get("firstAirDate") or ""
        return {"title": d.get("title") or d.get("name"), "year": int(date[:4]) if date[:4].isdigit() else None,
                "poster": poster(d.get("posterPath")), "overview": (d.get("overview") or "")[:600],
                "media_status": MEDIA_STATUS.get(mi.get("status"), "unknown") if mi else "not requested",
                "requests": sorted(reqs, key=lambda r: r["created_at"] or ""), "external": f"/{kind}/{int(tmdb_id)}",
                "imdb": (d.get("externalIds") or {}).get("imdbId"), "tvdb": (d.get("externalIds") or {}).get("tvdbId")}

    async def media_record(self, kind: str, tmdb_id: int) -> dict[str, Any]:
        """What Seerr keeps about a title: its record, who asked for it, and the title's other ids."""
        try:
            d = await self.get(f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{int(tmdb_id)}")
        except ConnectorError as e:
            if e.kind != "not_found":
                raise
            d = {}
        mi, ids = d.get("mediaInfo") or {}, d.get("externalIds") or {}
        reqs = mi.get("requests") or []
        return {"id": mi.get("id") if MEDIA_STATUS.get(mi.get("status")) != "blocklisted" else None, "requests": len(reqs),
                "requested_by": [(q.get("requestedBy") or {}).get("displayName") for q in reqs], "tvdb": ids.get("tvdbId"), "imdb": ids.get("imdbId")}

    async def remove_media(self, media_id: int) -> None:
        """Forget a title with all its requests. It can be requested again."""
        await self.request("DELETE", f"/api/v1/media/{int(media_id)}", expect_json=False)
        for k in [k for k in self.memo if k == "pending" or k.startswith("title:")]:
            self.memo.pop(k, None)

    async def search(self, q: str) -> list[dict[str, Any]]:
        from urllib.parse import quote
        data = await self.get(f"/api/v1/search?query={quote(q)}&page=1")
        out = []
        for r in (data or {}).get("results") or []:
            if r.get("mediaType") not in ("movie", "tv"):
                continue
            date = r.get("releaseDate") or r.get("firstAirDate") or ""
            year = int(date[:4]) if date[:4].isdigit() else None
            title = r.get("title") or r.get("name")
            status = MEDIA_STATUS.get((r.get("mediaInfo") or {}).get("status"), "not requested")
            out.append({"title": title, "subtitle": " · ".join(str(b) for b in (year, "Series" if r["mediaType"] == "tv" else "Movie", status) if b),
                        "image": poster(r.get("posterPath")), "external": f"/{r['mediaType']}/{r.get('id')}",
                        "timeline": ref(r["mediaType"], title, r.get("id"), None, None, year)})
        return out[:8]

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.get("/api/v1/request", params={"take": limit, "skip": 0, "filter": "all", "sort": "modified"})
        rows = await self._with_reasons(await self._enrich([self._request(q) for q in (data or {}).get("results") or []]))
        out = []
        for r in rows:
            name = r.get("title") or f"{'Series' if r['type'] == 'tv' else 'Movie'} #{r['id']}"
            tl = ref(r["type"], r.get("title"), r.get("tmdb_id"), r.get("tvdb_id"), None, r.get("year"))
            extra = {"image": r.get("poster"), "media_status": r.get("media_status"), "request_status": r.get("status"), "reasons": r["reasons"]}
            out.append(event(r["created_at"], "requested", name, f"by {r.get('requested_by') or 'someone'}", path="requests", timeline=tl) | extra)
            if r["status"] in ("approved", "declined") and r.get("updated_at"):
                out.append(event(r["updated_at"], r["status"], name, f"by {r.get('modified_by') or 'an admin'}", path="requests", timeline=tl) | extra)
        return out
