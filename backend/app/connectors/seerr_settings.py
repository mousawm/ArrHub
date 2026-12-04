"""Seerr (Overseerr/Jellyseerr) → Settings: General, Users, Radarr and Sonarr servers, Notifications and Jobs.

Seerr's settings API takes the whole object on POST and merges it, so each save re-reads the object, changes
only the edited keys and posts it back. The API key ArrHub uses is never shown.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from .app_settings import AppSettingsMixin, F, flatten, form, lst, opts, section, unflatten_into
from .base import ConnectorError

API = "/api/v1/settings"
# Seerr permission bits (server/lib/permissions.ts). ADMIN is never offered as a default.
PERMISSIONS = opts((32, "Request"), (262144, "Request movies"), (524288, "Request series"), (8192, "Advanced requests"), (16384, "View requests"),
                   (1024, "Request 4K"), (2048, "Request 4K movies"), (4096, "Request 4K series"), (128, "Auto-approve"),
                   (256, "Auto-approve movies"), (512, "Auto-approve series"), (32768, "Auto-approve 4K"), (65536, "Auto-approve 4K movies"),
                   (131072, "Auto-approve 4K series"), (8388608, "Auto-request"), (16777216, "Auto-request movies"), (33554432, "Auto-request series"),
                   (4194304, "Report issues"), (2097152, "View issues"), (1048576, "Manage issues"), (67108864, "View recently added"),
                   (134217728, "View watchlists"), (16, "Manage requests"), (8, "Manage users"), (4, "Manage settings"))
NOTIFY_TYPES = opts((2, "Request pending approval"), (128, "Request automatically approved"), (4, "Request approved"), (64, "Request declined"),
                    (8, "Request available"), (16, "Request processing failed"), (4096, "Request automatically submitted"), (256, "Issue reported"),
                    (512, "Issue comment"), (1024, "Issue resolved"), (2048, "Issue reopened"))
AGENTS = {"email": "Email", "discord": "Discord", "slack": "Slack", "telegram": "Telegram", "pushbullet": "Pushbullet", "pushover": "Pushover",
          "gotify": "Gotify", "ntfy": "ntfy", "lunasea": "LunaSea", "webhook": "Webhook", "webpush": "Web push"}
USER_KEYS = ["localLogin", "newPlexLogin", "mediaServerLogin", "defaultPermissions", "defaultQuotas.movie.quotaLimit", "defaultQuotas.movie.quotaDays",
             "defaultQuotas.tv.quotaLimit", "defaultQuotas.tv.quotaDays"]

FORMS: dict[str, dict[str, Any]] = {
    "main": {"groups": [
        ("General", [F("applicationTitle", label="Application title"), F("applicationUrl", label="Application URL"),
                     F("cacheImages", label="Enable image caching"), F("locale", label="Display language"),
                     F("discoverRegion", label="Discover region"), F("streamingRegion", label="Streaming region"), F("region", label="Discover region"),
                     F("originalLanguage", label="Discover language"), F("youtubeUrl", label="YouTube URL")]),
        ("Requests", [F("hideAvailable", label="Hide available media"), F("hideBlacklisted", label="Hide blacklisted items"),
                      F("partialRequestsEnabled", label="Allow partial series requests"), F("enableSpecialEpisodes", label="Allow special episodes requests")]),
        ("Security", [F("csrfProtection", label="Enable CSRF protection", risky=True, restart=True),
                      F("trustProxy", label="Enable proxy support", restart=True)]),
    ], "auto": "Other", "hide": r"^(" + "|".join(re.escape(k) for k in USER_KEYS) + r")$"},
    "users": {"groups": [
        ("Sign-in", [F("localLogin", label="Enable local sign-in"), F("mediaServerLogin", label="Enable media server sign-in"),
                     F("newPlexLogin", label="Enable new Plex sign-in")]),
        ("Defaults for new users", [F("defaultQuotas.movie.quotaLimit", label="Global movie request limit", help="0 = unlimited."),
                                    F("defaultQuotas.movie.quotaDays", label="… per", unit="days"),
                                    F("defaultQuotas.tv.quotaLimit", label="Global series request limit", help="0 = unlimited."),
                                    F("defaultQuotas.tv.quotaDays", label="… per", unit="days"),
                                    F("defaultPermissions", "flags", "Default permissions", options=PERMISSIONS)]),
    ]},
    "notifications": {"groups": [], "auto": "Other", "auto_by_prefix": True, "prefix_labels": AGENTS,
                      "auto_skip": r"\.(id|options\.jsonPayload)$"},
}
SECTIONS = [
    section("main", "General", "Settings", form("main", "General", "Title, URL, regions and request behaviour. The API key ArrHub uses isn't shown here.")),
    section("users", "Users", "Settings", form("users", "Users", "How people sign in, and the quotas and permissions new users start with.")),
    section("radarr", "Radarr", "Services", lst("radarr", "Radarr servers", "Where approved movie requests go. The quality profile and root folder choices come from each server.")),
    section("sonarr", "Sonarr", "Services", lst("sonarr", "Sonarr servers", "Where approved series requests go. The quality profile and root folder choices come from each server.")),
    section("notifications", "Notifications", "Settings", form("notifications", "Notifications", "Each notification agent and which events it sends. "
                                                                                                    "Pick at least one event type for an agent to send anything.")),
    section("jobs", "Jobs", "Settings", lst("jobs", "Jobs", "Seerr's scheduled jobs and how often they run (cron format).")),
]


def _server_fields(kind: str) -> list[dict[str, Any]]:
    common = [F("name", "text", "Server name"), F("isDefault", "bool", "Default server"), F("is4k", "bool", "4K server"),
              F("hostname", "text", "Hostname or IP address"), F("port", "int", "Port", min=1, max=65535), F("useSsl", "bool", "Use SSL"),
              F("apiKey", "secret", "API key"), F("baseUrl", "text", "URL base"),
              F("activeProfileId", "int", "Quality profile", help="Defaults to the server's first profile when added."),
              F("activeDirectory", "text", "Root folder", help="Defaults to the server's first root folder when added.")]
    if kind == "radarr":
        common.append(F("minimumAvailability", "select", "Minimum availability", options=opts(("announced", "Announced"), ("inCinemas", "In cinemas"), ("released", "Released"))))
    else:
        common += [F("activeAnimeProfileId", "int", "Anime quality profile"), F("activeAnimeDirectory", "text", "Anime root folder"),
                   F("seriesType", "select", "Series type", options=opts(("standard", "Standard"), ("daily", "Daily"), ("anime", "Anime"))),
                   F("animeSeriesType", "select", "Anime series type", options=opts(("standard", "Standard"), ("daily", "Daily"), ("anime", "Anime"))),
                   F("enableSeasonFolders", "bool", "Season folders")]
    return common + [F("externalUrl", "text", "External URL"), F("syncEnabled", "bool", "Enable scan"),
                     F("preventSearch", "bool", "Don't search automatically", help="On means Seerr adds titles without starting a search for them."),
                     F("tagRequests", "bool", "Tag requests")]


def _server(kind: str) -> dict[str, Any]:
    defaults = {"name": "", "hostname": "", "port": 7878 if kind == "radarr" else 8989, "useSsl": False, "apiKey": "", "baseUrl": "",
                "isDefault": True, "is4k": False, "syncEnabled": False, "preventSearch": False, "tagRequests": False, "externalUrl": ""}
    if kind == "radarr":
        defaults["minimumAvailability"] = "released"
    else:
        defaults.update(seriesType="standard", animeSeriesType="anime", enableSeasonFolders=True)
    return {"one": f"{'Radarr' if kind == 'radarr' else 'Sonarr'} server", "fields": _server_fields(kind), "defaults": defaults,
            "required": ["name", "hostname", "apiKey"], "title": lambda r: r.get("name") or r.get("hostname"),
            "subtitle": lambda r: " · ".join(x for x in [f"{r.get('hostname')}:{r.get('port')}", r.get("activeProfileName") or "",
                                                         r.get("activeDirectory") or "", "4K" if r.get("is4k") else "", "default" if r.get("isDefault") else ""] if x)}


LISTS = {
    "radarr": _server("radarr"), "sonarr": _server("sonarr"),
    "jobs": {"one": "job", "fields": [F("cronSchedule", "text", "Schedule (cron)", help="Seconds minutes hours day month weekday, e.g. 0 */5 * * * * runs every 5 minutes.")],
             "can_create": False, "can_delete": False, "title": lambda r: r.get("name") or r["id"],
             "subtitle": lambda r: f"{r.get('interval') or ''} · next run {str(r.get('nextExecutionTime') or '?')[:16].replace('T', ' ')}".strip(" ·")},
}


class SeerrSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS
    SETTINGS_LISTS = LISTS
    HIDDEN_KEYS = re.compile(r"^(apiKey|id|mediaServerType|initialized|clientId|vapidPublic|vapidPrivate|.*\.vapid\w*|.*\.types|.*\.agent)$")
    SECRET_KEYS = re.compile(r"(password|apiKey|accessToken|botAPI|authToken|token|webhookUrl|authHeader|userToken|pgpPrivateKey|pgpPassword|smtpPass)$", re.I)

    async def _form_load(self, area: str) -> dict[str, Any]:
        self._docs: dict[str, Any] = {}
        if area in ("main", "users"):
            doc = await self.get(f"{API}/main")  # type: ignore[attr-defined]
            if not isinstance(doc, dict):
                raise ConnectorError("bad_response", "Seerr didn't return its settings")
            self._docs[""] = doc
            return flatten(doc, "", 3)
        r = await self.soft(**{a: self.get(f"{API}/notifications/{a}") for a in AGENTS})  # type: ignore[attr-defined]
        out: dict[str, Any] = {}
        for a, doc in r.items():
            if not isinstance(doc, dict):
                continue
            self._docs[a] = doc
            out.update(flatten(doc, f"{a}.", 3))
            if "types" in doc:
                out[f"{a}.notifyTypes"] = doc.get("types") or 0
        if not out:
            raise ConnectorError("bad_response", "Seerr didn't return any notification settings")
        return out

    def _build(self, spec: dict[str, Any], key: str, value: Any, group: str | None, dyn: dict[str, list[dict]]) -> dict[str, Any] | None:
        if key.endswith(".notifyTypes"):
            spec = {**spec, "type": "flags", "label": "Notification types", "options": NOTIFY_TYPES}
        elif key.endswith(".enabled"):
            spec = {**spec, "label": "Enable agent"}
        return super()._build(spec, key, value, group, dyn)

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        if area in ("main", "users"):
            doc = copy.deepcopy(self._docs[""])
            for k, v in changes.items():
                unflatten_into(doc, k, v)
            doc.pop("apiKey", None)
            await self.request("POST", f"{API}/main", json=doc)  # type: ignore[attr-defined]
            return
        by_agent: dict[str, dict[str, Any]] = {}
        for k, v in changes.items():
            a, rest = k.split(".", 1)
            by_agent.setdefault(a, {})["types" if rest == "notifyTypes" else rest] = v
        for a, ch in by_agent.items():
            doc = copy.deepcopy(self._docs[a])
            for k, v in ch.items():
                unflatten_into(doc, k, v)
            await self.request("POST", f"{API}/notifications/{a}", json=doc)  # type: ignore[attr-defined]

    # ---- Radarr/Sonarr servers and jobs -----------------------------------------------------------------
    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        data = await self.get(f"{API}/{res}")  # type: ignore[attr-defined]
        if res == "jobs":
            return [{"id": str(j.get("id")), **j} for j in data or [] if isinstance(j, dict)]
        rows = []
        for s in data or []:
            if isinstance(s, dict):
                row = {**s, "id": str(s.get("id"))}
                rows.append(row)
        self._servers = {r["id"]: r for r in rows}
        return rows

    async def _test(self, res: str, server: dict[str, Any]) -> dict[str, Any]:
        body = {k: server.get(k) for k in ("hostname", "port", "apiKey", "useSsl", "baseUrl")}
        return await self.request("POST", f"{API}/{res}/test", json=body) or {}  # type: ignore[attr-defined]

    async def _list_options(self, res: str, rows: list[dict[str, Any]]) -> tuple[dict[str, list[dict]], dict[str, dict[str, list[dict]]]]:
        if res == "jobs" or not rows:
            return {}, {}
        tests = await self.soft(**{f"s{r['id']}": self.memoized(f"seerr-test:{res}:{r['id']}", 60, lambda r=r: self._test(res, r)) for r in rows})  # type: ignore[attr-defined]
        per: dict[str, dict[str, list[dict]]] = {}
        for r in rows:
            t = tests.get(f"s{r['id']}") or {}
            profiles = [{"value": p.get("id"), "label": p.get("name")} for p in t.get("profiles") or [] if isinstance(p, dict)]
            roots = [{"value": f.get("path"), "label": f.get("path")} for f in t.get("rootFolders") or [] if isinstance(f, dict)]
            o: dict[str, list[dict]] = {}
            if profiles:
                o["activeProfileId"] = profiles
                if res == "sonarr":
                    o["activeAnimeProfileId"] = profiles
            if roots:
                o["activeDirectory"] = roots
                if res == "sonarr":
                    o["activeAnimeDirectory"] = roots
            if o:
                per[r["id"]] = o
        return {}, per

    async def _fill_profile(self, res: str, server: dict[str, Any]) -> None:
        """Seerr stores the profile name next to its id; take both (and sensible defaults) from the server itself."""
        try:
            t = await self._test(res, server)
        except ConnectorError as e:
            raise ConnectorError("config", f"Seerr couldn't reach that server: {e.message}") from e
        profiles = {p.get("id"): p.get("name") for p in t.get("profiles") or [] if isinstance(p, dict)}
        roots = [f.get("path") for f in t.get("rootFolders") or [] if isinstance(f, dict)]
        if not server.get("activeProfileId") and profiles:
            server["activeProfileId"] = next(iter(profiles))
        if server.get("activeProfileId") not in profiles:
            raise ConnectorError("config", "Pick one of the server's quality profiles: " + ", ".join(f"{k} = {v}" for k, v in profiles.items()))
        server["activeProfileName"] = profiles[server["activeProfileId"]]
        if not server.get("activeDirectory") and roots:
            server["activeDirectory"] = roots[0]
        if res == "sonarr":
            if not server.get("activeAnimeProfileId"):
                server["activeAnimeProfileId"] = server["activeProfileId"]
            server["activeAnimeProfileName"] = profiles.get(server["activeAnimeProfileId"])
            if not server.get("activeAnimeDirectory"):
                server["activeAnimeDirectory"] = server.get("activeDirectory")

    async def _list_create(self, res: str, values: dict[str, Any]) -> Any:
        server = {k: v for k, v in values.items()}
        await self._fill_profile(res, server)
        server.setdefault("tags", [])
        r = await self.request("POST", f"{API}/{res}", json=server)  # type: ignore[attr-defined]
        return str((r or {}).get("id")) if isinstance(r, dict) else None

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        if res == "jobs":
            cron = str(changes.get("cronSchedule") or "").strip()
            if not re.fullmatch(r"[\d*/,\-?LW#A-Za-z ]{9,120}", cron) or len(cron.split()) not in (5, 6):
                raise ConnectorError("config", "That isn't a valid cron schedule")
            await self.request("POST", f"{API}/jobs/{rid}/schedule", json={"schedule": cron})  # type: ignore[attr-defined]
            return
        server = {k: v for k, v in row.items() if k != "id"}
        server.update(changes)
        if {"activeProfileId", "activeAnimeProfileId", "hostname", "port", "apiKey", "baseUrl", "useSsl"} & set(changes):
            await self._fill_profile(res, server)
        await self.request("PUT", f"{API}/{res}/{int(rid)}", json=server)  # type: ignore[attr-defined]
        memo = getattr(self, "memo", None)
        if isinstance(memo, dict):
            memo.pop(f"seerr-test:{res}:{rid}", None)

    async def _list_delete(self, res: str, rid: str, row: dict[str, Any]) -> None:
        await self.request("DELETE", f"{API}/{res}/{int(rid)}", expect_json=False)  # type: ignore[attr-defined]
