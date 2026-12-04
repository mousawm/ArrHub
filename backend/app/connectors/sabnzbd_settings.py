"""SABnzbd → Config: every page of SABnzbd's own Config menu, through mode=get_config / set_config / del_config."""
from __future__ import annotations

import re
from typing import Any

from .app_settings import AppSettingsMixin, F, form, lst, opts, section
from .base import ConnectorError

MASK = re.compile(r"^\*{5,}$")
# misc options SABnzbd stores as 0/1 booleans
BOOLS = {
    "enable_https", "enable_https_verification", "auto_browser", "fulldisk_autoresume", "pre_check", "top_only", "sfv_check", "script_can_fail",
    "enable_recursive", "flat_unpack", "overwrite_files", "ignore_samples", "auto_sort", "direct_unpack", "folder_rename", "replace_spaces",
    "replace_underscores", "replace_dots", "safe_postproc", "pause_on_post_processing", "enable_all_par", "sanitize_safe", "new_nzb_on_failure",
    "fail_hopeless_jobs", "fast_fail", "auto_disconnect", "series_propercheck", "deobfuscate_final_filenames", "quota_resume", "html_login",
    "ignore_unrar_dates", "enable_par_cleanup", "allow_incomplete_nzb", "enable_broadcast", "ampm", "api_logging", "ipv6_hosting",
    "email_full", "email_rss", "process_unpacked_par2", "enable_multipar", "enable_unrar", "enable_7zip", "enable_filejoin", "enable_tsjoin",
    "warn_dupl_jobs", "keep_awake", "tray_icon", "enable_season_sorting", "verify_xff_header", "unwanted_extensions_mode",
}
SERVER_BOOLS = {"enable", "optional", "ssl", "required", "send_group"}
NOTIFIERS = ("ncenter", "acenter", "ntfosd", "prowl", "pushover", "pushbullet", "apprise", "nscript")
BOOL_PRIO = {"ncenter", "acenter", "ntfosd", "nscript"}
RESTART = dict(risky=True, restart=True)

FORMS: dict[str, dict[str, Any]] = {
    "general": {"groups": [
        ("Web server", [F("host", label="SABnzbd host", **RESTART), F("port", label="SABnzbd port", min=1, max=65535, **RESTART),
                        F("enable_https", label="Enable HTTPS", **RESTART), F("https_port", label="HTTPS port", **RESTART),
                        F("https_cert", "path", "HTTPS certificate", restart=True), F("https_key", "path", "HTTPS key", restart=True),
                        F("https_chain", "path", "HTTPS chain certificates", restart=True), F("url_base", label="URL base", **RESTART)]),
        ("Security", [F("username", label="SABnzbd username"), F("password", label="SABnzbd password", secret=True),
                      F("inet_exposure", label="External internet access", risky=True,
                        options=opts((0, "No access"), (1, "Add NZB files"), (2, "API (no Config)"), (3, "Full API"), (4, "Full web interface"))),
                      F("enable_https_verification", label="HTTPS certificate verification"), F("socks5_proxy_url", label="SOCKS5 proxy")]),
        ("Tuning", [F("bandwidth_max", label="Maximum line speed", help="For example 10M (10 MB/s). Leave empty for no limit."),
                    F("bandwidth_perc", label="Percentage of line speed", unit="%"), F("cache_limit", label="Article cache limit", help="For example 1G.")]),
        ("Web interface", [F("web_dir", label="Web interface skin", restart=True), F("web_color", label="Colour scheme"), F("language", label="Language"),
                           F("auto_browser", label="Launch browser on startup"), F("check_new_rel", label="Check for new release",
                                                                                   options=opts((0, "Off"), (1, "Stable releases"), (2, "Stable and pre-releases")))]),
    ]},
    "folders": {"groups": [
        ("User folders", [F("download_dir", "path", "Temporary download folder"), F("download_free", label="Minimum free space for temporary folder"),
                          F("complete_dir", "path", "Completed download folder"), F("complete_free", label="Minimum free space for completed folder"),
                          F("fulldisk_autoresume", label="Auto resume when the disk has space again"), F("permissions", label="Permissions for completed downloads"),
                          F("dirscan_dir", "path", "Watched folder"), F("dirscan_speed", label="Watched folder scan speed", unit="seconds"),
                          F("script_dir", "path", "Scripts folder"), F("email_dir", "path", "Email templates folder"),
                          F("password_file", "path", "Password file")]),
        ("System folders", [F("admin_dir", "path", "Administrative folder", restart=True), F("backup_dir", "path", "Backup folder"),
                            F("log_dir", "path", "Log folder", restart=True)]),
    ]},
    "switches": {"groups": [
        ("Queue", [F("pre_check", label="Check before download"), F("max_art_tries", label="Maximum retries"), F("fail_hopeless_jobs", label="Abort jobs that cannot be completed"),
                   F("fast_fail", label="Detect duplicate downloads quickly"), F("auto_disconnect", label="Disconnect on empty queue"),
                   F("top_only", label="Only get articles for top of queue"), F("auto_sort", label="Sort the queue automatically"),
                   F("propagation_delay", label="Propagation delay", unit="minutes"),
                   F("no_dupes", label="Detect duplicate downloads", options=opts((0, "Off"), (1, "Discard"), (2, "Pause"), (3, "Fail job (move to history)"), (4, "Tag job"))),
                   F("no_series_dupes", label="Detect duplicate episodes in series", options=opts((0, "Off"), (1, "Discard"), (2, "Pause"), (3, "Fail job (move to history)"), (4, "Tag job"))),
                   F("series_propercheck", label="Allow proper releases"),
                   F("pause_on_pwrar", label="Action when encrypted RAR is downloaded", options=opts((0, "Off"), (1, "Pause"), (2, "Abort"))),
                   F("unwanted_extensions", label="Unwanted extensions"), F("unwanted_extensions_mode", label="Unwanted extensions: treat the list as a whitelist"),
                   F("action_on_unwanted_extensions", label="Action when unwanted extension detected", options=opts((0, "Off"), (1, "Pause"), (2, "Abort"))),
                   F("quota_size", label="Download quota", help="For example 100G. Empty means no quota."),
                   F("quota_period", label="Quota period", options=opts(("d", "Day"), ("w", "Week"), ("m", "Month"), ("x", "Custom (days)"))),
                   F("quota_day", label="Quota reset day"), F("quota_resume", label="Auto resume when the quota resets")]),
        ("Post processing", [F("pause_on_post_processing", label="Pause downloading during post processing"), F("pre_script", label="Pre-queue user script"),
                             F("sfv_check", label="Enable SFV-based checks"), F("enable_all_par", label="Download all par2 files"),
                             F("direct_unpack", label="Direct unpack"), F("enable_recursive", label="Enable recursive unpacking"),
                             F("flat_unpack", label="Ignore any folders inside archives"), F("script_can_fail", label="User script can flag job as failed"),
                             F("safe_postproc", label="Post-process only verified jobs"), F("ignore_unrar_dates", label="Ignore dates from archives"),
                             F("overwrite_files", label="Overwrite existing files"), F("deobfuscate_final_filenames", label="Deobfuscate final filenames"),
                             F("cleanup_list", label="Cleanup list", help="Extensions to remove after a job finishes, for example nfo, sfv."),
                             F("new_nzb_on_failure", label="On failure, try alternative NZB"),
                             F("history_retention", label="History retention", help="0 keeps everything; a number keeps that many jobs; for example 30d keeps 30 days.")]),
        ("Naming", [F("folder_rename", label="Enable folder rename"), F("replace_spaces", label="Replace spaces in folder name"),
                    F("replace_underscores", label="Replace underscores in folder name"), F("replace_dots", label="Replace dots in folder name"),
                    F("sanitize_safe", label="Make Windows compatible")]),
        ("System", [F("nice", label="Nice parameters"), F("ionice", label="IONice parameters")]),
    ]},
    "scheduling": {"groups": [("", [F("schedlines", "list", "Schedules", help="One per line, as SABnzbd stores them: enabled minute hour days action [argument], "
                                                                     "for example \"1 30 1 1234567 pause\" pauses every day at 01:30 (days: 1 = Monday … 7 = Sunday).")])]},
    "notifications": {"groups": [
        ("Email", [F("email_endjob", label="Email when a job finishes", options=opts((0, "Never"), (1, "Always"), (2, "On error only"))),
                   F("email_full", label="Email when the disk is full"), F("email_rss", label="Email when RSS downloads a job"),
                   F("email_server", label="SMTP server"), F("email_to", label="Email recipient", help="Comma-separated."),
                   F("email_from", label="Email sender"), F("email_account", label="Account name"), F("email_pwd", label="Password", secret=True),
                   F("email_cats", label="Categories")]),
    ], "auto": "Other", "auto_by_prefix": True, "auto_match": r"^(" + "|".join(NOTIFIERS) + r")\.",
        "prefix_labels": {"ncenter": "Notification Center (macOS)", "acenter": "Action Center (Windows)", "ntfosd": "NotifyOSD (Linux)",
                          "prowl": "Prowl", "pushover": "Pushover", "pushbullet": "Pushbullet", "apprise": "Apprise", "nscript": "Notification script"}},
    # everything else in misc ("Specials") and logging
    "special": {"groups": [], "auto": "Specials", "auto_match": r"^(?!(" + "|".join(NOTIFIERS) + r")\.)"},
}
_PLACED = {(e if isinstance(e, str) else e["key"]) for a, fm in FORMS.items() if a != "special" for _, es in fm["groups"] for e in es}
FORMS["special"]["hide"] = r"^(" + "|".join(sorted(_PLACED)) + r")$"

SECTIONS = [
    section("general", "General", "Config", form("general", "General", "Web server, security and tuning. The API key ArrHub uses isn't shown here.", restart=True)),
    section("folders", "Folders", "Config", form("folders", "Folders", "Where SABnzbd downloads, unpacks and keeps its own files.")),
    section("servers", "Servers", "Config", lst("servers", "Servers", "Your Usenet providers. Lower priority numbers are tried first; backup servers use a higher number.")),
    section("categories", "Categories", "Config", lst("categories", "Categories", "Per-category folders, post-processing and priority. Sonarr and Radarr usually use one each (tv and movies). "
                                                                                 "The Default category (*) applies to jobs without one.")),
    section("switches", "Switches", "Config", form("switches", "Switches", "Queue, post-processing and naming behaviour.")),
    section("scheduling", "Scheduling", "Config", form("scheduling", "Scheduling", "Pause, resume and speed-limit SABnzbd on a schedule.")),
    section("rss", "RSS", "Config", lst("rss", "RSS feeds", "Feeds SABnzbd reads itself. Filters are kept as they are; edit them in SABnzbd.")),
    section("notifications", "Notifications", "Config", form("notifications", "Notifications", "Email, desktop and push notifications.")),
    section("special", "Specials", "Config", form("special", "Specials", "SABnzbd's rarely-used settings. Change these only if you know you need to.", restart=True)),
]

PP = opts(("", "Default"), ("0", "Download"), ("1", "+Repair"), ("2", "+Unpack"), ("3", "+Delete"))
PRIORITY = opts((-100, "Default"), (-2, "Paused"), (-1, "Low"), (0, "Normal"), (1, "High"), (2, "Force"))
LISTS: dict[str, dict[str, Any]] = {
    "servers": {
        "one": "server",
        "fields": [F("name", "text", "Server ID", fixed=True, help="Usually the host name. It can't be changed later."), F("displayname", "text", "Server description"),
                   F("host", "text", "Host"), F("port", "int", "Port", min=1, max=65535), F("ssl", "bool", "SSL"),
                   F("ssl_verify", "select", "Certificate verification", options=opts((0, "Disabled"), (1, "Minimal"), (2, "Medium"), (3, "Strict"))),
                   F("username", "text", "Username"), F("password", "secret", "Password"), F("connections", "int", "Connections", min=1, max=1000),
                   F("priority", "int", "Priority", min=0, max=99, help="0 is the highest priority."), F("retention", "int", "Retention time", unit="days"),
                   F("timeout", "int", "Timeout", unit="seconds"), F("enable", "bool", "Enable"), F("optional", "bool", "Optional"),
                   F("required", "bool", "Required"), F("expire_date", "text", "Account expiration date"), F("quota", "text", "Account quota"),
                   F("notes", "text", "Notes")],
        "defaults": {"name": "", "displayname": "", "host": "", "port": 563, "ssl": True, "ssl_verify": 2, "username": "", "password": "",
                     "connections": 8, "priority": 0, "retention": 0, "timeout": 60, "enable": True, "optional": False, "required": False},
        "required": ["host"],
        "title": lambda r: r.get("displayname") or r.get("name"),
        "subtitle": lambda r: f"{r.get('host')}:{r.get('port')} · {r.get('connections')} connections · priority {r.get('priority')}"
                              f"{' · SSL' if r.get('ssl') else ''}{'' if r.get('enable', True) else ' · disabled'}",
    },
    "categories": {
        "one": "category",
        "fields": [F("name", "text", "Name", fixed=True), F("order", "int", "Order"), F("pp", "select", "Processing", options=PP),
                   F("script", "text", "Script", help="Default, None, or a script in the scripts folder."),
                   F("priority", "select", "Priority", options=PRIORITY), F("dir", "path", "Folder/path", help="Relative to the completed download folder, or absolute."),
                   F("newzbin", "text", "Indexer categories/groups", help="Comma-separated.")],
        "defaults": {"name": "", "order": 0, "pp": "", "script": "Default", "priority": -100, "dir": "", "newzbin": ""},
        "required": ["name"],
        "title": lambda r: "Default (*)" if r.get("name") == "*" else r.get("name"), "protected": lambda r: r.get("name") == "*",
        "subtitle": lambda r: " · ".join(x for x in [r.get("dir") or "completed folder", next((o["label"] for o in PRIORITY if o["value"] == r.get("priority")), "")] if x),
    },
    "rss": {
        "one": "feed",
        "fields": [F("name", "text", "Name", fixed=True), F("uri", "list", "Feed URLs"), F("cat", "text", "Category"), F("pp", "select", "Processing", options=PP),
                   F("script", "text", "Script"), F("priority", "select", "Priority", options=PRIORITY), F("enable", "bool", "Enable")],
        "defaults": {"name": "", "uri": [], "cat": "", "pp": "", "script": "Default", "priority": -100, "enable": True},
        "required": ["name", "uri"],
        "title": lambda r: r.get("name"), "subtitle": lambda r: f"{len(r.get('uri') or [])} URL(s){'' if r.get('enable', True) else ' · disabled'}",
    },
}


def _enc(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, list):
        return ",".join(str(x) for x in v)
    return "" if v is None else str(v)


def _bool01(v: Any) -> Any:
    return bool(v) if isinstance(v, int) and not isinstance(v, bool) and v in (0, 1) else v


class SABnzbdSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS
    SETTINGS_LISTS = LISTS
    RESTARTABLE = True
    HIDDEN_KEYS = re.compile(r"^(api_key|nzb_key|config_conversion_version|notified_new_skin|logging\.log_new)$")
    SECRET_KEYS = re.compile(r"(password|pwd|_key|token|apikey|userkey|apprise_urls)$", re.I)

    async def _config(self) -> dict[str, Any]:
        data = await self.api("get_config")  # type: ignore[attr-defined]
        cfg = (data or {}).get("config") if isinstance(data, dict) else None
        if not isinstance(cfg, dict):
            raise ConnectorError("bad_response", "SABnzbd didn't return its configuration")
        return cfg

    async def _form_load(self, area: str) -> dict[str, Any]:
        cfg = await self._config()
        misc = cfg.get("misc") or {}
        out: dict[str, Any] = {}
        for k, v in misc.items():
            out[k] = _bool01(v) if k in BOOLS or k.startswith("enable_") else v
        if area == "notifications":
            for sec in NOTIFIERS:
                for k, v in (cfg.get(sec) or {}).items():
                    is_bool = k.endswith("_enable") or (sec in BOOL_PRIO and "_prio_" in k)
                    out[f"{sec}.{k}"] = _bool01(v) if is_bool else v
        if area == "special":
            for k, v in (cfg.get("logging") or {}).items():
                out[f"logging.{k}"] = v
        # masked passwords read as "set"
        return {k: ("********" if isinstance(v, str) and MASK.match(v) else v) for k, v in out.items()}

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        for k, v in changes.items():
            sec, key = k.split(".", 1) if "." in k else ("misc", k)
            await self.api("set_config", write=True, section=sec, keyword=key, value=_enc(v))  # type: ignore[attr-defined]

    async def _restart(self) -> None:
        await self.api("restart", write=True)  # type: ignore[attr-defined]

    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        cfg = await self._config()
        rows = []
        for r in cfg.get(res) or []:
            if not isinstance(r, dict) or not r.get("name"):
                continue
            row = {k: (_bool01(v) if (res == "servers" and k in SERVER_BOOLS) or (res == "rss" and k == "enable") else v) for k, v in r.items()}
            if res == "servers" and isinstance(row.get("password"), str) and MASK.match(row["password"]):
                row["password"] = "********"
            if res == "rss" and not isinstance(row.get("uri"), list):
                row["uri"] = [u for u in str(row.get("uri") or "").split(",") if u]
            if res == "categories" and row.get("pp") is not None:
                row["pp"] = str(row["pp"])
            row["id"] = r["name"]
            rows.append(row)
        return rows

    @staticmethod
    def _keyword(name: Any) -> str:
        n = str(name or "").strip()
        if not n or len(n) > 200 or any(c in n for c in "/\\\n\r"):
            raise ConnectorError("config", "That name isn't valid")
        return n

    async def _list_create(self, res: str, values: dict[str, Any]) -> Any:
        name = self._keyword(values.get("name") or (values.get("host") if res == "servers" else ""))
        if any(str(r["id"]).lower() == name.lower() for r in await self._list_load(res)):
            raise ConnectorError("config", f"'{name}' already exists")
        params = {k: _enc(v) for k, v in values.items() if k != "name" and not (k == "password" and v in ("", None))}
        await self.api("set_config", write=True, section=res, name=name, **params)  # type: ignore[attr-defined]
        return name

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        await self.api("set_config", write=True, section=res, keyword=rid, name=rid, **{k: _enc(v) for k, v in changes.items()})  # type: ignore[attr-defined]

    async def _list_delete(self, res: str, rid: str, row: dict[str, Any]) -> None:
        await self.api("del_config", write=True, section=res, keyword=rid)  # type: ignore[attr-defined]
