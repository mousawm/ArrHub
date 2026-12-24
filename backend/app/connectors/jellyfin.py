import re
from typing import Any

from ..reasons import explain_all, reason
from ..redact import mask_secrets
from .jellyfin_settings import JellyfinSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, api_key_field, event, info_section, ref, same_title
from .media_server import is_lan, media_of, quality_label, stream_totals

WHERE = "In Jellyfin: Dashboard → Advanced → API Keys → '+' to create a key named ArrHub."
ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
# asked with an API key, Jellyfin lists a collection instead of the titles in it unless it's told not to
EACH_TITLE = {"Recursive": "true", "CollapseBoxSetItems": "false"}
LOG_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,128}\.(log|txt)$")
TICKS = 10_000  # 100ns ticks -> ms
PAGE = 1000  # items asked for at once when a whole list is needed
METHODS = {"DirectPlay": "direct_play", "DirectStream": "direct_stream", "Transcode": "transcode"}
COUNT_TYPES = {"movies": "Movie", "tvshows": "Series", "music": "MusicAlbum", "books": "Book", "boxsets": "BoxSet",
               "musicvideos": "MusicVideo", "homevideos": "Video", "photos": "Photo"}


class JellyfinConnector(JellyfinSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="jellyfin", name="Jellyfin", description="Free software media server.",
        section="requests", default_port=8096, accent="#a855f7", icon="play-circle",
        auth_method="Authorization: MediaBrowser Token", api_version="10.x", docs_url="https://api.jellyfin.org/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_sessions=True, has_library=True, has_tasks=True, has_logs=True, has_settings=True),
        feature_toggles=[FeatureToggle(key="allow_stop_playback", label="Allow stopping playback / sending messages",
                                       help="Lets ArrHub stop a user's stream or show them a message.", danger=True)],
    )
    SESSION_ACTION_TOGGLE = "allow_stop_playback"
    SESSION_ACTIONS = {"stop", "message"}

    def default_headers(self) -> dict[str, str]:
        key = str(self.creds.get("api_key", ""))
        return {**super().default_headers(),
                "Authorization": f'MediaBrowser Client="ArrHub", Device="ArrHub", DeviceId="arrhub", Version="1.0", Token="{key}"'}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        info = await self.get("/System/Info")
        if not isinstance(info, dict) or "Version" not in info:
            raise ConnectorError("bad_response", "Response does not look like Jellyfin")
        return info.get("Version"), {
            "server_name": info.get("ServerName"), "os": info.get("OperatingSystem"),
            "update_available": info.get("HasUpdateAvailable"),
        }

    # ---- normalizers ----------------------------------------------------------------
    @staticmethod
    def _item_labels(item: dict) -> tuple[str, str]:
        if item.get("SeriesName"):
            return item["SeriesName"], f"S{item.get('ParentIndexNumber') or 0:02d}E{item.get('IndexNumber') or 0:02d} · {item.get('Name')}"
        return item.get("Name") or "Unknown", str(item.get("ProductionYear") or "")

    @staticmethod
    def _image(item: dict) -> str | None:
        iid = item.get("SeriesId") or item.get("Id")
        return f"/Items/{iid}/Images/Primary" if iid else None

    def _media(self, item: dict, user_id: str | None) -> dict[str, Any] | None:
        ep = item.get("Type") == "Episode"
        return media_of(item.get("Id"), item.get("Type"), item.get("Name"), user_id=user_id, series=item.get("SeriesName") if ep else None,
                        series_id=item.get("SeriesId") if ep else None, season=item.get("ParentIndexNumber") if ep else None,
                        episode=item.get("IndexNumber") if ep else None, year=None if ep else item.get("ProductionYear"),
                        runtime_s=(item.get("RunTimeTicks") or 0) / TICKS / 1000, image=self._image(item), ids=self._ids(item))

    def _stream(self, s: dict) -> dict[str, Any]:
        item, play, ti = s.get("NowPlayingItem") or {}, s.get("PlayState") or {}, s.get("TranscodingInfo") or {}
        method = METHODS.get(play.get("PlayMethod") or "DirectPlay", "direct_play")
        title, subtitle = self._item_labels(item)
        streams = item.get("MediaStreams") or []
        src_v = next((m.get("Codec") for m in streams if m.get("Type") == "Video"), None)
        src_a = next((m.get("Codec") for m in streams if m.get("Type") == "Audio"), None)
        transcoding = method == "transcode"
        v_direct, a_direct = ti.get("IsVideoDirect", not transcoding), ti.get("IsAudioDirect", not transcoding)
        hw = ti.get("HardwareAccelerationType")
        run, pos = item.get("RunTimeTicks") or 0, play.get("PositionTicks") or 0
        return {
            "id": s.get("Id"), "user": s.get("UserName"), "device": s.get("DeviceName"), "client": s.get("Client"),
            "title": title, "subtitle": subtitle, "kind": (item.get("Type") or "").lower(), "image": self._image(item),
            "progress": round(100 * pos / run, 1) if run else None, "position_ms": pos // TICKS, "duration_ms": run // TICKS if run else None,
            "state": "paused" if play.get("IsPaused") else "playing", "paused": bool(play.get("IsPaused")),
            "method": method, "transcode": transcoding,
            "video": {"source": src_v, "target": ti.get("VideoCodec") or src_v, "decision": "copy" if v_direct else "transcode"},
            "audio": {"source": src_a, "target": ti.get("AudioCodec") or src_a, "decision": "copy" if a_direct else "transcode"},
            "reasons": [re.sub(r"(?<!^)([A-Z])", r" \1", r).lower().capitalize() for r in ti.get("TranscodeReasons") or []],
            "hw": bool(hw) and str(hw).lower() != "none", "hw_type": hw if hw and str(hw).lower() != "none" else None,
            "quality": quality_label(height=ti.get("Height") or item.get("Height")),
            "bitrate_kbps": round(ti["Bitrate"] / 1000) if ti.get("Bitrate") else None,
            "local": is_lan(s.get("RemoteEndPoint")), "address": s.get("RemoteEndPoint"), "media": self._media(item, s.get("UserId")),
        }

    def _recent(self, it: dict) -> dict[str, Any]:
        title, sub = self._item_labels(it)
        return {"id": it.get("Id"), "title": title, "subtitle": sub, "type": it.get("Type"), "added_at": it.get("DateCreated"), "image": self._image(it)}

    # ---- summary ----------------------------------------------------------------------
    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            sessions=self.get("/Sessions", params={"activeWithinSeconds": 960}),
            counts=self.memoized("counts", 600, lambda: self.get("/Items/Counts")),
            latest=self.get("/Items", params={**EACH_TITLE, "SortBy": "DateCreated", "SortOrder": "Descending",
                                              "IncludeItemTypes": "Movie,Series,Episode", "Limit": 8, "Fields": "DateCreated",
                                              "ImageTypeLimit": 1, "EnableImageTypes": "Primary"}),
        )
        streams = [self._stream(s) for s in r["sessions"] or [] if s.get("NowPlayingItem")] if isinstance(r["sessions"], list) else []
        c = r["counts"] if isinstance(r["counts"], dict) else {}
        latest = [self._recent(i) for i in ((r["latest"] or {}).get("Items") or [])] if isinstance(r["latest"], dict) else []
        return {"streams": streams, **stream_totals(streams),
                "counts": {"movies": c.get("MovieCount"), "series": c.get("SeriesCount"), "episodes": c.get("EpisodeCount")} if c else None,
                "latest": latest[:6]}

    # ---- generic app API ------------------------------------------------------------------
    async def sessions(self) -> list[dict[str, Any]]:
        data = await self.get("/Sessions", params={"activeWithinSeconds": 960})
        return [self._stream(s) for s in data or [] if s.get("NowPlayingItem")]

    async def session_action(self, session_id: str, action: str, message: str | None = None) -> None:
        if action not in self.SESSION_ACTIONS or not ID_RE.match(session_id or ""):
            raise ConnectorError("config", "Unsupported session action")
        if action == "stop":
            await self.request("POST", f"/Sessions/{session_id}/Playing/Stop", expect_json=False)
        else:
            text = (message or "").strip()[:500]
            if not text:
                raise ConnectorError("config", "Message text is required")
            await self.request("POST", f"/Sessions/{session_id}/Message", expect_json=False,
                               json={"Header": "ArrHub", "Text": text, "TimeoutMs": 15000})

    async def libraries(self) -> list[dict[str, Any]]:
        folders = await self.get("/Library/VirtualFolders")

        async def counts() -> dict[str, Any]:
            out = {}
            for f in folders or []:
                kind = (f.get("CollectionType") or "").lower()
                params = {**EACH_TITLE, "ParentId": f.get("ItemId"), "Limit": 0}
                if COUNT_TYPES.get(kind):
                    params["IncludeItemTypes"] = COUNT_TYPES[kind]
                res = await self.get("/Items", params=params)
                out[f.get("ItemId")] = {"count": res.get("TotalRecordCount")}
                if kind == "tvshows":
                    eps = await self.get("/Items", params={**params, "IncludeItemTypes": "Episode"})
                    out[f.get("ItemId")]["episodes"] = eps.get("TotalRecordCount")
            return out
        try:
            c = await self.memoized("libcounts", 600, counts)
        except ConnectorError:
            c = {}
        return [{"id": f.get("ItemId"), "name": f.get("Name"), "type": (f.get("CollectionType") or "mixed").lower(),
                 "locations": f.get("Locations") or [], "refreshing": f.get("RefreshStatus") == "Active",
                 **(c.get(f.get("ItemId")) or {"count": None})} for f in folders or []]

    async def library_recent(self, library_id: str) -> list[dict[str, Any]]:
        if not ID_RE.match(library_id or ""):
            raise ConnectorError("config", "Invalid library id")
        data = await self.get("/Items", params={**EACH_TITLE, "ParentId": library_id, "SortBy": "DateCreated", "SortOrder": "Descending",
                                                "IncludeItemTypes": "Movie,Episode,MusicAlbum,Book,Video", "Limit": 18, "Fields": "DateCreated"})
        return [self._recent(i) for i in (data or {}).get("Items") or []]

    async def library_scan(self, library_id: str | None = None, force: bool = False) -> None:
        if library_id is None:
            await self.request("POST", "/Library/Refresh", expect_json=False)
            return
        if not ID_RE.match(library_id):
            raise ConnectorError("config", "Invalid library id")
        mode = "FullRefresh" if force else "Default"
        await self.request("POST", f"/Items/{library_id}/Refresh", expect_json=False,
                           params={"Recursive": "true", "MetadataRefreshMode": mode, "ImageRefreshMode": mode,
                                   "ReplaceAllMetadata": str(force).lower(), "ReplaceAllImages": "false"})
        self.memo.pop("libcounts", None)

    async def tasks(self) -> list[dict[str, Any]]:
        data = await self.get("/ScheduledTasks", params={"isHidden": "false"})
        out = []
        for t in data or []:
            last = t.get("LastExecutionResult") or {}
            out.append({"id": t.get("Id"), "name": t.get("Name"), "category": t.get("Category"), "description": t.get("Description"),
                        "state": (t.get("State") or "Idle").lower(), "progress": t.get("CurrentProgressPercentage"),
                        "last": {"status": (last.get("Status") or "").lower() or None, "started": last.get("StartTimeUtc"), "ended": last.get("EndTimeUtc"),
                                 "error": mask_secrets(last.get("ErrorMessage")),
                                 "reasons": self._task_failed(last)} if last else None,
                        "triggers": len(t.get("Triggers") or []), "runnable": True})
        return sorted(out, key=lambda x: (x["category"] or "", x["name"] or ""))

    @staticmethod
    def _task_failed(last: dict) -> list[dict]:
        if last.get("Status") not in ("Failed", "Aborted"):
            return []
        return explain_all([last.get("ErrorMessage")], "Jellyfin") or \
            [reason("It was stopped before it finished, for example by a restart.", "Run it again.") if last["Status"] == "Aborted"
             else reason("Jellyfin didn't say why it failed.", "Its log has the details (Status → Logs).")]

    async def task_run(self, task_id: str) -> None:
        if not ID_RE.match(task_id or ""):
            raise ConnectorError("config", "Invalid task id")
        await self.request("POST", f"/ScheduledTasks/Running/{task_id}", expect_json=False)

    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(info=self.get("/System/Info"), counts=self.get("/Items/Counts"))
        i, c = r["info"] or {}, r["counts"] or {}
        notices = []
        if i.get("HasUpdateAvailable"):
            notices.append({"tone": "info", "text": "A Jellyfin update is available."})
        if i.get("HasPendingRestart"):
            notices.append({"tone": "warn", "text": "Jellyfin needs a restart to finish applying changes."})
        return {"sections": [
            info_section("Server", [("Name", i.get("ServerName")), ("Version", i.get("Version")), ("OS", i.get("OperatingSystemDisplayName") or i.get("OperatingSystem")),
                                    ("Architecture", i.get("SystemArchitecture")), ("Update available", i.get("HasUpdateAvailable")),
                                    ("Pending restart", i.get("HasPendingRestart"), "warn" if i.get("HasPendingRestart") else None)]),
            info_section("Library", [("Movies", c.get("MovieCount")), ("Series", c.get("SeriesCount")), ("Episodes", c.get("EpisodeCount")),
                                     ("Albums", c.get("AlbumCount")), ("Books", c.get("BookCount"))]),
            info_section("Paths", [("Program data", i.get("ProgramDataPath")), ("Cache", i.get("CachePath")), ("Logs", i.get("LogPath")),
                                   ("Transcoding temp", i.get("TranscodingTempPath")), ("ffmpeg", i.get("EncoderLocation"))]),
        ], "notices": notices, "_partial": self.partial_errors or None}

    async def server_logs(self) -> list[dict[str, Any]]:
        data = await self.get("/System/Logs")
        return sorted(({"name": x.get("Name"), "modified": x.get("DateModified"), "size": x.get("Size")} for x in data or []),
                      key=lambda x: x["modified"] or "", reverse=True)

    async def server_log(self, name: str) -> dict[str, Any]:
        if not LOG_RE.match(name or ""):
            raise ConnectorError("config", "Invalid log file name")
        resp = await self.get("/System/Logs/Log", params={"name": name}, expect_json=False)
        lines = resp.text.splitlines()
        return {"name": name, "lines": [mask_secrets(x) for x in lines[-400:]], "truncated": len(lines) > 400, "total_lines": len(lines)}

    # ---- cross-app (timeline / search / activity) -----------------------------------------
    @staticmethod
    def _ids(it: dict) -> dict[str, str]:
        return {k.lower(): str(v) for k, v in (it.get("ProviderIds") or {}).items() if v}

    async def _search_items(self, term: str, limit: int = 10) -> list[dict]:
        data = await self.get("/Items", params={"searchTerm": term, "Recursive": "true", "IncludeItemTypes": "Movie,Series",
                                                "Limit": limit, "Fields": "ProviderIds,DateCreated,ProductionYear,Path,MediaSources"})
        return (data or {}).get("Items") or []

    async def find(self, r: dict) -> dict[str, Any] | None:
        if not r.get("title"):
            return None
        want = {"tmdb": r.get("tmdb"), "tvdb": r.get("tvdb"), "imdb": r.get("imdb")}
        items = await self._search_items(r["title"])
        hit = next((it for it in items if any(v and self._ids(it).get(k) == str(v) for k, v in want.items())), None)
        if not hit:
            hit = next((it for it in items if (it.get("Name") or "").lower() == r["title"].lower()
                        and (not r.get("year") or it.get("ProductionYear") in (None, r["year"]))), None)
        if not hit:
            return None
        ud = hit.get("UserData") or {}
        src = (hit.get("MediaSources") or [{}])[0]
        return {"file": {"path": hit.get("Path") or src.get("Path"), "size": src.get("Size"), "stub": hit.get("LocationType") == "Virtual" or bool(hit.get("IsPlaceHolder"))},
                "id": hit.get("Id"), "title": hit.get("Name"), "added": hit.get("DateCreated"), "play_count": ud.get("PlayCount"),
                "played": ud.get("Played"), "external": f"/web/#/details?id={hit.get('Id')}"}

    async def owned(self, r: dict) -> list[dict[str, Any]]:
        """Every entry of the title with exactly these ids. Looks through the whole library: its name here can be another one."""
        data = await self.get("/Items", params={**EACH_TITLE, "IncludeItemTypes": "Series" if r["type"] == "series" else "Movie", "Fields": "ProviderIds,Path"})
        hits = [it for it in (data or {}).get("Items") or [] if it.get("Id") and same_title(r, self._ids(it), r["type"])]
        if not hits:
            return []
        more = await self.get("/Items", params={"Ids": ",".join(it["Id"] for it in hits), "Fields": "Path,MediaSources"})
        size = {it.get("Id"): sum(s.get("Size") or 0 for s in it.get("MediaSources") or []) for it in (more or {}).get("Items") or []}
        return [{"id": it["Id"], "title": it.get("Name"), "path": it.get("Path"), "size": size.get(it["Id"]) or None, "stub": await self._only_stubs(it, r["type"])} for it in hits]

    async def _only_stubs(self, it: dict, kind: str) -> bool:
        """Whether an entry has nothing but placeholders: files that point somewhere, without a video in them."""
        files = [it]
        if kind == "series":
            eps = await self.get("/Items", params={**EACH_TITLE, "ParentId": it["Id"], "IncludeItemTypes": "Episode", "Fields": "Path"})
            files = [e for e in (eps or {}).get("Items") or [] if e.get("Path")]  # without one it's an episode Jellyfin only knows of
        return bool(files) and all((f.get("Path") or "").lower().endswith(".strm") or bool(f.get("IsPlaceHolder")) for f in files)

    async def remove_item(self, item_id: str) -> None:
        """Delete an entry together with its files."""
        if not ID_RE.match(item_id or ""):
            raise ConnectorError("config", "Invalid item id")
        await self.request("DELETE", f"/Items/{item_id}", expect_json=False, timeout=110)

    async def path_gone(self, path: str) -> None:
        """Have it look at one path again, instead of waiting for the next scan of everything."""
        await self.request("POST", "/Library/Media/Updated", expect_json=False, json={"Updates": [{"Path": path, "UpdateType": "Deleted"}]})

    # ---- watch history (Statistics) ---------------------------------------------------------
    HISTORY_KEEPS = "last"  # Jellyfin remembers when each person last played a title, not every time

    async def _all_items(self, params: dict[str, Any]) -> list[dict]:
        out: list[dict] = []
        while True:
            data = await self.get("/Items", params={**EACH_TITLE, **params, "StartIndex": len(out), "Limit": PAGE}) or {}
            got = data.get("Items") or []
            out += got
            if len(got) < PAGE or len(out) >= (data.get("TotalRecordCount") or 0):
                return out

    async def viewers(self) -> list[dict[str, Any]]:
        return [{"id": u.get("Id"), "name": u.get("Name"), "last_seen": u.get("LastActivityDate")} for u in await self.get("/Users") or [] if u.get("Id")]

    async def watch_history(self) -> list[dict[str, Any]]:
        """Everything each person has watched, with when they last did. `at` is when that play started; None when Jellyfin doesn't know,
        such as for what was imported from elsewhere."""
        out = []
        for u in await self.viewers():  # one after the other: these are the heaviest questions ArrHub asks
            for it in await self._all_items({"userId": u["id"], "Filters": "IsPlayed", "IncludeItemTypes": "Movie,Episode", "Fields": "ProviderIds",
                                             "EnableUserData": "true", "EnableTotalRecordCount": "true"}):
                m = self._media(it, u["id"])
                if m:
                    out.append({"user": u["name"], "media": m, "at": (it.get("UserData") or {}).get("LastPlayedDate")})
        return out

    async def still_there(self, ids: list[str]) -> set[str]:
        """Which of these items are still in the library."""
        out: set[str] = set()
        for i in range(0, len(ids), 100):
            data = await self.get("/Items", params={"Ids": ",".join(ids[i:i + 100])})
            out |= {it.get("Id") for it in (data or {}).get("Items") or []}
        return out

    async def title_ids(self) -> dict[str, dict[str, Any]]:
        """Every movie and show with the ids other apps know it by."""
        return {it["Id"]: {"kind": "series" if it.get("Type") == "Series" else "movie", "title": it.get("Name"), "year": it.get("ProductionYear"), **self._ids(it)}
                for it in await self._all_items({"IncludeItemTypes": "Movie,Series", "Fields": "ProviderIds"}) if it.get("Id")}

    async def search(self, q: str) -> list[dict[str, Any]]:
        out = []
        for it in await self._search_items(q, 8):
            ids = self._ids(it)
            out.append({"title": it.get("Name"), "subtitle": " · ".join(str(b) for b in (it.get("ProductionYear"), "Series" if it.get("Type") == "Series" else "Movie") if b),
                        "image": self._image(it), "external": f"/web/#/details?id={it.get('Id')}",
                        "timeline": ref("series" if it.get("Type") == "Series" else "movie", it.get("Name"), ids.get("tmdb"), ids.get("tvdb"), ids.get("imdb"), it.get("ProductionYear"))})
        return out

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.get("/System/ActivityLog/Entries", params={"limit": limit * 2, "startIndex": 0})
        kinds = {"VideoPlayback": "playing", "VideoPlaybackStopped": "stopped", "AudioPlayback": "playing"}
        return [event(e.get("Date"), kinds[e["Type"]], e.get("Name") or "", e.get("ShortOverview") or "", path="now-playing")
                for e in (data or {}).get("Items") or [] if e.get("Type") in kinds][:limit]
