import asyncio
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from ..reasons import Reason, explain, reason
from .qbittorrent_settings import QBittorrentSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec, event, how_far, how_far_text

HASH_RE = re.compile(r"^[0-9a-fA-F]{40}([0-9a-fA-F]{24})?$")

# qBittorrent state -> (group, label). Groups drive the UI filters.
STATES: dict[str, tuple[str, str]] = {
    "downloading": ("downloading", "Downloading"), "forcedDL": ("downloading", "Downloading (forced)"),
    "metaDL": ("downloading", "Fetching metadata"), "forcedMetaDL": ("downloading", "Fetching metadata"),
    "stalledDL": ("stalled", "Stalled"), "queuedDL": ("queued", "Queued"), "queuedUP": ("queued", "Queued (seed)"),
    "pausedDL": ("paused", "Paused"), "stoppedDL": ("paused", "Stopped"),
    "pausedUP": ("completed", "Completed"), "stoppedUP": ("completed", "Completed"),
    "uploading": ("seeding", "Seeding"), "forcedUP": ("seeding", "Seeding (forced)"), "stalledUP": ("seeding", "Seeding (idle)"),
    "checkingDL": ("checking", "Checking"), "checkingUP": ("checking", "Checking"), "checkingResumeData": ("checking", "Checking"),
    "moving": ("checking", "Moving"), "error": ("error", "Error"), "missingFiles": ("error", "Missing files"),
}


def _iso(epoch: int | None) -> str | None:
    if not epoch or epoch < 0:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def _gb(n: float) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB"


class QBittorrentConnector(QBittorrentSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="qbittorrent", name="qBittorrent", description="BitTorrent download client (Web API v2).",
        section="indexers", default_port=8080, accent="#3b82f6", icon="magnet", auth_method="Username / password (cookie)",
        api_version="v2", docs_url="https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-(qBittorrent-4.1)",
        fields=[
            FieldSpec(key="username", label="Username", required=False, placeholder="admin",
                      where_to_find="qBittorrent → Tools → Options → Web UI → Authentication. Leave empty if 'Bypass authentication for clients in whitelisted IP subnets' covers ArrHub."),
            FieldSpec(key="password", label="Password", type="password", secret=True, required=False),
        ],
        capabilities=Capabilities(has_downloads=True, has_queue=True, has_settings=True),
    )
    _logged_in = False

    async def _login(self) -> None:
        if not self.creds.get("username"):
            return
        try:
            resp = await self.request("POST", "/api/v2/auth/login", expect_json=False,
                                      data={"username": self.creds.get("username", ""), "password": self.creds.get("password", "")},
                                      headers={"Referer": self.cfg.base_url, "Origin": self.cfg.base_url})
        except ConnectorError as e:
            if e.status_code == 403:
                raise ConnectorError("auth", "qBittorrent has temporarily banned ArrHub's IP after too many failed logins. "
                                     "Wait for the ban to expire (Options → Web UI → ban duration) or restart qBittorrent, "
                                     "then test again with the right password", 403) from e
            if e.status_code == 401:
                raise ConnectorError("auth", "qBittorrent refused the login request itself (HTTP 401). If it sits behind a reverse proxy "
                                     "or uses Host header validation, add ArrHub's address under Options → Web UI → Security", 401) from e
            raise
        body = resp.text.strip()
        # "Ok." on success. Some builds answer 204/empty and just set the session cookie.
        if body == "Ok." or (not body and any("SID" in c.upper() for c in resp.cookies.keys())):
            return
        if body == "Fails.":
            raise ConnectorError("auth", "qBittorrent says the username or password is wrong. Retype the password here: "
                                 "a password manager may have filled in a different one, and recent qBittorrent "
                                 "versions use a random temporary password (shown in its log) until you set your own")
        raise ConnectorError("auth", f"qBittorrent didn't accept the login (HTTP {resp.status_code}: {body[:120] or 'empty reply'})")

    async def _session(self) -> None:
        if not self._logged_in:
            await self._login()
            self._logged_in = True

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        await self._session()
        ver = (await self.get("/api/v2/app/version", expect_json=False)).text.strip()
        api = (await self.get("/api/v2/app/webapiVersion", expect_json=False)).text.strip()
        if not ver.startswith("v") and not ver[:1].isdigit():
            raise ConnectorError("bad_response", "Response does not look like qBittorrent")
        return ver.lstrip("v"), {"webapi_version": api}

    async def _webapi(self) -> tuple[int, ...]:
        async def fetch() -> str:
            return (await self.get("/api/v2/app/webapiVersion", expect_json=False)).text.strip()
        raw = await self.memoized("webapi", 3600, fetch)
        try:
            return tuple(int(x) for x in raw.split("."))
        except ValueError:
            return (2, 0)

    async def _verbs(self) -> tuple[str, str]:
        """qBittorrent 5 (Web API 2.11+) renamed pause/resume to stop/start."""
        return ("stop", "start") if await self._webapi() >= (2, 11) else ("pause", "resume")

    async def fetch_summary(self) -> dict[str, Any]:
        await self._session()
        r = await self.soft(transfer=self.get("/api/v2/transfer/info"),
                            torrents=self.get("/api/v2/torrents/info", params={"filter": "all"}),
                            alt=self.get("/api/v2/transfer/speedLimitsMode", expect_json=False))
        t = r["transfer"] if isinstance(r["transfer"], dict) else {}
        torrents = r["torrents"] if isinstance(r["torrents"], list) else []
        groups = [STATES.get(x.get("state", ""), ("other", ""))[0] for x in torrents]
        incomplete = [x for x in torrents if (x.get("progress") or 0) < 1]
        failed = [x for x in torrents if STATES.get(x.get("state", ""), ("", ""))[0] == "error"][:3]
        why = await self._reasons(failed)
        top = sorted(incomplete, key=lambda x: (x.get("dlspeed") or 0, x.get("progress") or 0), reverse=True)[:3]
        return {
            "dl_speed": t.get("dl_info_speed"), "ul_speed": t.get("up_info_speed"),
            "downloading": groups.count("downloading"), "stalled": groups.count("stalled"),
            # not finished, and it goes on by itself: in line for a slot, or nobody to download from right now
            "waiting": groups.count("stalled") + sum(x.get("state") == "queuedDL" for x in torrents),
            "paused": groups.count("paused") + groups.count("completed"), "seeding": groups.count("seeding"),
            "errored": groups.count("error"), "total": len(torrents) if r["torrents"] is not None else None,
            "problems": [{"name": x.get("name"), "reasons": why.get((x.get("hash") or "").lower(), [])} for x in failed],
            "alt_speed": (r["alt"].text.strip() == "1") if r["alt"] is not None else None,
            "top": [{"name": x.get("name"), "progress": how_far(100 * (x.get("progress") or 0), x.get("amount_left")), "speed": x.get("dlspeed"),
                     "eta": x.get("eta"), "state": x.get("state"), "category": x.get("category")} for x in top],
        }

    # ---- why a torrent isn't moving ---------------------------------------------------
    TRACKER_CHECKS = 15  # torrents whose tracker is asked about per listing; the others are explained by their numbers

    STUCK_AFTER_S = 3600

    def _stuck(self, x: dict) -> bool:
        """It got part of the file, nobody has the rest, and nothing has come in for a while: waiting for its turn won't help it."""
        nobody = x.get("num_complete") == 0 and not x.get("num_seeds") and (x.get("availability") or 0) < 1
        return (x.get("state") in ("queuedDL", "stalledDL") and nobody and 0 < (x.get("progress") or 0) < 1
                and 0 < (x.get("last_activity") or 0) < datetime.now(timezone.utc).timestamp() - self.STUCK_AFTER_S)

    @staticmethod
    def _nobody_has_it(x: dict) -> Reason:
        others = x.get("num_incomplete") or 0
        return reason("Nobody online has the full file, so the rest can't be downloaded." + (f" {others} {'other is' if others == 1 else 'others are'} waiting for it too." if others > 0 else ""),
                      "Block this release and search for another. It only goes on if someone with the full file comes back.")

    async def _tracker_says(self, torrent_hash: str) -> str | None:
        """The tracker's own complaint ("unregistered torrent", "timed out"), when it isn't working."""
        async def load() -> str | None:
            rows = await self.get("/api/v2/torrents/trackers", params={"hash": torrent_hash}, retry=False)
            rows = [r for r in rows or [] if not str(r.get("url")).startswith("** [")]  # DHT, PeX and LSD are not trackers
            if any(r.get("status") == 2 for r in rows):  # one working tracker is enough
                return None
            return next((str(r["msg"]).strip() for r in rows if r.get("status") == 4 and str(r.get("msg") or "").strip()), None)
        try:
            return await self.memoized(f"tracker:{torrent_hash}", 300, load)
        except ConnectorError:
            return None

    async def _reasons(self, torrents: list[dict]) -> dict[str, list[Reason]]:
        """Why each stuck or failed torrent isn't moving, by hash. qBittorrent only gives a state: the rest is worked out."""
        name = self.meta.name
        failed = [x for x in torrents if x.get("state") == "error"]
        waiting = [x for x in torrents if x.get("state") in ("stalledDL", "metaDL", "forcedMetaDL") and x.get("hash")]
        free = None
        if failed:
            try:
                free = await self.free_space()
            except ConnectorError:
                pass
        said = dict(zip((x["hash"] for x in waiting), await asyncio.gather(*(self._tracker_says(x["hash"].lower()) for x in waiting[:self.TRACKER_CHECKS]))))
        out: dict[str, list[Reason]] = {}
        for x in torrents:
            state, key = x.get("state"), (x.get("hash") or "").lower()
            if state == "missingFiles":
                out[key] = [explain("missing files", name) | {"said": None}]
            elif state == "error":
                left = x.get("amount_left") or 0
                if free is not None and left and free < left:
                    out[key] = [reason(f"The download disk is full: {_gb(free)} free and {_gb(left)} still to download.", "Free up some space, then resume it.")]
                else:
                    out[key] = [reason(f"{name} stopped it with an error. Usually the disk is full or not mounted, or {name} can't write to the save folder.",
                                       f"Check the free space and the save folder, then resume it. {name}'s own log has the exact error.")]
            elif state in ("stalledDL", "metaDL", "forcedMetaDL"):
                seeds = x.get("num_complete") or 0
                if self._stuck(x):
                    base = self._nobody_has_it(x)
                elif state != "stalledDL":
                    base = explain("downloading metadata", name)
                elif seeds > 0:
                    base = reason(f"{seeds} {'person has' if seeds == 1 else 'people have'} the full file, but nobody is sending it right now.",
                                  "Give it some time. If it stays like this, check that the port is open, or search for another release.")
                else:
                    base = reason("Nobody who has the full file is online (0 seeders).", "Give it some time, or block this release and search for one with more seeders.")
                out[key] = [reason(base["why"], base["fix"])]
                msg = said.get(x.get("hash"))
                if msg:
                    out[key].insert(0, reason(explain(msg)["why"], explain(msg)["fix"], f"Tracker: {msg}"))
        return out

    async def _in_line(self, torrents: list[dict]) -> dict[str, list[Reason]]:
        """What each queued torrent is waiting for, by hash: its place in line, and whether anyone has the full file."""
        queued = [x for x in torrents if x.get("state") == "queuedDL"]
        if not queued:
            return {}
        try:
            prefs = await self.memoized("preferences", 300, lambda: self.get("/api/v2/app/preferences")) or {}
        except ConnectorError:
            prefs = {}
        limits = [n for n in (prefs.get("max_active_downloads"), prefs.get("max_active_torrents")) if isinstance(n, int) and n > 0]
        name, out = self.meta.name, {}
        busy = f"{name} only downloads {min(limits)} at a time" if limits else f"{name} only downloads a few at a time"
        line = sorted((x for x in queued if (x.get("priority") or 0) > 0), key=lambda x: x["priority"])
        places = {id(x): n for n, x in enumerate(line, 1)}
        for x in queued:
            if self._stuck(x):  # its place in line isn't what holds it up
                out[(x.get("hash") or "").lower()] = [self._nobody_has_it(x)]
                continue
            place = places.get(id(x))
            why = f"{busy}. " + (f"This one is number {place} of {len(line)} waiting." if place else "This one is waiting its turn.")
            out[(x.get("hash") or "").lower()] = whys = [
                reason(why, f"It starts by itself when another one finishes. To get it sooner, move it to the top in {name}, pause others, or raise the limit ({name} → Options → BitTorrent → Torrent Queueing).")]
            others = x.get("num_incomplete") or 0
            if x.get("num_complete") == 0 and others > 0:  # with no numbers at all the tracker just hasn't been asked yet
                whys.append(reason(f"At the last check nobody had the full file: 0 seeders, {others} still downloading it. It may not finish even when its turn comes.",
                                   "Block this release and search for one with seeders."))
        return out

    # ---- generic app API -------------------------------------------------------
    async def downloads(self) -> dict[str, Any]:
        await self._session()
        r = await self.soft(transfer=self.get("/api/v2/transfer/info"),
                            torrents=self.get("/api/v2/torrents/info", params={"filter": "all"}),
                            alt=self.get("/api/v2/transfer/speedLimitsMode", expect_json=False),
                            categories=self.get("/api/v2/torrents/categories"))
        if r["torrents"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't list torrents")
        t = r["transfer"] or {}
        reasons, in_line = await self._reasons(r["torrents"]), await self._in_line(r["torrents"])
        items = []
        for x in r["torrents"]:
            group, label = STATES.get(x.get("state", ""), ("other", x.get("state") or "Unknown"))
            size, stuck = x.get("size") or x.get("total_size"), self._stuck(x)
            items.append({
                "id": (x.get("hash") or "").lower(), "name": x.get("name"), "state": x.get("state"), "group": group, "label": "Stuck" if stuck else label, "stuck": stuck,
                "progress": how_far(100 * (x.get("progress") or 0), x.get("amount_left")), "size": size, "size_left": x.get("amount_left"),
                "dl_speed": x.get("dlspeed"), "ul_speed": x.get("upspeed"), "eta": x.get("eta"),
                "ratio": round(x.get("ratio") or 0, 2), "seeds": x.get("num_seeds"), "seeds_total": x.get("num_complete"),
                "peers": x.get("num_leechs"), "peers_total": x.get("num_incomplete"), "category": x.get("category") or "",
                "tags": [t_.strip() for t_ in (x.get("tags") or "").split(",") if t_.strip()],
                "added": _iso(x.get("added_on")), "completed": _iso(x.get("completion_on")), "save_path": x.get("save_path"),
                "tracker": urlparse(x.get("tracker") or "").hostname, "uploaded": x.get("uploaded"), "downloaded": x.get("downloaded"),
                "reasons": reasons.get((x.get("hash") or "").lower(), []), "in_line": in_line.get((x.get("hash") or "").lower(), []),
                "content_path": x.get("content_path"), "seeding_time": x.get("seeding_time"), "last_activity": _iso(x.get("last_activity")),
                # only reported by qBittorrent 5+; see is_private() for older versions
                "private": x.get("private") if isinstance(x.get("private"), bool) else None,
            })
        return {
            "client": "qbittorrent",
            "speed": {"dl": t.get("dl_info_speed"), "ul": t.get("up_info_speed"), "dl_limit": t.get("dl_rate_limit") or 0,
                      "ul_limit": t.get("up_rate_limit") or 0},
            "alt_speed": (r["alt"].text.strip() == "1") if r["alt"] is not None else None,
            "paused": None, "speed_limit_pct": None, "connection": t.get("connection_status"),
            "categories": sorted((r["categories"] or {}).keys()) if isinstance(r["categories"], dict) else [],
            "items": items, "_partial": self.partial_errors or None,
        }

    ACTIONS = {"pause", "resume", "recheck", "reannounce", "delete"}

    async def download_action(self, action: str, ids: list[str], delete_files: bool = False) -> None:
        if action not in self.ACTIONS:
            raise ConnectorError("config", f"Unsupported action '{action}'")
        if ids != ["all"] and not all(HASH_RE.match(i or "") for i in ids):
            raise ConnectorError("config", "Invalid torrent hash")
        if ids == ["all"] and action not in ("pause", "resume"):
            raise ConnectorError("config", f"'{action}' needs explicit torrents")
        await self._session()
        stop, start = await self._verbs()
        endpoint = {"pause": stop, "resume": start, "recheck": "recheck", "reannounce": "reannounce", "delete": "delete"}[action]
        data = {"hashes": "|".join(i.lower() for i in ids) if ids != ["all"] else "all"}
        if action == "delete":
            data["deleteFiles"] = "true" if delete_files else "false"
        await self.request("POST", f"/api/v2/torrents/{endpoint}", expect_json=False, data=data)

    async def is_private(self, torrent_hash: str) -> bool | None:
        """Whether a torrent comes from a private tracker, for versions that don't say so in the torrent list:
        qBittorrent disables DHT for private torrents and says why. None when that can't be told."""
        if not HASH_RE.match(torrent_hash or ""):
            return None

        async def load() -> bool | None:
            await self._session()
            rows = await self.get("/api/v2/torrents/trackers", params={"hash": torrent_hash.lower()})
            dht = next((r for r in rows or [] if "[DHT]" in str(r.get("url"))), None)
            # the message is translated, so any message counts: DHT has none for public torrents
            return None if dht is None else bool(str(dht.get("msg") or "").strip())
        try:
            return await self.memoized(f"private:{torrent_hash.lower()}", 86400, load)
        except ConnectorError:
            return None

    async def free_space(self) -> int | None:
        """Free bytes on the disk qBittorrent downloads to."""
        async def load() -> int | None:
            await self._session()
            data = await self.get("/api/v2/sync/maindata", params={"rid": 0})
            return ((data or {}).get("server_state") or {}).get("free_space_on_disk")
        return await self.memoized("free_space", 60, load)

    async def client_action(self, action: str, value: Any = None) -> dict[str, Any]:
        await self._session()
        if action == "toggle_alt_speed":
            await self.request("POST", "/api/v2/transfer/toggleSpeedLimitsMode", expect_json=False)
            mode = (await self.get("/api/v2/transfer/speedLimitsMode", expect_json=False, retry=False)).text.strip()
            return {"alt_speed": mode == "1"}
        if action in ("pause_all", "resume_all"):
            await self.download_action(action.split("_")[0], ["all"])
            return {"ok": True}
        raise ConnectorError("config", f"Unsupported client action '{action}'")

    # ---- cross-app (timeline / search / activity) -----------------------------------------
    async def everything(self) -> list[dict[str, Any]]:
        """Every torrent, with where its files are."""
        return [{"id": i["id"], "name": i["name"], "label": i["label"], "progress": i["progress"], "size": i["size"], "history": False,
                 "path": i["content_path"] if i["content_path"] and i["content_path"].rstrip("/") != (i["save_path"] or "").rstrip("/") else None}
                for i in (await self.downloads())["items"]]

    async def find_download(self, download_id: str) -> dict[str, Any] | None:
        d = await self.downloads()
        return next((i for i in d["items"] if i["id"] == (download_id or "").lower()), None)

    async def search(self, q: str) -> list[dict[str, Any]]:
        needle = q.strip().lower()
        d = await self.downloads()
        return [{"title": i["name"], "subtitle": f"{i['label']} · {how_far_text(i['progress'])}{' · ' + i['category'] if i['category'] else ''}",
                 "path": f"queue?id={i['id']}"} for i in d["items"] if needle in (i["name"] or "").lower()][:8]

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        d = await self.downloads()
        done = sorted((i for i in d["items"] if i.get("completed")), key=lambda i: i["completed"], reverse=True)[:limit]
        return [event(i["completed"], "finished", i["name"], i.get("category") or "", path=f"queue?id={i['id']}") for i in done]
