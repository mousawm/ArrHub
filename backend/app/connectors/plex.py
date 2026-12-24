import asyncio
import re
from typing import Any

from .plex_settings import PlexSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, FieldSpec, event, info_section, ref
from .media_server import media_of, quality_label, stream_totals

WHERE = ("Sign in to Plex Web, open any media item → ⋯ → Get Info → View XML. The URL ends with "
         "'X-Plex-Token=…' – copy that value. (Or read PlexOnlineToken from Preferences.xml on the server.)")
KEY_RE = re.compile(r"^\d{1,8}$")
SESSION_RE = re.compile(r"^[A-Za-z0-9_\-]{1,128}$")
PAGE = 1000  # items asked for at once when a whole list is needed
BUTLER_RE = re.compile(r"^[A-Za-z]{2,64}$")


def _mc(data: Any) -> dict:
    return (data or {}).get("MediaContainer") or {} if isinstance(data, dict) else {}


class PlexConnector(PlexSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="plex", name="Plex", description="Plex Media Server.",
        section="requests", default_port=32400, accent="#eab308", icon="tv-2", auth_method="X-Plex-Token header",
        api_version="PMS", docs_url="https://www.plexopedia.com/plex-media-server/api/",
        fields=[FieldSpec(key="token", label="X-Plex-Token", type="password", secret=True,
                          placeholder="20-character token", where_to_find=WHERE)],
        capabilities=Capabilities(has_sessions=True, has_library=True, has_tasks=True, has_settings=True),
        feature_toggles=[FeatureToggle(key="allow_terminate_session", label="Allow terminating sessions",
                                       help="Stop a user's stream with a message. Requires Plex Pass on the server.", danger=True)],
    )
    SESSION_ACTION_TOGGLE = "allow_terminate_session"
    SESSION_ACTIONS = {"terminate"}

    def default_headers(self) -> dict[str, str]:
        return {**super().default_headers(), "X-Plex-Token": str(self.creds.get("token", "")),
                "X-Plex-Client-Identifier": "arrhub", "X-Plex-Product": "ArrHub"}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        mc = _mc(await self.get("/"))
        if not mc:
            raise ConnectorError("bad_response", "Response does not look like Plex Media Server")
        return mc.get("version"), {
            "server_name": mc.get("friendlyName"), "platform": mc.get("platform"),
            "plex_pass": mc.get("myPlexSubscription"), "transcoder_sessions": mc.get("transcoderActiveVideoSessions"),
        }

    # ---- normalizers ----------------------------------------------------------------
    @staticmethod
    def _labels(m: dict) -> tuple[str, str, str | None]:
        kind = m.get("type")
        if kind == "episode":
            return (m.get("grandparentTitle") or m.get("title"), f"S{int(m.get('parentIndex') or 0):02d}E{int(m.get('index') or 0):02d} · {m.get('title')}",
                    m.get("grandparentThumb") or m.get("thumb"))
        if kind == "track":
            return m.get("title"), f"{m.get('grandparentTitle') or ''} · {m.get('parentTitle') or ''}".strip(" ·"), m.get("parentThumb") or m.get("thumb")
        if kind == "season":
            return m.get("parentTitle") or m.get("title"), m.get("title") or "", m.get("parentThumb") or m.get("thumb")
        return m.get("title") or "Unknown", str(m.get("year") or ""), m.get("thumb")

    def _media(self, m: dict, user_id: Any, runtime_ms: int | None = None) -> dict[str, Any] | None:
        ep = m.get("type") == "episode"
        return media_of(m.get("ratingKey"), m.get("type"), m.get("title"), user_id=user_id, series=m.get("grandparentTitle") if ep else None,
                        series_id=(m.get("grandparentRatingKey") or str(m.get("grandparentKey") or "").rsplit("/", 1)[-1]) if ep else None,
                        season=m.get("parentIndex") if ep else None, episode=m.get("index") if ep else None, year=None if ep else m.get("year"),
                        runtime_s=(runtime_ms or m.get("duration") or 0) / 1000, image=self._labels(m)[2], ids=self._guids(m))

    def _stream(self, m: dict) -> dict[str, Any]:
        ts, sess, player = m.get("TranscodeSession") or {}, m.get("Session") or {}, m.get("Player") or {}
        media = (m.get("Media") or [{}])[0]
        vdec, adec = ts.get("videoDecision"), ts.get("audioDecision")
        transcoding = "transcode" in (vdec, adec)
        method = "transcode" if transcoding else ("direct_stream" if ts else "direct_play")
        title, subtitle, thumb = self._labels(m)
        reasons = []
        if vdec == "transcode":
            reasons.append(f"Video {media.get('videoCodec') or ts.get('sourceVideoCodec') or '?'} → {ts.get('videoCodec') or '?'}")
        if adec == "transcode":
            reasons.append(f"Audio {media.get('audioCodec') or ts.get('sourceAudioCodec') or '?'} → {ts.get('audioCodec') or '?'}")
        if ts.get("container") and media.get("container") and ts.get("container") != media.get("container"):
            reasons.append(f"Container {media.get('container')} → {ts.get('container')}")
        if ts.get("throttled"):
            reasons.append("Throttled (transcoder ahead of playback)")
        duration, offset = m.get("duration") or 0, m.get("viewOffset") or 0
        loc = sess.get("location")
        return {
            "id": sess.get("id"), "user": (m.get("User") or {}).get("title"), "device": player.get("title") or player.get("device"),
            "client": player.get("product"), "title": title, "subtitle": subtitle, "kind": m.get("type"), "image": thumb,
            "progress": round(100 * offset / duration, 1) if duration else None, "position_ms": offset, "duration_ms": duration or None,
            "state": player.get("state") or "playing", "paused": player.get("state") == "paused",
            "method": method, "transcode": transcoding,
            "video": {"source": media.get("videoCodec"), "target": ts.get("videoCodec") or media.get("videoCodec"), "decision": vdec or "copy"},
            "audio": {"source": media.get("audioCodec"), "target": ts.get("audioCodec") or media.get("audioCodec"), "decision": adec or "copy"},
            "reasons": reasons,
            "hw": bool(ts.get("transcodeHwRequested") or ts.get("transcodeHwEncoding") or ts.get("transcodeHwDecoding")),
            "hw_type": ts.get("transcodeHwEncoding") or ts.get("transcodeHwDecoding") or None,
            "quality": quality_label(resolution=media.get("videoResolution")),
            "bitrate_kbps": int(sess.get("bandwidth") or media.get("bitrate") or 0) or None,
            "local": loc == "lan" if loc else player.get("local"), "address": player.get("address"),
            "media": self._media(m, (m.get("User") or {}).get("id")),
        }

    def _recent(self, m: dict) -> dict[str, Any]:
        title, sub, thumb = self._labels(m)
        return {"id": m.get("ratingKey"), "title": title, "subtitle": sub, "type": m.get("type"), "added_at": m.get("addedAt"), "image": thumb}

    async def _section_counts(self) -> list[dict]:
        dirs = _mc(await self.get("/library/sections")).get("Directory") or []

        async def count(d: dict) -> dict:
            base = {"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 0}
            mc = _mc(await self.get(f"/library/sections/{d.get('key')}/all", params=base))
            out = {"key": d.get("key"), "title": d.get("title"), "type": d.get("type"), "count": mc.get("totalSize", mc.get("size")),
                   "refreshing": bool(d.get("refreshing")), "locations": [x.get("path") for x in d.get("Location") or []],
                   "updated_at": d.get("updatedAt"), "scanned_at": d.get("scannedAt")}
            if d.get("type") == "show":
                eps = _mc(await self.get(f"/library/sections/{d.get('key')}/all", params={**base, "type": 4}))
                out["episodes"] = eps.get("totalSize")
            return out
        return list(await asyncio.gather(*(count(d) for d in dirs)))

    # ---- summary ----------------------------------------------------------------------
    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(
            sessions=self.get("/status/sessions"),
            sections=self.memoized("sections", 600, self._section_counts),
            recent=self.get("/library/recentlyAdded", params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 8}),
        )
        streams = [self._stream(m) for m in _mc(r["sessions"]).get("Metadata") or []]
        return {"streams": streams, **stream_totals(streams), "sections": r["sections"],
                "latest": [self._recent(m) for m in _mc(r["recent"]).get("Metadata") or []][:6]}

    # ---- generic app API ------------------------------------------------------------------
    async def sessions(self) -> list[dict[str, Any]]:
        return [self._stream(m) for m in _mc(await self.get("/status/sessions")).get("Metadata") or []]

    async def session_action(self, session_id: str, action: str, message: str | None = None) -> None:
        if action not in self.SESSION_ACTIONS or not SESSION_RE.match(session_id or ""):
            raise ConnectorError("config", "Unsupported session action")
        reason = (message or "").strip()[:300] or "Your stream was stopped by the server administrator."
        await self.request("GET", "/status/sessions/terminate", expect_json=False, retry=False,
                           params={"sessionId": session_id, "reason": reason})

    async def libraries(self) -> list[dict[str, Any]]:
        secs = await self.memoized("sections", 600, self._section_counts)
        return [{"id": s["key"], "name": s["title"], "type": s["type"], "count": s.get("count"), "episodes": s.get("episodes"),
                 "locations": s.get("locations") or [], "refreshing": s.get("refreshing", False), "scanned_at": s.get("scanned_at")} for s in secs]

    async def library_recent(self, library_id: str) -> list[dict[str, Any]]:
        if not KEY_RE.match(library_id or ""):
            raise ConnectorError("config", "Invalid library id")
        mc = _mc(await self.get(f"/library/sections/{library_id}/recentlyAdded", params={"X-Plex-Container-Start": 0, "X-Plex-Container-Size": 18}))
        return [self._recent(m) for m in mc.get("Metadata") or []]

    async def library_scan(self, library_id: str | None = None, force: bool = False) -> None:
        if library_id is not None and not KEY_RE.match(library_id):
            raise ConnectorError("config", "Invalid library id")
        path = f"/library/sections/{library_id}/refresh" if library_id else "/library/sections/all/refresh"
        await self.request("GET", path, expect_json=False, retry=False, params={"force": 1} if force else None)
        self.memo.pop("sections", None)

    async def tasks(self) -> list[dict[str, Any]]:
        mc = _mc(await self.get("/butler"))
        items = (mc.get("ButlerTasks") or {}).get("ButlerTask") if isinstance(mc.get("ButlerTasks"), dict) else mc.get("ButlerTask")
        return [{"id": t.get("name"), "name": t.get("title") or t.get("name"), "category": "Scheduled maintenance",
                 "description": t.get("description"), "state": "idle", "progress": None, "last": None,
                 "enabled": t.get("enabled"), "interval_days": t.get("interval"), "runnable": bool(t.get("enabled", True))}
                for t in items or []]

    async def task_run(self, task_id: str) -> None:
        if not BUTLER_RE.match(task_id or ""):
            raise ConnectorError("config", "Invalid task name")
        await self.request("POST", f"/butler/{task_id}", expect_json=False)

    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(root=self.get("/"), account=self.get("/myplex/account"), updater=self.get("/updater/status"))
        root, acct, upd = _mc(r["root"]), _mc(r["account"]) or (r["account"] or {}), _mc(r["updater"])
        mapping = acct.get("mappingState")
        release = (upd.get("Release") or [{}])[0] if upd.get("Release") else {}
        notices = []
        if upd.get("canInstall") or release.get("version"):
            notices.append({"tone": "info", "text": f"Plex update available: {release.get('version') or 'new version'}."})
        if mapping and mapping != "mapped":
            notices.append({"tone": "warn", "text": f"Remote access is not available ({acct.get('mappingError') or mapping})."})
        return {"sections": [
            info_section("Server", [("Name", root.get("friendlyName")), ("Version", root.get("version")),
                                    ("Platform", f"{root.get('platform') or ''} {root.get('platformVersion') or ''}".strip()),
                                    ("Plex Pass", root.get("myPlexSubscription")), ("Signed in as", root.get("myPlexUsername"))]),
            info_section("Remote access", [("Status", "Available" if mapping == "mapped" else (mapping or "Unknown"), "ok" if mapping == "mapped" else "warn"),
                                           ("Public address", f"{acct.get('publicAddress')}:{acct.get('publicPort')}" if acct.get("publicAddress") else None),
                                           ("Private address", f"{acct.get('privateAddress')}:{acct.get('privatePort')}" if acct.get("privateAddress") else None)]),
            info_section("Transcoder", [("Active video transcodes", root.get("transcoderActiveVideoSessions")),
                                        ("Hardware transcoding", root.get("transcoderVideo") and "Supported by server")]),
        ], "notices": notices, "_partial": self.partial_errors or None}

    # ---- cross-app (timeline / search / activity) -----------------------------------------
    async def _machine(self) -> str | None:
        return await self.memoized("machine", 3600, lambda: self._root_machine())

    async def _root_machine(self) -> str | None:
        return _mc(await self.get("/")).get("machineIdentifier")

    async def _hub_items(self, term: str, limit: int = 10) -> list[dict]:
        mc = _mc(await self.get("/hubs/search", params={"query": term, "includeGuids": 1, "limit": limit}))
        return [m for h in mc.get("Hub") or [] if h.get("type") in ("movie", "show") for m in h.get("Metadata") or []]

    @staticmethod
    def _guids(m: dict) -> dict[str, str]:
        out = {}
        for g in m.get("Guid") or []:
            gid = str(g.get("id") or "")
            if "://" in gid:
                k, v = gid.split("://", 1)
                out[k] = v
        return out

    def _external(self, machine: str | None, rating_key: Any) -> str | None:
        return f"/web/index.html#!/server/{machine}/details?key=%2Flibrary%2Fmetadata%2F{rating_key}" if machine and rating_key else None

    async def find(self, r: dict) -> dict[str, Any] | None:
        if not r.get("title"):
            return None
        items = await self._hub_items(r["title"])
        want = {"tmdb": r.get("tmdb"), "tvdb": r.get("tvdb"), "imdb": r.get("imdb")}
        hit = next((m for m in items if any(v and self._guids(m).get(k) == str(v) for k, v in want.items())), None)
        if not hit:
            hit = next((m for m in items if (m.get("title") or "").lower() == r["title"].lower() and (not r.get("year") or m.get("year") in (None, r["year"]))), None)
        if not hit:
            return None
        part = (((hit.get("Media") or [{}])[0]).get("Part") or [{}])[0]
        return {"file": {"path": part.get("file"), "size": part.get("size"), "stub": False},
                "id": hit.get("ratingKey"), "title": hit.get("title"), "added": hit.get("addedAt"), "play_count": hit.get("viewCount"),
                "last_viewed": hit.get("lastViewedAt"), "external": self._external(await self._machine(), hit.get("ratingKey"))}

    # ---- watch history (Statistics) ---------------------------------------------------------
    HISTORY_KEEPS = "all"  # Plex keeps every play, with when it was finished

    async def _all(self, path: str, params: dict[str, Any]) -> list[dict]:
        out: list[dict] = []
        while True:
            mc = _mc(await self.get(path, params={**params, "X-Plex-Container-Start": len(out), "X-Plex-Container-Size": PAGE}))
            got = mc.get("Metadata") or []
            out += got
            if len(got) < PAGE or len(out) >= (mc.get("totalSize") or 0):
                return out

    async def viewers(self) -> list[dict[str, Any]]:
        accounts = _mc(await self.get("/accounts")).get("Account") or []
        return [{"id": str(a.get("id")), "name": a.get("name"), "last_seen": None} for a in accounts if a.get("name")]

    async def watch_history(self) -> list[dict[str, Any]]:
        """Every play. `at` is when it was finished."""
        names = {u["id"]: u["name"] for u in await self.viewers()}
        plays = await self._all("/status/sessions/history/all", {"sort": "viewedAt:desc"})
        # the history doesn't say how long a title is, so the titles are asked, and remembered
        _, known = self.memo.setdefault("runtimes", (0, {}))
        new = sorted({str(m["ratingKey"]) for m in plays if m.get("ratingKey") and m.get("type") in ("movie", "episode")} - set(known))
        for i in range(0, len(new), 100):
            r = await self.soft(items=self.get(f"/library/metadata/{','.join(new[i:i + 100])}"))
            if r["items"]:
                known |= dict.fromkeys(new[i:i + 100])  # one that was deleted has no length, and isn't asked for again
            known |= {str(x.get("ratingKey")): x.get("duration") for x in _mc(r["items"]).get("Metadata") or []}
        out = []
        for m in plays:
            uid = str(m.get("accountID"))
            media = self._media(m, uid, known.get(str(m.get("ratingKey"))))
            if media:
                out.append({"user": names.get(uid) or "Someone", "media": media, "at": m.get("viewedAt")})
        return out

    async def title_ids(self) -> dict[str, dict[str, Any]]:
        """Every movie and show with the ids other apps know it by."""
        out = {}
        for d in _mc(await self.get("/library/sections")).get("Directory") or []:
            if d.get("type") in ("movie", "show"):
                for m in await self._all(f"/library/sections/{d.get('key')}/all", {"includeGuids": 1}):
                    out[str(m.get("ratingKey"))] = {"kind": "series" if d["type"] == "show" else "movie", "title": m.get("title"), "year": m.get("year"), **self._guids(m)}
        return out

    async def search(self, q: str) -> list[dict[str, Any]]:
        machine = await self._machine()
        out = []
        for m in await self._hub_items(q, 8):
            g = self._guids(m)
            out.append({"title": m.get("title"), "subtitle": " · ".join(str(b) for b in (m.get("year"), "Series" if m.get("type") == "show" else "Movie") if b),
                        "image": m.get("thumb"), "external": self._external(machine, m.get("ratingKey")),
                        "timeline": ref("series" if m.get("type") == "show" else "movie", m.get("title"), g.get("tmdb"), g.get("tvdb"), g.get("imdb"), m.get("year"))})
        return out

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        r = await self.soft(hist=self.get("/status/sessions/history/all", params={"sort": "viewedAt:desc", "X-Plex-Container-Start": 0, "X-Plex-Container-Size": limit}),
                            accounts=self.memoized("accounts", 3600, lambda: self.get("/accounts")))
        names = {a.get("id"): a.get("name") for a in _mc(r["accounts"]).get("Account") or []}
        out = []
        for m in _mc(r["hist"]).get("Metadata") or []:
            title, sub, _ = self._labels(m)
            who = names.get(m.get("accountID")) or "Someone"
            out.append(event(m.get("viewedAt"), "watched", f"{title}{f' {sub.split(' · ')[0]}' if m.get('type') == 'episode' else ''}", f"by {who}", path="now-playing"))
        return out
