"""Bazarr → Settings: General, Languages, Providers, Subtitles, Sonarr, Radarr, Notifications and Scheduler.

Bazarr reads its settings from GET /api/system/settings and saves form fields named settings-<section>-<key>
(POST /api/system/settings), the same way its own web UI does. Lists go as repeated form values.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .app_settings import AppSettingsMixin, F, form, lst, opts, section
from .base import ConnectorError

NONE = ""  # Bazarr stores "no value" as null; the UI shows it as an empty choice and sends "None" back
SYNC = opts((15, "Every 15 minutes"), (60, "Every hour"), (180, "Every 3 hours"), (360, "Every 6 hours"), (720, "Every 12 hours"), (1440, "Every 24 hours"))
HOURS = opts((1, "Every hour"), (3, "Every 3 hours"), (6, "Every 6 hours"), (12, "Every 12 hours"), (24, "Every 24 hours"), (168, "Weekly"))
UPDATE = opts(("Daily", "Daily"), ("Weekly", "Weekly"), ("Manually", "Manually"))
DAYS = opts((0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"), (4, "Friday"), (5, "Saturday"), (6, "Sunday"))
RESTART = dict(risky=True, restart=True)


def _arr(sec: str, other: str) -> list[tuple[str, list]]:
    return [
        ("Connection", [F(f"general.use_{sec}", label=f"Use {other}"), F(f"{sec}.ip", label="Address"), F(f"{sec}.port", label="Port", min=1, max=65535),
                        F(f"{sec}.base_url", label="URL base"), F(f"{sec}.ssl", label="SSL"), F(f"{sec}.apikey", label="API key", secret=True),
                        F(f"{sec}.http_timeout", label="HTTP timeout", unit="seconds")]),
        ("Options", [F(f"{sec}.only_monitored", label="Download only monitored"), F(f"{sec}.excluded_tags", "list", "Excluded tags"),
                     F(f"{sec}.excluded_series_types", "list", "Excluded series types"), F(f"{sec}.exclude_season_zero", label="Exclude season zero (extras)"),
                     F(f"{sec}.use_ffprobe_cache", label="Use cached embedded subtitles parser results"),
                     F(f"{sec}.defer_search_signalr", label="Defer searching until the scheduled task"),
                     F(f"{sec}.sync_only_monitored_series", label="Sync only monitored series"), F(f"{sec}.sync_only_monitored_episodes", label="Sync only monitored episodes"),
                     F(f"{sec}.sync_only_monitored_movies", label="Sync only monitored movies")]),
        ("Path mappings", [F("general.path_mappings" if sec == "sonarr" else "general.path_mappings_movie", "list", "Path mappings",
                             help=f"One per line: the path as {other} sees it, a comma, then the path as Bazarr sees it.")]),
    ]


FORMS: dict[str, dict[str, Any]] = {
    "general": {"groups": [
        ("Host", [F("general.ip", label="Address", **RESTART), F("general.port", label="Port", min=1, max=65535, **RESTART),
                  F("general.base_url", label="URL base", **RESTART), F("general.instance_name", label="Instance name")]),
        ("Security", [F("auth.type", label="Authentication", risky=True, options=opts((NONE, "None"), ("basic", "Basic"), ("form", "Form"))),
                      F("auth.username", label="Username"), F("auth.password", label="Password", secret=True), F("cors.enabled", label="Allow cross-origin requests (CORS)")]),
        ("Proxy", [F("proxy.type", label="Type", options=opts((NONE, "None"), ("http", "HTTP(S)"), ("socks4", "SOCKS4"), ("socks5", "SOCKS5"))),
                   F("proxy.url", label="Hostname"), F("proxy.port", label="Port"), F("proxy.username", label="Username"),
                   F("proxy.password", label="Password", secret=True), F("proxy.exclude", "list", "Ignored addresses")]),
        ("Updates", [F("general.branch", label="Branch", options=opts(("master", "master"), ("development", "development"))),
                     F("general.auto_update", label="Automatic updates")]),
        ("Logging", [F("general.debug", label="Debug logging"), F("log.include_filter", label="Include filter"), F("log.exclude_filter", label="Exclude filter"),
                     F("log.ignore_case", label="Ignore case in filters"), F("log.use_regex", label="Use regular expressions in filters")]),
        ("Backups", [F("backup.folder", "path", "Folder"), F("backup.retention", label="Retention", unit="days"),
                     F("backup.frequency", label="Frequency", options=opts(("Daily", "Daily"), ("Weekly", "Weekly"), ("Manually", "Manually"))),
                     F("backup.day", label="Day of the week", options=DAYS), F("backup.hour", label="Time of the day (hour)", min=0, max=23)]),
        ("Analytics", [F("analytics.enabled", label="Send anonymous usage information")]),
        ("Interface", [F("general.page_size", label="Page size"), F("general.theme", label="Theme", options=opts(("auto", "Auto"), ("light", "Light"), ("dark", "Dark")))]),
    ]},
    "languages": {"groups": [
        ("Languages filter", [F("languages.enabled", "multi", "Enabled languages", help="The languages you can pick in language profiles.")]),
        ("Options", [F("general.single_language", label="Single language", help="Download one subtitle file without the language code in its name."),
                     F("general.embedded_subs_show_desired", label="Show only desired embedded subtitles"),
                     F("general.default_und_audio_lang", label="Treat unknown-language audio as"),
                     F("general.default_und_embedded_subs_lang", label="Treat unknown-language embedded subtitles as")]),
        ("Default language profiles for newly added shows and movies", [
            F("general.serie_default_enabled", label="Series"), F("general.serie_default_profile", label="Series profile"),
            F("general.movie_default_enabled", label="Movies"), F("general.movie_default_profile", label="Movies profile")]),
    ]},
    "providers": {"groups": [("Enabled providers", [F("general.enabled_providers", "multi", "Providers")]),
                             ("Anti-captcha", [F("general.anti_captcha_provider", label="Anti-captcha provider",
                                                 options=opts((NONE, "None"), ("anti-captcha", "Anti-Captcha"), ("death-by-captcha", "Death by Captcha"))),
                                               F("anticaptcha.anti_captcha_key", label="Anti-Captcha key", secret=True),
                                               F("deathbycaptcha.username", label="Death by Captcha username"),
                                               F("deathbycaptcha.password", label="Death by Captcha password", secret=True)])],
                  "auto": "Provider", "auto_by_prefix": True},  # credentials of the enabled providers (filtered in _form_load)
    "subtitles": {"groups": [
        ("Subtitle file options", [F("general.subfolder", label="Subtitle folder", options=opts(("current", "Alongside media file"), ("relative", "Relative path to media file"), ("absolute", "Absolute path"))),
                                   F("general.subfolder_custom", "path", "Custom subtitle folder"),
                                   F("general.hi_extension", label="Hearing-impaired subtitle extension", options=opts(("hi", ".hi"), ("cc", ".cc"), ("sdh", ".sdh"))),
                                   F("general.utf8_encode", label="Encode subtitles to UTF-8"),
                                   F("general.chmod_enabled", label="Change permissions of subtitle files"), F("general.chmod", label="Permissions")]),
        ("Embedded subtitles", [F("general.use_embedded_subs", label="Use embedded subtitles"),
                                F("general.embedded_subtitles_parser", label="Embedded subtitles parser", options=opts(("ffprobe", "ffprobe"), ("mediainfo", "mediainfo"))),
                                F("general.ignore_pgs_subs", label="Ignore embedded PGS subtitles"), F("general.ignore_vobsub_subs", label="Ignore embedded VobSub subtitles"),
                                F("general.ignore_ass_subs", label="Ignore embedded ASS subtitles")]),
        ("Upgrading subtitles", [F("general.upgrade_subs", label="Upgrade previously downloaded subtitles"),
                                 F("general.days_to_upgrade_subs", label="Upgrade subtitles downloaded in the last", unit="days"),
                                 F("general.upgrade_manual", label="Upgrade manually downloaded or translated subtitles")]),
        ("Performance and searching", [F("general.adaptive_searching", label="Adaptive searching"),
                                       F("general.adaptive_searching_delay", label="Search delay before adaptive searching starts"),
                                       F("general.adaptive_searching_delta", label="Delay between searches once adaptive searching starts"),
                                       F("general.multithreading", label="Search providers simultaneously"), F("general.skip_hashing", label="Skip file hashing"),
                                       F("general.use_scenename", label="Use scene name when available"),
                                       F("general.minimum_score", label="Minimum score for episodes", unit="%"),
                                       F("general.minimum_score_movie", label="Minimum score for movies", unit="%")]),
        ("Post-processing", [F("general.subzero_mods", "list", "Subtitle modifications", help="Sub-Zero mods applied to every download, e.g. remove_HI, OCR_fixes, common, remove_tags."),
                             F("general.use_postprocessing", label="Run a command after each download"),
                             F("general.use_postprocessing_threshold", label="Only for series subtitles below the score threshold"),
                             F("general.postprocessing_threshold", label="Series score threshold", unit="%"),
                             F("general.use_postprocessing_threshold_movie", label="Only for movie subtitles below the score threshold"),
                             F("general.postprocessing_threshold_movie", label="Movie score threshold", unit="%"),
                             F("general.postprocessing_cmd", "format", "Command")]),
        ("Audio synchronisation", [F("subsync.use_subsync", label="Synchronise subtitles to the audio"), F("subsync.use_subsync_threshold", label="Only for series subtitles below the threshold"),
                                   F("subsync.subsync_threshold", label="Series threshold", unit="%"), F("subsync.use_subsync_movie_threshold", label="Only for movie subtitles below the threshold"),
                                   F("subsync.subsync_movie_threshold", label="Movie threshold", unit="%"), F("subsync.debug", label="Debug synchronisation"),
                                   F("subsync.force_audio", label="Always use the audio track as reference"), F("subsync.max_offset_seconds", label="Maximum offset", unit="seconds"),
                                   F("subsync.no_fix_framerate", label="Don't try to fix the framerate"), F("subsync.gss", label="Use golden-section search")]),
    ]},
    "sonarr": {"groups": _arr("sonarr", "Sonarr")},
    "radarr": {"groups": _arr("radarr", "Radarr")},
    "scheduler": {"groups": [
        ("Sonarr/Radarr sync", [F("sonarr.series_sync", label="Sync with Sonarr", options=SYNC, unit="minutes"),
                                F("radarr.movies_sync", label="Sync with Radarr", options=SYNC, unit="minutes")]),
        ("Disk indexing", [F("sonarr.full_update", label="Index all episode subtitles from disk", options=UPDATE), F("sonarr.full_update_day", label="Day", options=DAYS),
                           F("sonarr.full_update_hour", label="Time (hour)", min=0, max=23),
                           F("radarr.full_update", label="Index all movie subtitles from disk", options=UPDATE), F("radarr.full_update_day", label="Day", options=DAYS),
                           F("radarr.full_update_hour", label="Time (hour)", min=0, max=23)]),
        ("Search and upgrade", [F("general.wanted_search_frequency", label="Search for missing series subtitles", options=HOURS, unit="hours"),
                                F("general.wanted_search_frequency_movie", label="Search for missing movie subtitles", options=HOURS, unit="hours"),
                                F("general.upgrade_frequency", label="Upgrade previously downloaded subtitles", options=HOURS, unit="hours")]),
    ]},
}
SECTIONS = [
    section("general", "General", "Settings", form("general", "General", "Host, security, proxy, updates, logging and backups. The API key ArrHub uses isn't shown here.", restart=True)),
    section("languages", "Languages", "Settings", form("languages", "Languages", "Which languages Bazarr works with and the profile new titles get."),
            lst("languageprofiles", "Language profiles", "Profiles are edited in Bazarr itself (Settings → Languages); they're listed here for reference.")),
    section("providers", "Providers", "Settings", form("providers", "Providers", "Where Bazarr searches for subtitles. Credentials appear for providers that are enabled; save after enabling one to see its options.")),
    section("subtitles", "Subtitles", "Settings", form("subtitles", "Subtitles", "File naming, embedded subtitles, upgrades, scoring and post-processing.")),
    section("sonarr", "Sonarr", "Settings", form("sonarr", "Sonarr", "How Bazarr connects to Sonarr, which series it handles, and path mappings.")),
    section("radarr", "Radarr", "Settings", form("radarr", "Radarr", "How Bazarr connects to Radarr, which movies it handles, and path mappings.")),
    section("notifications", "Notifications", "Settings", lst("notifications", "Notifications", "Apprise notification services. Turn one on and give it its Apprise URL.")),
    section("scheduler", "Scheduler", "Settings", form("scheduler", "Scheduler", "How often Bazarr syncs, indexes disks and searches.")),
]
LISTS: dict[str, dict[str, Any]] = {
    "notifications": {"one": "notification service", "fields": [F("enabled", "bool", "Enabled"), F("url", "secret", "Apprise URL")],
                      "can_create": False, "can_delete": False, "title": lambda r: r["name"],
                      "subtitle": lambda r: "On" if r.get("enabled") else "Off"},
    "languageprofiles": {"one": "language profile", "fields": [], "can_create": False, "can_edit": False, "can_delete": False,
                         "title": lambda r: r["name"], "subtitle": lambda r: r.get("summary", "")},
}
# sections in the settings document that aren't subtitle providers
NOT_PROVIDERS = {"general", "auth", "cors", "backup", "sonarr", "radarr", "proxy", "analytics", "subsync", "series_scores", "movie_scores",
                 "postgresql", "log", "plex", "anticaptcha", "deathbycaptcha", "translator", "jellyfin", "languages", "notifications"}
# settings Bazarr stores as null when unset (the UI sends "None" for them)
NULLABLE = {"auth.type", "proxy.type", "general.anti_captcha_provider", "general.serie_default_profile", "general.movie_default_profile"}


class BazarrSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS
    SETTINGS_LISTS = LISTS
    RESTARTABLE = True
    HIDDEN_KEYS = re.compile(r"^(auth\.apikey|general\.flask_secret_key|postgresql\..*)$")
    SECRET_KEYS = re.compile(r"(password|passwd|api_?key|apikey|token|secret|_key|cookies)$", re.I)

    async def _settings(self) -> dict[str, Any]:
        data = await self.get("/api/system/settings")  # type: ignore[attr-defined]
        if not isinstance(data, dict) or "general" not in data:
            raise ConnectorError("bad_response", "Bazarr didn't return its settings")
        return data

    async def _form_load(self, area: str) -> dict[str, Any]:
        data = await self._settings()
        self._raw = data
        out: dict[str, Any] = {}
        self._nulls = {f"{sec}.{k}" for sec, vals in data.items() if isinstance(vals, dict) for k, v in vals.items() if v is None}
        enabled = set((data.get("general") or {}).get("enabled_providers") or [])
        for sec, vals in data.items():
            if not isinstance(vals, dict):
                continue
            if area == "providers" and sec not in NOT_PROVIDERS and sec not in enabled:
                continue  # only credentials of enabled providers
            for k, v in vals.items():
                if isinstance(v, list) and v and all(isinstance(x, list) for x in v):  # path mappings: [[from, to], …]
                    v = [",".join(str(y) for y in x) for x in v]
                out[f"{sec}.{k}"] = "" if v is None else v
        if area == "providers":  # provider credentials only; other sections belong to other pages
            out = {k: v for k, v in out.items() if k.split(".", 1)[0] not in NOT_PROVIDERS or k in self._explicit(area)}
        if area == "languages":
            langs = await self.get("/api/system/languages")  # type: ignore[attr-defined]
            out["languages.enabled"] = [x.get("code2") for x in langs or [] if isinstance(x, dict) and x.get("enabled")]
            self._langs = langs
        return out

    def _explicit(self, area: str) -> set[str]:
        return {(e if isinstance(e, str) else e["key"]) for _, es in self.SETTINGS_FORMS[area]["groups"] for e in es}

    async def _form_options(self, area: str, data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        if area == "languages":
            r = await self.soft(profiles=self.get("/api/system/languages/profiles"))  # type: ignore[attr-defined]
            langs = getattr(self, "_langs", None) or []
            lang_opts = [{"value": x.get("code2"), "label": x.get("name") or x.get("code2")} for x in langs if isinstance(x, dict) and x.get("code2")]
            profiles = [{"value": p.get("profileId"), "label": p.get("name")} for p in r["profiles"] or [] if isinstance(p, dict)]
            prof = [{"value": "", "label": "None"}, *profiles]
            und = [{"value": "", "label": "Leave unknown"}, *[{"value": o["value"], "label": o["label"]} for o in lang_opts]]
            return {"languages.enabled": lang_opts, "general.serie_default_profile": prof, "general.movie_default_profile": prof,
                    "general.default_und_audio_lang": und, "general.default_und_embedded_subs_lang": und}
        if area == "providers":
            raw = getattr(self, "_raw", None) or {}
            known = sorted({*(k for k, v in raw.items() if isinstance(v, dict) and k not in NOT_PROVIDERS),
                            *(data.get("general.enabled_providers") or [])})
            return {"general.enabled_providers": [{"value": p, "label": p} for p in known]}
        return {}

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        form: dict[str, Any] = {}
        for k, v in changes.items():
            if k == "languages.enabled":
                if not v:
                    raise ConnectorError("config", "Keep at least one language enabled")
                form["languages-enabled"] = [str(x) for x in v]
                continue
            sec, key = k.split(".", 1)
            name = f"settings-{sec}-{key}"
            if isinstance(v, bool):
                form[name] = "true" if v else "false"
            elif isinstance(v, list):
                form[name] = [str(x) for x in v] or [""]
            elif v == "" and (k in NULLABLE or k in getattr(self, "_nulls", set())):
                form[name] = "None"
            else:
                form[name] = "" if v is None else str(v)
        await self.request("POST", "/api/system/settings", data=form, expect_json=False)  # type: ignore[attr-defined]

    async def _restart(self) -> None:
        await self.request("POST", "/api/system", params={"action": "restart"}, expect_json=False)  # type: ignore[attr-defined]

    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        if res == "notifications":
            data = await self.get("/api/system/notifications")  # type: ignore[attr-defined]
            return [{"id": n["name"], "name": n["name"], "enabled": bool(n.get("enabled")), "url": n.get("url") or ""}
                    for n in data or [] if isinstance(n, dict) and n.get("name")]
        r = await self.soft(profiles=self.get("/api/system/languages/profiles"), langs=self.get("/api/system/languages"))  # type: ignore[attr-defined]
        names = {x.get("code2"): x.get("name") for x in r["langs"] or [] if isinstance(x, dict)}
        rows = []
        for p in r["profiles"] or []:
            items = [names.get(i.get("language"), i.get("language")) + (" (forced)" if i.get("forced") == "True" else " (HI)" if i.get("hi") == "True" else "")
                     for i in p.get("items") or [] if isinstance(i, dict)]
            rows.append({"id": p.get("profileId"), "name": p.get("name"), "summary": ", ".join(items) or "(no languages)"})
        return rows

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        item = {"name": rid, "enabled": changes.get("enabled", row.get("enabled")), "url": changes.get("url", row.get("url"))}
        await self.request("POST", "/api/system/settings", data={"notifications-providers": [json.dumps(item)]}, expect_json=False)  # type: ignore[attr-defined]
