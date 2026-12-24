"""Bazarr (github.com/morpheus65535/bazarr), Flask-RESTx API under /api, X-API-KEY header.

Verified against Bazarr's source (bazarr/api/*). Searches and "search all" are queued by Bazarr as
background jobs (jobs_queue), so these calls return quickly. /api/system/jobs only exists on
recent versions and is read softly.
"""
import re
from typing import Any

from ..reasons import explain_all, reason
from ..redact import mask_secrets
from .bazarr_settings import BazarrSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field, event, info_section, iso_ts

WHERE = "In Bazarr: Settings → General → Security → API Key."
TASK_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
LANG_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
# HistoryAction enum in Bazarr's frontend (components/bazarr/HistoryIcon.tsx)
HISTORY_ACTIONS = {0: "deleted", 1: "downloaded", 2: "manual", 3: "upgraded", 4: "uploaded", 5: "synced", 6: "translated", 7: "extracted"}
HISTORY_LABEL = {"deleted": "Deleted", "downloaded": "Downloaded", "manual": "Manual download", "upgraded": "Upgraded",
                 "uploaded": "Uploaded", "synced": "Synced", "translated": "Translated", "extracted": "Extracted from video"}
TIMEFRAMES = {"week", "month", "trimester", "year"}
SUBTITLE_FILES = (".srt", ".ass", ".ssa", ".sub", ".smi", ".txt", ".mpl")  # SUBTITLE_EXTENSIONS in Bazarr: it refuses anything else
UPLOAD_TIMEOUT_S = 90  # older versions save (and sync) an uploaded subtitle before they answer
NOT_TEXT = (b"\x00\x00\x01\xba", b"PK\x03\x04", b"Rar!", b"7z\xbc\xaf", b"\x1f\x8b")  # VobSub pictures and archives, whatever the name says


def _lang(x: Any) -> dict[str, Any] | None:
    if not isinstance(x, dict):
        return None
    return {"code": x.get("code2") or x.get("code3"), "name": x.get("name") or x.get("code2"), "forced": bool(x.get("forced")), "hi": bool(x.get("hi"))}


def _flag(b: bool) -> str:
    return "true" if b else "false"


def _code(sub: dict) -> str | None:
    c = sub.get("code2") or sub.get("code3")
    return str(c).lower() if c else None


def variant(code: str, forced: bool = False, hi: bool = False) -> str:
    """The kinds of subtitle that can be next to each other for one language: "ar", "ar:hi" and "ar:forced"."""
    return code.lower() + (":forced" if forced else ":hi" if hi else "")


def _variants(subs: Any) -> set[str]:
    return {variant(c, bool(s.get("forced")), bool(s.get("hi"))) for s in subs or [] if (c := _code(s))}


def _there(x: dict) -> tuple[list[str], list[str]]:
    """What an episode or movie doesn't need any more, and which subtitle files it has. A normal and a hearing-impaired
    one stand in for each other, unless Bazarr still wants that very one (it can be told to ignore built-in ones)."""
    files = _variants(s for s in x.get("subtitles") or [] if s.get("path"))
    have, missing = _variants(x.get("subtitles")), _variants(x.get("missing_subtitles"))
    either = have | {v.removesuffix(":hi") if v.endswith(":hi") else f"{v}:hi" for v in have if not v.endswith(":forced")}
    return sorted((either - missing) | files), sorted(files)


def _file_name(path: Any) -> str | None:
    return re.split(r"[\\/]", str(path))[-1] or None if path else None


def _throttled(p: dict) -> bool:
    return str(p.get("status") or "").lower() not in ("good", "ok", "")


class BazarrConnector(BazarrSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="bazarr", name="Bazarr", description="Finds and downloads subtitles for Sonarr and Radarr.",
        section="media", default_port=6767, accent="#14b8a6", icon="captions", auth_method="X-API-KEY header",
        api_version="v1", docs_url="https://wiki.bazarr.media/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_subtitles=True, has_history=True, has_tasks=True, has_logs=True, has_settings=True),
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
            "throttled": [{"name": p.get("name"), "status": p.get("status"), "retry": p.get("retry"), "reasons": explain_all([p.get("status")], "Bazarr")}
                          for p in (prov or []) if _throttled(p)][:5],
        }

    # ---- status ----------------------------------------------------------------------
    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(status=self.get("/api/system/status"), health=self.get("/api/system/health"), badges=self.get("/api/badges"))
        s = (r["status"] or {}).get("data") or {} if isinstance(r["status"], dict) else {}
        b = r["badges"] if isinstance(r["badges"], dict) else {}
        health = (r["health"] or {}).get("data") if isinstance(r["health"], dict) else None
        notices = [{"tone": "warn", "text": mask_secrets(f"{h.get('object')}: {h.get('issue')}" if h.get("object") else str(h.get("issue")))} for h in health or [] if isinstance(h, dict)]
        if b.get("sonarr_signalr") not in (None, "", "LIVE") and s.get("sonarr_version"):
            notices.append({"tone": "info", "text": f"Bazarr's live connection to Sonarr is {str(b['sonarr_signalr']).lower()}; changes reach Bazarr on its next sync."})
        if b.get("radarr_signalr") not in (None, "", "LIVE") and s.get("radarr_version"):
            notices.append({"tone": "info", "text": f"Bazarr's live connection to Radarr is {str(b['radarr_signalr']).lower()}; changes reach Bazarr on its next sync."})
        return {"sections": [
            info_section("Bazarr", [("Version", s.get("bazarr_version")), ("Started", iso_ts(s.get("start_time"))), ("Time zone", s.get("timezone")),
                                    ("Python", s.get("python_version")), ("Database", s.get("database_engine")), ("OS", s.get("operating_system"))]),
            info_section("Connected apps", [("Sonarr", s.get("sonarr_version")), ("Radarr", s.get("radarr_version")),
                                            ("Sonarr live sync", b.get("sonarr_signalr")), ("Radarr live sync", b.get("radarr_signalr"))]),
            info_section("Wanted", [("Episodes missing subtitles", b.get("episodes"), "warn" if b.get("episodes") else "ok"),
                                    ("Movies missing subtitles", b.get("movies"), "warn" if b.get("movies") else "ok"),
                                    ("Throttled providers", b.get("providers"), "warn" if b.get("providers") else "ok")]),
        ], "notices": notices, "_partial": self.partial_errors or None}

    async def providers(self) -> list[dict[str, Any]]:
        data = await self.get("/api/providers")
        return [{"name": p.get("name"), "status": p.get("status"), "retry": p.get("retry") if p.get("retry") not in ("-", "") else None,
                 "throttled": _throttled(p), "reasons": explain_all([p.get("status")], "Bazarr") if _throttled(p) else []}
                for p in (data or {}).get("data") or []]

    async def providers_reset(self) -> None:
        await self.request("POST", "/api/providers", params={"action": "reset"}, expect_json=False)

    async def profiles(self) -> list[dict[str, Any]]:
        r = await self.soft(profiles=self.get("/api/system/languages/profiles"), langs=self.get("/api/system/languages"))
        names = {x.get("code2"): x.get("name") for x in (r["langs"] or []) if isinstance(x, dict)}
        out = []
        for p in r["profiles"] or []:
            items = [{"code": i.get("language"), "name": names.get(i.get("language")) or i.get("language"),
                      "forced": str(i.get("forced")).lower() == "true", "hi": str(i.get("hi")).lower() == "true",
                      "audio_exclude": str(i.get("audio_exclude")).lower() == "true"} for i in p.get("items") or []]
            cutoff = next((i["name"] for i in p.get("items") or [] if p.get("cutoff") is not None and i.get("id") == p.get("cutoff")), None)
            out.append({"id": p.get("profileId"), "name": p.get("name"), "languages": items, "cutoff": cutoff or ("Any" if p.get("cutoff") == 65535 else None),
                        "must_contain": p.get("mustContain") or [], "must_not_contain": p.get("mustNotContain") or [], "tag": p.get("tag")})
        return out

    # ---- wanted ----------------------------------------------------------------------
    async def wanted(self, kind: str = "episodes", start: int = 0, length: int = 50) -> dict[str, Any]:
        if kind not in ("episodes", "movies"):
            raise ConnectorError("config", "kind must be episodes or movies")
        r = await self.soft(wanted=self.get(f"/api/{kind}/wanted", params={"start": start, "length": length}),
                            jobs=self.get("/api/system/jobs"))
        data = r["wanted"]
        if data is None:
            raise ConnectorError("bad_response", self.partial_errors[0] if self.partial_errors else "Bazarr didn't return wanted items")
        items = []
        for x in data.get("data") or []:
            missing = [m for m in (_lang(y) for y in x.get("missing_subtitles") or []) if m]
            if kind == "movies":
                items.append({"kind": "movie", "id": x.get("radarrId"), "title": x.get("title"), "missing": missing, "tags": x.get("tags") or [],
                              "scene": x.get("sceneName")})
            else:
                items.append({"kind": "episode", "id": x.get("sonarrEpisodeId"), "series_id": x.get("sonarrSeriesId"), "title": x.get("seriesTitle"),
                              "episode": x.get("episode_number"), "episode_title": x.get("episodeTitle"), "missing": missing,
                              "tags": x.get("tags") or [], "scene": x.get("sceneName")})
        return {"items": items, "total": data.get("total") or len(items), "start": start, "length": length, "jobs": self._jobs(r["jobs"])}

    async def missing_subtitles(self, kind: str) -> dict[int, dict[str, Any]]:
        """Sonarr/Radarr id -> how many of its episodes (or the movie) lack a subtitle, and in which languages."""
        what, key = ("movies", "radarrId") if kind == "movie" else ("episodes", "sonarrSeriesId")
        data = await self.memoized(f"missing_subtitles:{what}", 60, lambda: self.get(f"/api/{what}/wanted", params={"start": 0, "length": -1}))
        out: dict[int, dict[str, Any]] = {}
        for x in (data or {}).get("data") or []:
            names = {m["name"] for m in (_lang(y) for y in x.get("missing_subtitles") or []) if m and m["name"]}
            if x.get(key) is None or not names:
                continue
            hit = out.setdefault(x[key], {"title": x.get("seriesTitle") or x.get("title"), "count": 0, "languages": set()})
            hit["count"] += 1
            hit["languages"] |= names
        return {k: {**v, "languages": sorted(v["languages"])} for k, v in out.items()}

    @staticmethod
    def _jobs(raw: Any) -> list[dict[str, Any]] | None:
        if not isinstance(raw, dict):
            return None
        out = []
        for j in raw.get("data") or []:
            st = str(j.get("status") or "").lower()
            if st not in ("pending", "running"):
                continue
            mx = j.get("progress_max") or 0
            out.append({"id": j.get("job_id"), "name": j.get("job_name"), "status": st, "message": mask_secrets(j.get("progress_message")),
                        "progress": round(100 * (j.get("progress_value") or 0) / mx) if mx and j.get("is_progress") else None})
        return out

    async def search_subtitle(self, kind: str, item_id: int, language: str, forced: bool = False, hi: bool = False,
                              series_id: int | None = None) -> None:
        """Queue a search for one missing language (what Bazarr's Wanted page does when a language badge is clicked)."""
        if not LANG_RE.match(language or ""):
            raise ConnectorError("config", "Invalid language code")
        flags = {"language": language, "forced": _flag(forced), "hi": _flag(hi)}
        if kind == "movie":
            await self.request("PATCH", "/api/movies/subtitles", params={"radarrid": item_id, **flags}, expect_json=False)
        elif kind == "episode":
            if not series_id:
                raise ConnectorError("config", "series_id is required for episodes")
            await self.request("PATCH", "/api/episodes/subtitles", params={"seriesid": series_id, "episodeid": item_id, **flags}, expect_json=False)
        else:
            raise ConnectorError("config", "kind must be movie or episode")

    async def upload_languages(self) -> list[dict[str, Any]]:
        """Every language Bazarr knows, to read them from file names. The enabled ones are the ones to offer."""
        data = await self.get("/api/system/languages")
        return [{"code": str(x["code2"]).lower(), "code3": x.get("code3"), "name": x.get("name") or x["code2"], "enabled": bool(x.get("enabled"))}
                for x in data or [] if isinstance(x, dict) and x.get("code2")]

    async def upload_subtitle(self, kind: str, item_id: int, language: str, filename: str, content: bytes, *, forced: bool = False, hi: bool = False,
                              series_id: int | None = None, video: str | None = None, only_missing: bool = False) -> bool:
        """Give Bazarr a subtitle file for one episode or movie. False when only missing ones were asked for and it has one.
        `video` is the file the subtitle was matched to: Bazarr names the subtitle after the video it knows, so when that's
        another one, the subtitle would end up at the wrong file."""
        if not LANG_RE.match(language or ""):
            raise ConnectorError("config", "Invalid language code")
        if kind not in ("movie", "episode") or (kind == "episode" and not series_id):
            raise ConnectorError("config", "kind must be movie or episode, and an episode needs its series_id")
        if not filename.lower().endswith(SUBTITLE_FILES):
            raise ConnectorError("validation", f"Bazarr only takes {', '.join(SUBTITLE_FILES)} files")
        if not content.strip():
            raise ConnectorError("validation", "The file is empty")
        if content.startswith(NOT_TEXT):
            raise ConnectorError("validation", "This isn't a text subtitle. Archives have to be unpacked first, and picture subtitles (VobSub) can't be used")
        what = "movie" if kind == "movie" else "episode"
        rows = ((await self.get("/api/movies", params={"radarrid[]": item_id}) if kind == "movie" else
                 await self.get("/api/episodes", params={"episodeid[]": item_id})) or {}).get("data") or []
        x = next((r for r in rows if r.get("radarrId" if kind == "movie" else "sonarrEpisodeId") == item_id
                  and (kind == "movie" or r.get("sonarrSeriesId") == series_id)), None)
        if not x:
            raise ConnectorError("validation", f"Bazarr doesn't know this {what}. It learns about new files on its next sync")
        known = _file_name(x.get("path"))
        if video and known and _file_name(video).lower() != known.lower():
            raise ConnectorError("validation", f"Bazarr has another video for this {what} ({known}), so the subtitle would go to the wrong file. Try again after Bazarr's next sync")
        if only_missing and variant(language, forced, hi) in _there(x)[0]:
            return False
        path, ids = ("/api/movies/subtitles", {"radarrid": item_id}) if kind == "movie" else ("/api/episodes/subtitles", {"seriesid": series_id, "episodeid": item_id})
        try:
            await self.request("POST", path, params=ids, data={"language": language, "forced": _flag(forced), "hi": _flag(hi)},
                               files={"file": (filename, content, "application/octet-stream")}, expect_json=False, timeout=UPLOAD_TIMEOUT_S)
        except ConnectorError as e:
            if e.kind == "timeout":
                raise ConnectorError("timeout", "Bazarr took too long to answer. It may still be adding the subtitle, so check before you send it again") from e
            if e.status_code == 409 or (e.status_code == 500 and "not found" in e.message.lower()):
                raise ConnectorError("validation", "Bazarr can't get to the video's folder. Check its path mappings, and that it may write there", e.status_code) from e
            raise
        return True

    async def search_all(self, kind: str) -> None:
        if kind == "movies":
            await self.request("PATCH", "/api/movies", data={"action": "search-wanted"}, expect_json=False)
        elif kind == "episodes":
            await self.request("PATCH", "/api/series", data={"action": "search-wanted"}, expect_json=False)
        else:
            raise ConnectorError("config", "kind must be episodes or movies")

    # ---- history ---------------------------------------------------------------------
    async def subtitle_history(self, kind: str = "episodes", start: int = 0, length: int = 50) -> dict[str, Any]:
        if kind not in ("episodes", "movies"):
            raise ConnectorError("config", "kind must be episodes or movies")
        data = await self.get(f"/api/{kind}/history", params={"start": start, "length": length})
        items = []
        for h in (data or {}).get("data") or []:
            action = HISTORY_ACTIONS.get(h.get("action"), "other")
            lang = _lang(h.get("language")) if isinstance(h.get("language"), dict) else None
            items.append({"ts": h.get("parsed_timestamp") or h.get("timestamp"), "action": action, "action_label": HISTORY_LABEL.get(action, "Other"),
                          "title": h.get("title") or h.get("seriesTitle"), "episode": h.get("episode_number"), "episode_title": h.get("episodeTitle"),
                          "language": lang, "provider": h.get("provider"), "score": h.get("score"), "description": h.get("description"),
                          "upgradable": bool(h.get("upgradable")), "blacklisted": bool(h.get("blacklisted")),
                          "id": h.get("radarrId") or h.get("sonarrEpisodeId"), "series_id": h.get("sonarrSeriesId")})
        return {"items": items, "total": (data or {}).get("total") or len(items), "start": start, "length": length}

    async def history_stats(self, timeframe: str = "month") -> dict[str, Any]:
        if timeframe not in TIMEFRAMES:
            raise ConnectorError("config", "Invalid time frame")
        data = await self.get("/api/history/stats", params={"timeFrame": timeframe})
        series = {d.get("date"): d.get("count") or 0 for d in (data or {}).get("series") or []}
        movies = {d.get("date"): d.get("count") or 0 for d in (data or {}).get("movies") or []}
        days = sorted(set(series) | set(movies))
        return {"timeframe": timeframe, "days": [{"date": d, "episodes": series.get(d, 0), "movies": movies.get(d, 0)} for d in days if d],
                "total_episodes": sum(series.values()), "total_movies": sum(movies.values())}

    # ---- tasks & logs ----------------------------------------------------------------
    async def tasks(self) -> list[dict[str, Any]]:
        data = await self.get("/api/system/tasks")
        return [{"id": t.get("job_id"), "name": t.get("name"), "category": None, "description": f"Runs {t['interval']}" if t.get("interval") else None,
                 "state": "running" if t.get("job_running") else "idle", "progress": None, "last": None, "runnable": True,
                 "next_run": t.get("next_run_time"), "next_run_in": t.get("next_run_in")} for t in (data or {}).get("data") or []]

    async def task_run(self, task_id: str) -> None:
        if not TASK_RE.match(task_id or ""):
            raise ConnectorError("config", "Invalid task id")
        await self.request("POST", "/api/system/tasks", params={"taskid": task_id}, expect_json=False)

    async def logs(self, limit: int = 200) -> list[dict[str, Any]]:
        data = await self.get("/api/system/logs")
        rows = (data or {}).get("data") or []
        out = [{"time": x.get("timestamp"), "level": {"warning": "warn", "critical": "fatal"}.get(str(x.get("type") or "").lower(), str(x.get("type") or "").lower()),
                "logger": "", "message": mask_secrets(x.get("message") or ""), "exception": mask_secrets(x.get("exception") or "")[:4000]} for x in rows]
        out.reverse()  # Bazarr returns oldest first
        return out[:limit]

    # ---- cross-app (timeline / activity) ---------------------------------------------
    async def searching_for(self, kind: str, title: str) -> dict[str, Any] | None:
        """What Bazarr is doing for this title right now: a queued/running job that names it, or the
        scheduled "search wanted subtitles" task while it runs. None when Bazarr is idle for it."""
        r = await self.soft(jobs=self.get("/api/system/jobs"), tasks=self.get("/api/system/tasks"))
        t = (title or "").strip().lower()
        for j in self._jobs(r["jobs"]) or []:
            text = f"{j.get('name') or ''} {j.get('message') or ''}".lower()
            if t and t in text:
                return {"status": j["status"], "message": j.get("message") or j.get("name"), "progress": j.get("progress")}
        task_id = "wanted_search_missing_subtitles_" + ("movies" if kind == "movie" else "series")
        for x in (r["tasks"] or {}).get("data") or [] if isinstance(r["tasks"], dict) else []:
            if x.get("job_id") == task_id and x.get("job_running"):
                return {"status": "running", "message": x.get("name") or "Searching wanted subtitles", "progress": None}
        return None

    async def _paused_providers(self) -> list[dict[str, Any]]:
        """Subtitles can stay missing because Bazarr is resting the providers it searches."""
        try:
            paused = [p for p in await self.providers() if p["throttled"]]
        except ConnectorError:
            return []
        return [reason(f"Bazarr paused {p['name']}" + (f" (retry {p['retry']})" if p["retry"] else "") + "." + (f" {r['why']}" if r["why"] else ""), r["fix"], r["said"])
                for p in paused[:5] for r in p["reasons"][:1]]

    async def subtitles_for(self, kind: str, arr_id: int, title: str = "") -> dict[str, Any] | None:
        if kind == "movie":
            data = await self.get("/api/movies", params={"radarrid[]": arr_id})
            rows = (data or {}).get("data") or []
            if not rows:
                return None
            m = rows[0]
            missing = sorted({s.get("name") or s.get("code2") for s in m.get("missing_subtitles") or []})
            return {"have": sorted({s.get("name") or s.get("code2") for s in m.get("subtitles") or [] if s.get("path") or s.get("name")}),
                    "missing": missing, "episodes_missing": None,
                    "searching": await self.searching_for(kind, title) if missing else None,
                    "reasons": await self._paused_providers() if missing else []}
        data = await self.get("/api/episodes", params={"seriesid[]": arr_id})
        eps = (data or {}).get("data") or []
        if not eps:
            return None
        have = {s.get("name") or s.get("code2") for e in eps for s in e.get("subtitles") or [] if s.get("path") or s.get("name")}
        missing = {s.get("name") or s.get("code2") for e in eps for s in e.get("missing_subtitles") or []}
        missing = {x for x in missing if x}
        names = sorted(x for x in have | missing if x)
        per_lang = [{"name": n, "have": sum(1 for e in eps if any((s.get("name") or s.get("code2")) == n for s in e.get("subtitles") or [])),
                     "total": len(eps)} for n in names]
        return {"have": sorted(x for x in have if x), "missing": sorted(missing), "per_language": per_lang,
                "episodes_missing": sum(1 for e in eps if e.get("missing_subtitles")),
                "searching": await self.searching_for(kind, title) if missing else None,
                    "reasons": await self._paused_providers() if missing else []}

    async def subtitle_coverage(self, kind: str, arr_id: int) -> dict[str, dict[str, Any]]:
        """Per episode ("season:episode") or per movie ("movie"): every language Bazarr knows about and whether
        it's an external file, built into the video, or missing (with the forced/HI flags a search needs)."""
        if kind == "movie":
            rows = ((await self.get("/api/movies", params={"radarrid[]": arr_id})) or {}).get("data") or []
            items = [("movie", rows[0])] if rows else []
        else:
            eps = ((await self.get("/api/episodes", params={"seriesid[]": arr_id})) or {}).get("data") or []
            items = [(f"{e.get('season')}:{e.get('episode')}", e) for e in eps if e.get("season") is not None]
        out: dict[str, dict[str, Any]] = {}
        for key, x in items:
            langs: dict[str, dict[str, Any]] = {}
            for sub in x.get("subtitles") or []:
                code = _code(sub)
                if code and (code not in langs or langs[code]["state"] == "embedded"):
                    langs[code] = {"code": code, "name": sub.get("name") or code, "state": "have" if sub.get("path") else "embedded",
                                   "forced": bool(sub.get("forced")), "hi": bool(sub.get("hi"))}
            for sub in x.get("missing_subtitles") or []:
                code = _code(sub)
                if code and code not in langs:
                    langs[code] = {"code": code, "name": sub.get("name") or code, "state": "missing",
                                   "forced": bool(sub.get("forced")), "hi": bool(sub.get("hi"))}
            has, files = _there(x)
            out[key] = {"id": x.get("sonarrEpisodeId") if kind != "movie" else x.get("radarrId"), "subs": list(langs.values()), "has": has, "files": files}
        return out

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        r = await self.soft(movies=self.subtitle_history("movies", 0, limit), series=self.subtitle_history("episodes", 0, limit))
        out = []
        for key in ("movies", "series"):
            for h in (r[key] or {}).get("items") or []:
                if h["action"] == "deleted":
                    continue
                title = f"{h['title']} {h['episode']}" if h.get("episode") else (h.get("title") or "Unknown")
                lang = (h.get("language") or {}).get("name")
                detail = " · ".join(str(b) for b in (h["action_label"], lang, h.get("provider")) if b)[:160]
                out.append(event(h.get("ts"), "translated" if h["action"] == "translated" else "subtitle", title, detail, path="history"))
        return out
