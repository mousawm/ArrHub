import json
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..reasons import explain_all, reason, short
from ..redact import mask_secrets
from .lingarr_settings import LingarrSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec, event, info_section

JOB_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,80}$")
LANG_RE = re.compile(r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,4})?$")
JOB_ACTIONS = {"cancel", "remove", "retry", "resume"}
MEDIA_TYPES = {"Movie", "Show", "Season", "Episode"}
SHOW_PAGES = 30  # 3,000 shows when looking a show up by id


def _lang(code: Any) -> str:
    return str(code or "").lower().replace("_", "-").split("-")[0]


def _source_subtitle(subs: list[dict], sources: list[str]) -> tuple[dict, str] | None:
    """First source language (in Lingarr's order) that has a subtitle, preferring one without a caption tag (sdh/forced)."""
    for code in sources:
        hits = [x for x in subs if _lang(_pick(x, "language")) == _lang(code)]
        if hits:
            return sorted(hits, key=lambda x: 1 if _pick(x, "caption") else 0)[0], code
    return None
STATUS = {"pending": "pending", "inprogress": "in_progress", "completed": "completed", "failed": "failed",
          "cancelled": "cancelled", "interrupted": "interrupted"}
LEVELS = {"information": "info", "warning": "warn", "critical": "fatal", "error": "error", "debug": "debug", "trace": "trace"}
JOB_LABELS = {"SyncMovieJob": "Sync movies from Radarr", "SyncShowJob": "Sync shows from Sonarr",
              "AutomatedTranslationJob": "Automated translation", "CleanupJob": "Clean up", "StatisticsJob": "Update statistics"}

WHERE = ("Generate an API key in Lingarr's settings (authentication section). Leave empty if you "
         "turned authentication off during Lingarr's onboarding.")


def _pick(d: Any, *keys: str) -> Any:
    if not isinstance(d, dict):
        return None
    lower = {k.lower(): v for k, v in d.items()}
    for k in keys:
        if k.lower() in lower and lower[k.lower()] not in (None, ""):
            return lower[k.lower()]
    return None


class LingarrConnector(LingarrSettingsMixin, BaseConnector):
    """Lingarr (github.com/lingarr-translate/lingarr), ASP.NET API under /api.

    Auth: optional X-Api-Key header (only enforced when Lingarr's user auth is enabled).
    GET /api/Version is anonymous; GET /api/Statistics requires auth, so it validates the key.
    """

    meta = ConnectorMeta(
        type="lingarr", name="Lingarr", description="Translates subtitles automatically using MT/LLM services.",
        section="media", default_port=9876, accent="#8b5cf6", icon="languages", auth_method="X-Api-Key header (optional)",
        api_version="api", docs_url="https://github.com/lingarr-translate/lingarr",
        fields=[FieldSpec(key="api_key", label="API key", type="password", secret=True, required=False,
                          placeholder="Only if authentication is enabled in Lingarr", where_to_find=WHERE)],
        capabilities=Capabilities(has_translations=True, has_library=True, has_stats=True, has_tasks=True, has_logs=True, has_settings=True),
    )

    def default_headers(self) -> dict[str, str]:
        h = super().default_headers()
        if self.creds.get("api_key"):
            h["X-Api-Key"] = str(self.creds["api_key"])
        return h

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        info = await self.get("/api/Version")
        if not isinstance(info, dict):
            raise ConnectorError("bad_response", "Response does not look like Lingarr")
        version = _pick(info, "currentVersion", "version")
        # Authenticated probe: distinguishes 'onboarding not finished' (403) from a bad key (401).
        try:
            resp = await self.client().get("/api/Statistics")
        except httpx.HTTPError as e:
            raise ConnectorError("unreachable", f"Statistics request failed: {e}") from e
        if resp.status_code == 403 and "onboarding" in resp.text.lower():
            raise ConnectorError("config", "Lingarr hasn't finished onboarding. Open Lingarr once to complete setup.")
        if resp.status_code == 401:
            raise ConnectorError("auth", "Lingarr requires authentication: add a valid API key")
        stats = self._handle(resp, expect_json=True)
        return (str(version) if version else None), {
            "latest_version": _pick(info, "latestVersion"),
            "update_available": _pick(info, "newVersion", "updateAvailable"),
            "total_translations": _pick(stats, "totalLinesTranslated", "totalFilesTranslated", "totalTranslations"),
        }

    async def fetch_summary(self) -> dict[str, Any]:
        """Only fields confirmed in Lingarr's controllers; DTO property names are read defensively."""
        r = await self.soft(
            active=self.get("/api/TranslationRequest/active"),
            recent=self.get("/api/TranslationRequest/requests", params={"pageSize": 10, "pageNumber": 1}),
            stats=self.get("/api/Statistics"),
        )
        active = r["active"] if isinstance(r["active"], list) else []
        def status(x: Any) -> str:
            return str(_pick(x, "status") or "").lower()
        items = _pick(r["recent"], "items", "data", "results") if isinstance(r["recent"], dict) else r["recent"]
        items = items if isinstance(items, list) else []
        done = next((x for x in items if status(x) == "completed"), None)
        def title(x: Any) -> str | None:
            return _pick(x, "title", "mediaTitle", "subtitleToTranslate")
        return {
            "active": len(active) if r["active"] is not None else None,
            "in_progress": sum(1 for x in active if status(x) in ("inprogress", "in_progress", "1")),
            "queued": sum(1 for x in active if status(x) in ("pending", "0")),
            "last_completed": {"title": title(done), "completed_at": _pick(done, "completedAt", "updatedAt"),
                               "target": _pick(done, "targetLanguage")} if done else None,
            "total_files": _pick(r["stats"], "totalFilesTranslated"),
            "total_lines": _pick(r["stats"], "totalLinesTranslated"),
        }

    # ---- Stage 10 ops. Verified against Lingarr's source (Lingarr.Server/Controllers, Lingarr.Core/Entities):
    # JSON is camelCase with string enums; TranslationRequest {id, jobId, mediaId, title, sourceLanguage,
    # targetLanguage, mediaType, status, completedAt, errorMessage, createdAt, updatedAt}.
    @staticmethod
    def _status(v: Any) -> str:
        return STATUS.get(str(v or "").lower(), str(v or "unknown").lower())

    def _job(self, x: dict) -> dict[str, Any]:
        return {"id": x.get("id"), "title": x.get("title"), "source": x.get("sourceLanguage"), "target": x.get("targetLanguage"),
                "media_type": x.get("mediaType"), "media_id": x.get("mediaId"), "status": self._status(x.get("status")),
                "created": x.get("createdAt"), "updated": x.get("updatedAt"), "completed": x.get("completedAt"),
                "error": mask_secrets(x.get("errorMessage")), "progress": x.get("progress"),
                "reasons": self._why(self._status(x.get("status")), x.get("errorMessage"))}

    @staticmethod
    def _why(status: str, error: str | None) -> list[dict]:
        if status not in ("failed", "interrupted"):
            return []
        if error:
            return explain_all([error], "Lingarr")
        return [reason("Lingarr was stopped while it was translating.", "Resume it.") if status == "interrupted"
                else reason("Lingarr didn't say why it failed.", "Open the job for its step-by-step history, or retry it.")]

    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(info=self.get("/api/Version"), stats=self.get("/api/Statistics"), langs=self.languages(),
                            active=self.get("/api/TranslationRequest/active"))
        i, st, langs = r["info"] or {}, r["stats"] or {}, r["langs"] or {}
        active = r["active"] if isinstance(r["active"], list) else []
        notices = []
        if _pick(i, "newVersion"):
            notices.append({"tone": "info", "text": f"Lingarr {_pick(i, 'latestVersion') or 'update'} is available."})
        if r["langs"] is not None and not langs.get("target"):
            notices.append({"tone": "warn", "text": "No target languages are set in Lingarr, so nothing can be translated yet."})
        names = lambda xs: ", ".join(x["name"] or x["code"] for x in xs) or None  # noqa: E731
        return {"sections": [
            info_section("Lingarr", [("Version", _pick(i, "currentVersion")), ("Latest", _pick(i, "latestVersion")),
                                     ("Update available", bool(_pick(i, "newVersion")), "warn" if _pick(i, "newVersion") else None)]),
            info_section("Translation", [("Active jobs", sum(1 for a in active if self._status(_pick(a, "status")) == "in_progress")),
                                         ("Queued", sum(1 for a in active if self._status(_pick(a, "status")) == "pending")),
                                         ("Source languages", names(langs.get("source") or [])),
                                         ("Target languages", names(langs.get("target") or []))]),
            info_section("Totals", [("Files translated", _pick(st, "totalFilesTranslated")), ("Lines translated", _pick(st, "totalLinesTranslated")),
                                    ("Characters translated", _pick(st, "totalCharactersTranslated")), ("Movies", _pick(st, "totalMovies")),
                                    ("Episodes", _pick(st, "totalEpisodes")), ("Subtitles", _pick(st, "totalSubtitles"))]),
        ], "notices": notices, "_partial": self.partial_errors or None}

    async def languages(self) -> dict[str, list[dict[str, str]]]:
        async def setting(key: str) -> list[dict[str, str]]:
            raw = await self.get(f"/api/Setting/{key}")
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                return []
            return [{"code": x.get("code"), "name": x.get("name")} for x in data or [] if isinstance(x, dict) and x.get("code")]
        r = await self.soft(source=setting("source_languages"), target=setting("target_languages"))
        return {"source": r["source"] or [], "target": r["target"] or []}

    async def jobs(self, search: str = "", page: int = 1, page_size: int = 50) -> dict[str, Any]:
        # Lingarr quirk: orderBy=CreatedAt with ascending=true sorts newest first.
        params: dict[str, Any] = {"orderBy": "CreatedAt", "ascending": "true", "pageSize": page_size, "pageNumber": page}
        if search:
            params["searchQuery"] = search[:100]
        data = await self.get("/api/TranslationRequest/requests", params=params)
        items = [self._job(x) for x in (_pick(data, "items") or [])]
        running = [j for j in items if j["status"] == "in_progress"][:5]
        if running:
            det = await self.soft(**{f"j{j['id']}": self.get(f"/api/TranslationRequest/{int(j['id'])}") for j in running})
            for j in running:
                d = det.get(f"j{j['id']}")
                if isinstance(d, dict):
                    j["progress"] = d.get("progress")
        return {"items": items, "total": _pick(data, "totalCount") or len(items), "page": page, "page_size": page_size}

    async def job_detail(self, job_id: int) -> dict[str, Any]:
        d = await self.get(f"/api/TranslationRequest/{int(job_id)}")
        out = self._job(d)
        out["events"] = [{"ts": e.get("createdAt"), "status": self._status(e.get("status")), "message": mask_secrets(e.get("message"))}
                         for e in d.get("events") or []]
        out["stack"] = mask_secrets(d.get("stackTrace") or "")[:4000] or None
        out["source_file"] = d.get("subtitleToTranslate")
        out["translated_file"] = d.get("translatedSubtitle")
        return out

    async def job_action(self, job_id: int, action: str) -> dict[str, Any]:
        if action not in JOB_ACTIONS:
            raise ConnectorError("config", f"Unsupported action '{action}'")
        d = await self.get(f"/api/TranslationRequest/{int(job_id)}")
        # The endpoints bind a full TranslationRequest (required members), but only use its id.
        body = {k: d.get(k) for k in ("id", "jobId", "mediaId", "title", "sourceLanguage", "targetLanguage", "mediaType", "status")}
        resp = await self.request("POST", f"/api/TranslationRequest/{action}", json=body, expect_json=False)
        return {"job": self._job(d), "message": mask_secrets(resp.text.strip().strip('"'))[:300]}

    async def stats(self, days: int = 30) -> dict[str, Any]:
        days = max(1, min(int(days), 365))
        r = await self.soft(total=self.get("/api/Statistics"), daily=self.get(f"/api/Statistics/daily/{days}"))
        t = r["total"] or {}
        def top(key: str) -> list[dict[str, Any]]:
            d = _pick(t, key) or {}
            return sorted(({"name": k, "count": v} for k, v in d.items() if isinstance(v, (int, float))), key=lambda x: -x["count"])
        daily = [{"date": str(_pick(x, "date"))[:10], "count": _pick(x, "translationCount") or 0} for x in (r["daily"] or []) if isinstance(x, dict)]
        return {"days": days, "totals": {"files": _pick(t, "totalFilesTranslated"), "lines": _pick(t, "totalLinesTranslated"),
                                         "characters": _pick(t, "totalCharactersTranslated"), "movies": _pick(t, "totalMovies"),
                                         "episodes": _pick(t, "totalEpisodes"), "subtitles": _pick(t, "totalSubtitles")},
                "by_service": top("translationsByService"), "by_model": top("translationsByModel"),
                "by_language": top("subtitlesByLanguage"), "by_media_type": top("translationsByMediaType"),
                "daily": sorted(daily, key=lambda x: x["date"]), "_partial": self.partial_errors or None}

    async def media(self, kind: str = "movies", search: str = "", page: int = 1, page_size: int = 30) -> dict[str, Any]:
        if kind not in ("movies", "shows"):
            raise ConnectorError("config", "kind must be movies or shows")
        params: dict[str, Any] = {"pageSize": page_size, "pageNumber": page, "orderBy": "Title", "ascending": "true"}
        if search:
            params["searchQuery"] = search[:100]
        data = await self.get(f"/api/Media/{kind}", params=params)
        items = []
        for m in _pick(data, "items") or []:
            if kind == "movies":
                subs = [{"language": s.get("language"), "caption": s.get("caption"), "format": s.get("format"), "file": s.get("fileName")}
                        for s in m.get("subtitles") or []]
                items.append({"id": m.get("id"), "media_type": "Movie", "arr_id": m.get("radarrId"), "title": m.get("title"),
                              "added": m.get("dateAdded"), "subtitles": subs, "include": m.get("includeInTranslation", True)})
            else:
                seasons = m.get("seasons") or []
                items.append({"id": m.get("id"), "media_type": "Show", "arr_id": m.get("sonarrId"), "title": m.get("title"),
                              "added": m.get("dateAdded"), "seasons": len(seasons),
                              "episodes": sum(len(s.get("episodes") or []) for s in seasons if isinstance(s, dict)) or None,
                              "include": m.get("includeInTranslation", True)})
        return {"items": items, "total": _pick(data, "totalCount") or len(items), "page": page, "page_size": page_size}

    async def translate(self, media_type: str, media_ids: list[int], target: str, show_id: int | None = None,
                        show_title: str = "") -> dict[str, Any]:
        if media_type not in MEDIA_TYPES:
            raise ConnectorError("config", "Invalid media type")
        if not LANG_RE.match(target or ""):
            raise ConnectorError("config", "Invalid target language")
        langs = await self.languages()
        if langs["target"] and target not in {x["code"] for x in langs["target"]}:
            raise ConnectorError("config", f"'{target}' isn't one of Lingarr's target languages (set them in Lingarr's settings)")
        if media_type in ("Movie", "Show"):
            await self.request("POST", "/api/Translate/bulk", json={"mediaIds": [int(i) for i in media_ids], "targetLanguage": target,
                                                                    "mediaType": media_type}, expect_json=False)
            return {"queued": None, "skipped": {}}
        if not langs["source"]:
            raise ConnectorError("config", "Lingarr has no source languages set, so it has nothing to translate from (set them in Lingarr's settings)")
        # Lingarr's bulk endpoint only acts on movies and whole shows; it answers 200 and does nothing for
        # seasons or episodes. Those go one subtitle file at a time, picked the way Lingarr's bulk picks it.
        return await self._translate_files(media_type, [int(i) for i in media_ids], target, show_id, show_title,
                                           [x["code"] for x in langs["source"]])

    async def _shows_with(self, show_id: int | None, title: str, ids: set[int], media_type: str) -> list[dict]:
        def has(show: dict) -> bool:
            if show_id is not None:
                return _pick(show, "id") == show_id
            for season in _pick(show, "seasons") or []:
                if media_type == "Season" and _pick(season, "id") in ids:
                    return True
                if media_type == "Episode" and any(_pick(e, "id") in ids for e in _pick(season, "episodes") or []):
                    return True
            return False

        async def page(n: int, q: str = "") -> list[dict]:
            params: dict[str, Any] = {"pageSize": 100, "pageNumber": n, "orderBy": "Title", "ascending": "true"}
            if q:
                params["searchQuery"] = q[:100]
            return _pick(await self.get("/api/Media/shows", params=params), "items") or []

        if title:
            found = [s for s in await page(1, title) if has(s)]
            if found:
                return found
        found = []
        for n in range(1, SHOW_PAGES + 1):
            rows = await page(n)
            found += [s for s in rows if has(s)]
            if (show_id is not None and found) or len(rows) < 100:
                break
        return found

    async def _translate_files(self, media_type: str, ids: list[int], target: str, show_id: int | None, show_title: str,
                               sources: list[str]) -> dict[str, Any]:
        want = set(ids)
        shows = await self._shows_with(show_id, show_title, want, media_type)
        skipped: dict[str, list[int]] = {}
        queued = 0
        seen: set[int] = set()

        def skip(reason: str, eid: int) -> None:
            skipped.setdefault(reason, []).append(eid)

        for show in shows:
            for season in _pick(show, "seasons") or []:
                eps = _pick(season, "episodes") or []
                eps = eps if media_type == "Season" and _pick(season, "id") in want else [e for e in eps if _pick(e, "id") in want]
                if not eps:
                    continue
                if not _pick(season, "path"):
                    for e in eps:
                        skip("no season folder in Lingarr", _pick(e, "id"))
                    continue
                subs = await self.request("POST", "/api/Subtitle/season", json={"seasonId": _pick(season, "id")}) or []
                for e in eps:
                    eid = _pick(e, "id")
                    seen.add(eid)
                    fn = _pick(e, "fileName")
                    if not fn or not _pick(e, "path"):
                        skip("no video file in Lingarr", eid)
                        continue
                    mine = [x for x in subs if (_pick(x, "fileName") or "") == fn or (_pick(x, "fileName") or "").startswith(fn + ".")]
                    src = _source_subtitle(mine, sources)
                    if not src:
                        skip("no subtitle in a source language", eid)
                        continue
                    sub, code = src
                    if any(_lang(_pick(x, "language")) == _lang(target) and str(_pick(x, "caption") or "").lower() == str(_pick(sub, "caption") or "").lower()
                           for x in mine):
                        skip("already translated", eid)
                        continue
                    await self.request("POST", "/api/Translate/file", json={
                        "mediaId": eid, "mediaType": "Episode", "subtitlePath": _pick(sub, "path"), "targetLanguage": target,
                        "sourceLanguage": code, "subtitleFormat": _pick(sub, "format")})
                    queued += 1
        if media_type == "Episode":
            for eid in want - seen:
                skip("not found in Lingarr", eid)
        return {"queued": queued, "skipped": skipped}

    async def tasks(self) -> list[dict[str, Any]]:
        data = await self.get("/api/Schedule/jobs")
        out = []
        for j in data or []:
            jid = str(j.get("id") or "")
            state = str(j.get("lastJobState") or "").lower() or None
            out.append({"id": jid, "name": JOB_LABELS.get(jid) or re.sub(r"(?<!^)(?=[A-Z])", " ", jid.removesuffix("Job")) or jid,
                        "category": None, "description": f"Schedule: {j['cron']}" if j.get("cron") else None,
                        "state": "running" if j.get("isCurrentlyRunning") else "idle", "progress": None,
                        "last": {"status": {"succeeded": "completed"}.get(state or "", state), "started": None, "ended": j.get("lastExecution"), "error": None}
                        if j.get("lastExecution") else None,
                        "runnable": True, "next_run": j.get("nextExecution")})
        return out

    async def task_run(self, task_id: str) -> None:
        if not JOB_RE.match(task_id or ""):
            raise ConnectorError("config", "Invalid job name")
        await self.request("POST", "/api/Schedule/job/start", json={"jobName": task_id}, expect_json=False)

    @staticmethod
    def _log(j: dict) -> dict[str, Any]:
        level = str(_pick(j, "LogLevelString") or "").lower()
        return {"time": _pick(j, "Timestamp"), "level": LEVELS.get(level, level or "info"),
                "logger": _pick(j, "FormattedSource", "Category") or "", "message": mask_secrets(_pick(j, "Message") or "")}

    async def log_stream(self) -> AsyncIterator[dict[str, Any]]:
        """Relay Lingarr's SSE log stream (GET /api/Logs/stream: 100 recent entries, then new ones every ~2 s)."""
        try:
            async with self.client().stream("GET", "/api/Logs/stream", headers={"Accept": "text/event-stream"},
                                            timeout=httpx.Timeout(10.0, read=None)) as resp:
                if resp.status_code in (401, 403):
                    raise ConnectorError("auth", f"HTTP {resp.status_code}: credentials rejected", resp.status_code)
                if resp.status_code >= 400:
                    raise ConnectorError("bad_response", f"HTTP {resp.status_code} from the log stream", resp.status_code)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        yield self._log(json.loads(line[5:].strip()))
                    except (ValueError, AttributeError):
                        continue
        except httpx.HTTPError as e:
            raise ConnectorError("unreachable", f"Log stream failed: {e.__class__.__name__}") from e

    # ---- cross-app ----------------------------------------------------------------------
    async def translation_for(self, kind: str, arr_id: int | None, title: str) -> dict[str, Any] | None:
        """Lingarr's view of one movie/series for the Media Timeline (matched by Radarr/Sonarr id, then title)."""
        lkind = "movies" if kind == "movie" else "shows"
        r = await self.soft(media=self.media(lkind, title, 1, 20), jobs=self.jobs(title, 1, 50), langs=self.languages())
        items = (r["media"] or {}).get("items") or []
        m = next((x for x in items if arr_id and x.get("arr_id") == arr_id), None) or \
            next((x for x in items if (x.get("title") or "").lower() == title.lower()), None)
        jobs = (r["jobs"] or {}).get("items") or []
        if kind == "movie":
            jobs = [j for j in jobs if j["media_type"] == "Movie" and (not m or j["media_id"] in (None, m["id"]))]
        else:
            jobs = [j for j in jobs if j["media_type"] in ("Episode", "Season", "Show") and (j["title"] or "").lower().startswith(title.lower())]
        if not m and not jobs:
            return None
        return {"media": m, "jobs": jobs[:20], "targets": (r["langs"] or {}).get("target") or []}

    async def translation_coverage(self, kind: str, arr_id: int, title: str) -> dict[str, Any]:
        """Lingarr's ids and latest translation job per target language, per episode ("season:episode") or for the movie."""
        lkind = "movies" if kind == "movie" else "shows"
        params = {"pageSize": 20, "pageNumber": 1, "orderBy": "Title", "ascending": "true", "searchQuery": title[:100]}
        r = await self.soft(media=self.get(f"/api/Media/{lkind}", params=params), by_title=self.jobs(title, 1, 100),
                            recent=self.jobs("", 1, 100), langs=self.languages())
        rows = _pick(r["media"], "items") or []
        arr_key = "radarrId" if kind == "movie" else "sonarrId"
        m = next((x for x in rows if arr_id and _pick(x, arr_key) == arr_id), None) or \
            next((x for x in rows if str(_pick(x, "title") or "").lower() == title.lower()), None)
        keys: dict[Any, str] = {}
        if m and kind == "movie":
            keys[_pick(m, "id")] = "movie"
        elif m:
            for season in _pick(m, "seasons") or []:
                for e in _pick(season, "episodes") or []:
                    keys[_pick(e, "id")] = f"{_pick(season, 'seasonNumber')}:{_pick(e, 'episodeNumber')}"
        jobs: dict[Any, dict] = {}
        for src in ("by_title", "recent"):
            for j in (r[src] or {}).get("items") or []:
                jobs.setdefault(j["id"], j)
        want_type = "Movie" if kind == "movie" else "Episode"
        items: dict[str, dict[str, Any]] = {k: {"lingarr_id": lid, "translations": []} for lid, k in keys.items()}
        for j in sorted(jobs.values(), key=lambda j: j.get("created") or "", reverse=True):  # newest first
            key = keys.get(j.get("media_id")) if j.get("media_type") == want_type else None
            if key is None:
                continue
            tr = items[key]["translations"]
            if not any(t["target"] == j.get("target") for t in tr):
                tr.append({"job_id": j["id"], "target": j.get("target"), "source": j.get("source"), "status": j["status"],
                           "progress": j.get("progress"), "error": j.get("error"), "reasons": j.get("reasons") or [], "updated": j.get("completed") or j.get("updated")})
        langs = r["langs"] or {}
        return {"media_id": _pick(m, "id") if m else None, "items": items, "targets": langs.get("target") or [], "sources": langs.get("source") or []}

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.jobs("", 1, limit)
        out = []
        for j in data["items"]:
            if j["status"] not in ("completed", "failed"):
                continue
            verb = "Translated" if j["status"] == "completed" else "Translation failed"
            out.append(event(j.get("completed") or j.get("updated"), "translated" if j["status"] == "completed" else "failed",
                             j.get("title") or "Unknown", f"{verb} {j.get('source') or '?'} → {j.get('target') or '?'}" + (f": {short(j['reasons'])}" if j["reasons"] else ""), path=f"jobs?id={j['id']}"))
        return out
