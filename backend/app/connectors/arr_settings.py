"""Servarr settings editing (Stage 12, D39), covering every area of the Sonarr, Radarr and Prowlarr Settings menus.

Everything goes through the app's own API. Writes always start from a fresh GET and apply
only the fields the user changed, so a stale browser tab can't overwrite other settings.
Secret fields (passwords, API keys) never reach the browser: they are replaced by a
placeholder that is swapped back for the stored value on save. The app's own API key is
never shown or editable here, because ArrHub depends on it.

Which areas an app has is declared on the connector class (SETTINGS_CONFIG, SETTINGS_PROVIDERS,
SETTINGS_RESOURCES, SETTINGS_FEATURES); anything else is refused.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Callable, ClassVar

import httpx

from .base import ConnectorError

SECRET = "__arrhub_unchanged__"
SECRET_PRIVACY = {"password", "apikey"}

# ---- config areas (/config/{area}) ---------------------------------------------------------------------
CONFIG_SECRETS = {"password", "proxyPassword", "sslCertPassword"}
CONFIG_HIDDEN = {"id", "apiKey", "sslCertHash", "passwordConfirmation"}
# Host settings ArrHub's own connection (or your login) depends on
CONFIG_RISKY = {"bindAddress", "port", "sslPort", "enableSsl", "urlBase", "authenticationMethod", "authenticationRequired",
                "username", "password", "sslCertPath", "sslCertPassword"}
CONFIG_RESTART = {"bindAddress", "port", "sslPort", "enableSsl", "urlBase", "sslCertPath", "sslCertPassword"}
CONFIG_GROUPS: dict[str, dict[str, str]] = {
    "host": {
        **dict.fromkeys(("bindAddress", "port", "urlBase", "instanceName", "applicationUrl", "enableSsl", "sslPort", "sslCertPath",
                         "sslCertPassword", "launchBrowser"), "Host"),
        **dict.fromkeys(("authenticationMethod", "authenticationRequired", "username", "password", "certificateValidation",
                         "trustCgnatIpAddresses"), "Security"),
        **dict.fromkeys(("proxyEnabled", "proxyType", "proxyHostname", "proxyPort", "proxyUsername", "proxyPassword",
                         "proxyBypassFilter", "proxyBypassLocalAddresses"), "Proxy"),
        **dict.fromkeys(("logLevel", "consoleLogLevel", "logSizeLimit", "logDbEnabled", "logFileCount"), "Logging"),
        "analyticsEnabled": "Analytics",
        **dict.fromkeys(("branch", "updateAutomatically", "updateMechanism", "updateScriptPath"), "Updates"),
        **dict.fromkeys(("backupFolder", "backupInterval", "backupRetention"), "Backups"),
    },
    "ui": {
        **dict.fromkeys(("firstDayOfWeek", "calendarWeekColumnHeader"), "Calendar"),
        **dict.fromkeys(("movieRuntimeFormat",), "Movies"),
        **dict.fromkeys(("shortDateFormat", "longDateFormat", "timeFormat", "showRelativeDates", "timeZone"), "Dates"),
        **dict.fromkeys(("theme", "enableColorImpairedMode"), "Style"),
        **dict.fromkeys(("uiLanguage", "movieInfoLanguage"), "Language"),
    },
}
# config keys whose choices come from another endpoint: key -> (endpoint, value key, label key, extra first option)
CONFIG_REFS: dict[str, tuple[str, str, str, tuple[Any, str] | None]] = {
    "uiLanguage": ("language", "id", "name", None),
    "movieInfoLanguage": ("language", "id", "name", None),
    "listSyncTag": ("tag", "id", "label", (0, "No tag")),
}
UNITS = {"minimumAge": "minutes", "retention": "days", "maximumSize": "MB", "rssSyncInterval": "minutes", "recycleBinCleanupDays": "days",
         "minimumFreeSpaceWhenImporting": "MB", "availabilityDelay": "days", "checkForFinishedDownloadInterval": "minutes",
         "backupInterval": "days", "backupRetention": "days", "logSizeLimit": "MB", "usenetDelay": "minutes", "torrentDelay": "minutes"}
HELP = {
    "minimumAge": "Usenet only: how old a release must be before it's grabbed, so it can propagate.",
    "retention": "Usenet only: ignore releases older than this. 0 means unlimited.",
    "maximumSize": "Releases larger than this are not grabbed. 0 means unlimited.",
    "rssSyncInterval": "How often indexer RSS feeds are checked. 0 turns RSS sync off. Minimum 10 minutes.",
    "enableCompletedDownloadHandling": "Import finished downloads from the download client automatically.",
    "autoRedownloadFailed": "Search for and grab another release when a download fails.",
    "listSyncLevel": "What to do with library items that drop off all your lists.",
    "applicationUrl": "The external address of this app, used in links in notifications.",
    "urlBase": "For reverse proxies. ArrHub uses this path to reach the app.",
    "copyUsingHardlinks": "Hardlink instead of copy when importing from torrents that keep seeding.",
}

PROVIDER_LABEL = {"downloadclient": "download client", "indexer": "indexer", "importlist": "import list", "notification": "connection",
                  "metadata": "metadata", "applications": "app", "indexerproxy": "indexer proxy"}
# top-level provider keys that are not user settings (read-only, structural or handled separately)
PROVIDER_FIXED = {"id", "implementation", "implementationName", "configContract", "infoLink", "message", "presets",
                  "fields", "tags", "protocol", "supportsRss", "supportsSearch", "link", "listType", "listOrder",
                  "minRefreshInterval", "testCommand", "indexerId", "added", "sortName", "definitionName", "description",
                  "language", "encoding", "privacy", "indexerUrls", "legacyUrls", "capabilities", "appProfile"}

LABELS: dict[str, str] = {
    # media management
    "autoUnmonitorPreviouslyDownloadedEpisodes": "Unmonitor deleted episodes",
    "autoUnmonitorPreviouslyDownloadedMovies": "Unmonitor deleted movies",
    "recycleBin": "Recycling bin path", "recycleBinCleanupDays": "Recycling bin cleanup",
    "downloadPropersAndRepacks": "Propers and repacks", "createEmptySeriesFolders": "Create empty series folders",
    "createEmptyMovieFolders": "Create empty movie folders", "deleteEmptyFolders": "Delete empty folders",
    "fileDate": "Change file date", "rescanAfterRefresh": "Rescan folder after refresh",
    "setPermissionsLinux": "Set permissions", "chmodFolder": "chmod folder", "chownGroup": "chown group",
    "episodeTitleRequired": "Episode title required", "skipFreeSpaceCheckWhenImporting": "Skip free space check",
    "minimumFreeSpaceWhenImporting": "Minimum free space", "copyUsingHardlinks": "Use hardlinks instead of copy",
    "useScriptImport": "Import using script", "scriptImportPath": "Import script path",
    "importExtraFiles": "Import extra files", "extraFileExtensions": "Extra file extensions",
    "enableMediaInfo": "Analyse video files", "autoRenameFolders": "Rename movie folders",
    "pathsDefaultStatic": "Static default paths", "userRejectedExtensions": "Rejected file extensions",
    # naming
    "renameEpisodes": "Rename episodes", "renameMovies": "Rename movies", "replaceIllegalCharacters": "Replace illegal characters",
    "colonReplacementFormat": "Colon replacement", "customColonReplacementFormat": "Custom colon replacement",
    "multiEpisodeStyle": "Multi-episode style", "standardEpisodeFormat": "Standard episode format",
    "dailyEpisodeFormat": "Daily episode format", "animeEpisodeFormat": "Anime episode format",
    "seriesFolderFormat": "Series folder format", "seasonFolderFormat": "Season folder format",
    "specialsFolderFormat": "Specials folder format", "standardMovieFormat": "Movie file format",
    "movieFolderFormat": "Movie folder format",
    # indexer options
    "minimumAge": "Minimum age", "retention": "Retention", "maximumSize": "Maximum size", "rssSyncInterval": "RSS sync interval",
    "preferIndexerFlags": "Prefer indexer flags", "availabilityDelay": "Availability delay", "allowHardcodedSubs": "Allow hardcoded subs",
    "whitelistedHardcodedSubs": "Allowed hardcoded sub languages",
    # download client options
    "downloadClientWorkingFolders": "Download client working folders", "enableCompletedDownloadHandling": "Completed download handling",
    "autoRedownloadFailed": "Redownload failed", "autoRedownloadFailedFromInteractiveSearch": "Redownload failed from interactive search",
    "checkForFinishedDownloadInterval": "Check for finished downloads every",
    # import list options
    "listSyncLevel": "Clean library level", "listSyncTag": "Tag for removed items", "importListSyncInterval": "List sync interval",
    # metadata options
    "certificationCountry": "Certification country",
    # host (general)
    "bindAddress": "Bind address", "port": "Port number", "urlBase": "URL base", "instanceName": "Instance name",
    "applicationUrl": "Application URL", "enableSsl": "Enable SSL", "sslPort": "SSL port", "sslCertPath": "SSL certificate path",
    "sslCertPassword": "SSL certificate password", "launchBrowser": "Open browser on start",
    "authenticationMethod": "Authentication", "authenticationRequired": "Authentication required", "username": "Username",
    "password": "Password", "certificateValidation": "Certificate validation", "trustCgnatIpAddresses": "Trust CGNAT addresses as local",
    "proxyEnabled": "Use a proxy", "proxyType": "Proxy type", "proxyHostname": "Proxy hostname", "proxyPort": "Proxy port",
    "proxyUsername": "Proxy username", "proxyPassword": "Proxy password", "proxyBypassFilter": "Proxy bypass list",
    "proxyBypassLocalAddresses": "Bypass proxy for local addresses", "logLevel": "Log level", "consoleLogLevel": "Console log level",
    "logSizeLimit": "Log size limit", "logDbEnabled": "Log to database", "analyticsEnabled": "Send anonymous usage data",
    "branch": "Update branch", "updateAutomatically": "Install updates automatically", "updateMechanism": "Update mechanism",
    "updateScriptPath": "Update script path", "backupFolder": "Backup folder", "backupInterval": "Backup interval",
    "backupRetention": "Backup retention",
    # ui
    "firstDayOfWeek": "First day of week", "calendarWeekColumnHeader": "Week column header", "shortDateFormat": "Short date format",
    "longDateFormat": "Long date format", "timeFormat": "Time format", "showRelativeDates": "Show relative dates",
    "enableColorImpairedMode": "Colour-impaired mode", "uiLanguage": "UI language", "theme": "Theme",
    "movieRuntimeFormat": "Runtime format", "movieInfoLanguage": "Movie info language",
    # providers
    "enable": "Enabled", "enableRss": "RSS", "enableAutomaticSearch": "Automatic search",
    "enableInteractiveSearch": "Interactive search", "priority": "Priority", "removeCompletedDownloads": "Remove completed",
    "removeFailedDownloads": "Remove failed", "seasonSearchMaximumSingleEpisodeAge": "Season search max single-episode age",
    "enableAuto": "Enabled (automatic add)", "searchForMissingEpisodes": "Search for missing episodes",
    "searchOnAdd": "Search on add", "shouldMonitor": "Monitor", "monitor": "Monitor", "rootFolderPath": "Root folder",
    "qualityProfileId": "Quality profile", "minimumAvailability": "Minimum availability", "downloadClientId": "Download client",
    "appProfileId": "Sync profile", "syncLevel": "Sync level", "redirect": "Redirect downloads", "monitorNewItems": "Monitor new seasons",
    "seriesType": "Series type", "seasonFolder": "Season folders", "includeHealthWarnings": "Include health warnings",
}
ENUMS: dict[str, dict[str, list[tuple[Any, str]]]] = {
    "*": {
        "downloadPropersAndRepacks": [("preferAndUpgrade", "Prefer and upgrade"), ("doNotUpgrade", "Do not upgrade automatically"), ("doNotPrefer", "Do not prefer")],
        "rescanAfterRefresh": [("always", "Always"), ("afterManual", "After manual refresh"), ("never", "Never")],
        "episodeTitleRequired": [("always", "Always"), ("bulkSeasonReleases", "Only for bulk season releases"), ("never", "Never")],
        # host
        "authenticationMethod": [("none", "None"), ("basic", "Basic (browser popup)"), ("forms", "Forms (login page)"), ("external", "External")],
        "authenticationRequired": [("enabled", "Enabled"), ("disabledForLocalAddresses", "Disabled for local addresses")],
        "certificateValidation": [("enabled", "Enabled"), ("disabledForLocalAddresses", "Disabled for local addresses"), ("disabled", "Disabled")],
        "proxyType": [("http", "HTTP(S)"), ("socks4", "SOCKS4"), ("socks5", "SOCKS5 (Tor)")],
        "updateMechanism": [("builtIn", "Built-in"), ("script", "Script"), ("external", "External"), ("apt", "Apt"), ("docker", "Docker")],
        "logLevel": [("info", "Info"), ("debug", "Debug"), ("trace", "Trace")],
        # ui
        "firstDayOfWeek": [(0, "Sunday"), (1, "Monday")],
        "calendarWeekColumnHeader": [("ddd M/D", "Tue 3/25"), ("ddd MM/DD", "Tue 03/25"), ("ddd D/M", "Tue 25/3"), ("ddd DD/MM", "Tue 25/03")],
        "shortDateFormat": [("MMM D YYYY", "Mar 25 2014"), ("DD MMM YYYY", "25 Mar 2014"), ("MM/D/YYYY", "03/25/2014"),
                            ("MM/DD/YYYY", "03/25/2014 (padded)"), ("DD/MM/YYYY", "25/03/2014"), ("YYYY-MM-DD", "2014-03-25")],
        "longDateFormat": [("dddd, MMMM D YYYY", "Tuesday, March 25, 2014"), ("dddd, D MMMM YYYY", "Tuesday, 25 March, 2014")],
        "timeFormat": [("h(:mm)a", "5pm / 5:30pm"), ("HH:mm", "17:00 / 17:30")],
        "theme": [("auto", "Auto (follow system)"), ("dark", "Dark"), ("light", "Light")],
    },
    "sonarr": {
        "fileDate": [("none", "None"), ("localAirDate", "Local air date"), ("utcAirDate", "UTC air date")],
        "colonReplacementFormat": [(0, "Delete"), (1, "Replace with dash"), (2, "Replace with space dash"),
                                   (3, "Replace with space dash space"), (4, "Smart replace"), (5, "Custom")],
        "multiEpisodeStyle": [(0, "Extend"), (1, "Duplicate"), (2, "Repeat"), (3, "Scene"), (4, "Range"), (5, "Prefixed range")],
        "listSyncLevel": [("disabled", "Disabled"), ("logOnly", "Log only"), ("keepAndUnmonitor", "Keep and unmonitor"), ("keepAndTag", "Keep and tag")],
    },
    "radarr": {
        "fileDate": [("none", "None"), ("cinemas", "In cinemas date"), ("release", "Physical release date")],
        "colonReplacementFormat": [("delete", "Delete"), ("dash", "Replace with dash"), ("spaceDash", "Replace with space dash"),
                                   ("spaceDashSpace", "Replace with space dash space"), ("smart", "Smart replace")],
        "listSyncLevel": [("disabled", "Disabled"), ("logOnly", "Log only"), ("keepAndUnmonitor", "Keep and unmonitor"),
                          ("removeAndKeep", "Remove and keep files"), ("removeAndDelete", "Remove and delete files")],
        "movieRuntimeFormat": [("hoursMinutes", "1h 15m"), ("minutes", "75 mins")],
    },
}
# enum-like provider props (only applied when the app sends a string, since older versions used booleans)
PROP_ENUMS: dict[str, list[tuple[Any, str]]] = {
    "syncLevel": [("disabled", "Disabled"), ("addOnly", "Add and remove only"), ("fullSync", "Full sync")],
    "shouldMonitor": [("all", "All episodes"), ("future", "Future episodes"), ("missing", "Missing episodes"), ("existing", "Existing episodes"),
                      ("recent", "Recent episodes"), ("pilot", "Pilot episode"), ("firstSeason", "First season"), ("lastSeason", "Last season"),
                      ("monitorSpecials", "Monitor specials"), ("unmonitorSpecials", "Unmonitor specials"), ("none", "None")],
    "monitor": [("movieOnly", "Movie only"), ("movieAndCollection", "Movie and collection"), ("none", "None")],
    "monitorNewItems": [("all", "All seasons"), ("none", "None")],
    "seriesType": [("standard", "Standard"), ("daily", "Daily"), ("anime", "Anime")],
    "minimumAvailability": [("announced", "Announced"), ("inCinemas", "In cinemas"), ("released", "Released")],
}
# provider props whose choices come from another endpoint
PROP_REFS: dict[str, tuple[str, str, str, tuple[Any, str] | None]] = {
    "qualityProfileId": ("qualityprofile", "id", "name", None),
    "rootFolderPath": ("rootfolder", "path", "path", None),
    "downloadClientId": ("downloadclient", "id", "name", (0, "Any download client")),
    "appProfileId": ("appprofile", "id", "name", None),
}
LONG_TEXT = re.compile(r"Format$")


def humanize(key: str) -> str:
    if key in LABELS:
        return LABELS[key]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key).split()
    return " ".join([words[0].capitalize(), *[w.lower() for w in words[1:]]]) if words else key


def kind_of(v: Any) -> str | None:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str) or v is None:
        return "text"
    return None


def coerce(key: str, current: Any, new: Any) -> Any:
    """Accept a new value only if it has the same shape as the current one."""
    k = kind_of(current)
    if k == "bool" and isinstance(new, bool):
        return new
    if k == "int" and isinstance(new, int) and not isinstance(new, bool):
        return new
    if k == "float" and isinstance(new, (int, float)) and not isinstance(new, bool):
        return float(new)
    if k == "text" and (new is None or isinstance(new, str)):
        if isinstance(new, str) and len(new) > 4000:
            raise ConnectorError("config", f"{humanize(key)} is too long")
        return new
    raise ConnectorError("config", f"Invalid value for {humanize(key)}")


def coerce_field(name: str, cur: Any, v: Any) -> Any:
    """Provider/specification field values: lists stay lists, untyped defaults trust the form type."""
    if isinstance(cur, list) or isinstance(v, list):
        return v if isinstance(v, list) else [v]
    if cur is None:
        return v
    if isinstance(cur, (int, float)) and not isinstance(cur, bool) and isinstance(v, str) and v.strip() == "":
        return 0
    return coerce(name, cur, v)


def is_secret(f: dict) -> bool:
    return str(f.get("privacy") or "").lower() in SECRET_PRIVACY or str(f.get("type") or "").lower() == "password"


def mask_fields(fields: list[dict]) -> list[dict]:
    out = []
    for f in fields or []:
        if f.get("hidden") in ("hidden", True):
            continue
        g = {k: f.get(k) for k in ("name", "label", "unit", "helpText", "helpLink", "value", "type", "advanced",
                                     "selectOptions", "isFloat", "order", "placeholder")}
        if is_secret(f):
            g["secret"] = True
            g["value"] = SECRET if f.get("value") not in (None, "") else ""
        out.append(g)
    return out


def provider_props(item: dict, options: dict[str, list[dict]] | None = None) -> list[dict]:
    props = []
    supports = {k for k, v in item.items() if k.startswith("supports") and v is False}
    for k, v in item.items():
        if k in PROVIDER_FIXED or k.startswith("supports") or k.startswith("_"):
            continue
        if k.startswith("on") and f"supports{k[0].upper()}{k[1:]}" in supports:
            continue
        t = kind_of(v)
        if t is None:
            continue
        p: dict[str, Any] = {"key": k, "label": humanize(k), "type": t, "value": v}
        if k in PROP_ENUMS and isinstance(v, str):
            p["type"], p["options"] = "select", [{"value": a, "label": b} for a, b in PROP_ENUMS[k]]
        elif options and k in options:
            p["type"], p["options"] = "select", options[k]
        props.append(p)
    return props


def template_key(t: dict) -> str:
    """Prowlarr indexers share one implementation (Cardigann); their definition name tells them apart."""
    return str(t.get("definitionName") or t.get("implementation") or "")


def _opts(rows: Any, vkey: str, lkey: str, first: tuple[Any, str] | None) -> list[dict]:
    out = [{"value": first[0], "label": first[1]}] if first else []
    for r in rows or []:
        if isinstance(r, dict) and r.get(vkey) is not None:
            out.append({"value": r.get(vkey), "label": str(r.get(lkey) or r.get(vkey))})
    return out


def _as_list(v: Any) -> list[str]:
    if isinstance(v, list):
        return [str(x) for x in v]
    if isinstance(v, str):
        return [s.strip() for s in v.split(",") if s.strip()]
    return []


# ---- simple resources: small CRUD lists ------------------------------------------------------------------
def RF(key: str, type_: str, label: str, **kw: Any) -> dict[str, Any]:
    return {"key": key, "type": type_, "label": label, **kw}


def _tags_text(ids: list[int], tags: dict[int, str]) -> str:
    return ", ".join(tags.get(t, f"#{t}") for t in ids or []) or "(no tags)"


RESOURCES: dict[str, dict[str, Any]] = {
    "delayprofile": {
        "path": "delayprofile", "one": "delay profile",
        "fields": [RF("enableUsenet", "bool", "Usenet"), RF("enableTorrent", "bool", "Torrent"),
                   RF("preferredProtocol", "select", "Preferred protocol", options=[{"value": "usenet", "label": "Usenet"}, {"value": "torrent", "label": "Torrent"}]),
                   RF("usenetDelay", "int", "Usenet delay", unit="minutes"), RF("torrentDelay", "int", "Torrent delay", unit="minutes"),
                   RF("bypassIfHighestQuality", "bool", "Bypass if highest quality"),
                   RF("bypassIfAboveCustomFormatScore", "bool", "Bypass if above custom format score"),
                   RF("minimumCustomFormatScore", "int", "Minimum custom format score"), RF("tags", "tags", "Tags")],
        "defaults": {"enableUsenet": True, "enableTorrent": True, "preferredProtocol": "usenet", "usenetDelay": 0, "torrentDelay": 0,
                     "bypassIfHighestQuality": True, "bypassIfAboveCustomFormatScore": False, "minimumCustomFormatScore": 0, "tags": []},
        "title": lambda x, tags: "Default (everything without a tagged profile)" if x.get("id") == 1 else _tags_text(x.get("tags"), tags),
        "subtitle": lambda x, tags: " · ".join(
            [f"Prefer {x.get('preferredProtocol') or 'usenet'}"]
            + ([f"Usenet delay {x.get('usenetDelay') or 0} min"] if x.get("enableUsenet") else ["Usenet off"])
            + ([f"Torrent delay {x.get('torrentDelay') or 0} min"] if x.get("enableTorrent") else ["Torrent off"])),
        "protected": lambda x: x.get("id") == 1,
    },
    "releaseprofile": {
        "path": "releaseprofile", "one": "release profile",
        "fields": [RF("name", "text", "Name"), RF("enabled", "bool", "Enabled"),
                   RF("required", "list", "Must contain", help="Any of these terms (or /regex/) must be in the release name."),
                   RF("ignored", "list", "Must not contain", help="Releases with any of these terms are rejected."),
                   RF("indexerId", "ref", "Indexer", ref=("indexer", "id", "name", (0, "Any indexer"))), RF("tags", "tags", "Tags")],
        "defaults": {"name": "", "enabled": True, "required": [], "ignored": [], "indexerId": 0, "tags": []},
        "title": lambda x, tags: x.get("name") or "(unnamed)",
        "subtitle": lambda x, tags: " · ".join(b for b in (
            f"must contain {', '.join(_as_list(x.get('required')))}" if _as_list(x.get("required")) else "",
            f"must not contain {', '.join(_as_list(x.get('ignored')))}" if _as_list(x.get("ignored")) else "",
            "" if x.get("enabled", True) else "disabled") if b) or "No terms",
    },
    "remotepathmapping": {
        "path": "remotepathmapping", "one": "remote path mapping",
        "fields": [RF("host", "text", "Host", help="The download client's host, exactly as set in the download client."),
                   RF("remotePath", "path", "Remote path", help="Root path the download client reports."),
                   RF("localPath", "path", "Local path", help="Where this app sees the same folder.")],
        "defaults": {"host": "", "remotePath": "", "localPath": ""},
        "title": lambda x, tags: f"{x.get('host')}: {x.get('remotePath')}",
        "subtitle": lambda x, tags: f"→ {x.get('localPath')}",
    },
    "importlistexclusion": {
        "path": "importlistexclusion", "one": "list exclusion",
        "fields": [RF("title", "text", "Title"), RF("tvdbId", "int", "TVDB ID")],
        "defaults": {"title": "", "tvdbId": 0},
        "title": lambda x, tags: x.get("title") or f"TVDB {x.get('tvdbId')}",
        "subtitle": lambda x, tags: f"TVDB {x.get('tvdbId')}",
    },
    "exclusions": {
        "path": "exclusions", "one": "list exclusion",
        "fields": [RF("movieTitle", "text", "Title"), RF("movieYear", "int", "Year"), RF("tmdbId", "int", "TMDB ID")],
        "defaults": {"movieTitle": "", "movieYear": 0, "tmdbId": 0},
        "title": lambda x, tags: f"{x.get('movieTitle') or 'TMDB ' + str(x.get('tmdbId'))}" + (f" ({x['movieYear']})" if x.get("movieYear") else ""),
        "subtitle": lambda x, tags: f"TMDB {x.get('tmdbId')}",
    },
    "appprofile": {
        "path": "appprofile", "one": "sync profile",
        "fields": [RF("name", "text", "Name"), RF("enableRss", "bool", "RSS"), RF("enableInteractiveSearch", "bool", "Interactive search"),
                   RF("enableAutomaticSearch", "bool", "Automatic search"), RF("minimumSeeders", "int", "Minimum seeders")],
        "defaults": {"name": "", "enableRss": True, "enableInteractiveSearch": True, "enableAutomaticSearch": True, "minimumSeeders": 1},
        "title": lambda x, tags: x.get("name") or "(unnamed)",
        "subtitle": lambda x, tags: " · ".join(n for k, n in (("enableRss", "RSS"), ("enableAutomaticSearch", "Automatic search"),
                                                           ("enableInteractiveSearch", "Interactive search")) if x.get(k)) or "Nothing enabled",
    },
    "tag": {
        "path": "tag", "one": "tag",
        "fields": [RF("label", "text", "Label", help="Lowercase letters, numbers and dashes.")],
        "defaults": {"label": ""},
        "title": lambda x, tags: x.get("label") or "",
        "subtitle": lambda x, tags: x.get("_usage") or "Not used",
    },
}


def _usage(detail: dict) -> tuple[str, int]:
    parts, total = [], 0
    for k, v in detail.items():
        if k.endswith("Ids") and isinstance(v, list) and v:
            noun = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", k[:-3]).lower()
            noun = {"series": "series", "movie": "movie", "auto tag": "auto tag"}.get(noun, noun)
            parts.append(f"{len(v)} {noun}{'' if len(v) == 1 or noun.endswith('s') else 's'}")
            total += len(v)
    return ("Used by " + ", ".join(parts)) if parts else "Not used", total


class ArrSettingsMixin:
    """Mixed into the Sonarr, Radarr and Prowlarr connectors. Requires request/get/soft and api_prefix from ServarrConnector."""
    api_prefix: ClassVar[str]
    SETTINGS_CONFIG: ClassVar[tuple[str, ...]] = ()
    SETTINGS_PROVIDERS: ClassVar[tuple[str, ...]] = ()
    SETTINGS_RESOURCES: ClassVar[tuple[str, ...]] = ()
    # rootfolders, profiles, qualitydefinitions, customformats
    SETTINGS_FEATURES: ClassVar[tuple[str, ...]] = ()

    def _enums(self) -> dict[str, list[tuple[Any, str]]]:
        return {**ENUMS["*"], **ENUMS.get(self.meta.type, {})}  # type: ignore[attr-defined]

    def _feature(self, name: str) -> None:
        if name not in self.SETTINGS_FEATURES:
            raise ConnectorError("config", f"{self.meta.name} has no {name} settings")  # type: ignore[attr-defined]

    async def _ref_options(self, keys: set[str], refs: dict[str, tuple[str, str, str, tuple[Any, str] | None]]) -> dict[str, list[dict]]:
        """Load the choices for reference fields (quality profiles, root folders, tags…). Failures just leave plain inputs."""
        wanted = {k: refs[k] for k in keys if k in refs}
        endpoints = sorted({v[0] for v in wanted.values()})
        if not endpoints:
            return {}
        r = await self.soft(**{e: self.memoized(f"settings:{e}", 30, lambda e=e: self.get(f"{self.api_prefix}/{e}")) for e in endpoints})  # type: ignore[attr-defined]
        return {k: _opts(r[e], vk, lk, first) for k, (e, vk, lk, first) in wanted.items() if isinstance(r.get(e), list)}

    def _invalidate(self, *endpoints: str) -> None:
        memo = getattr(self, "memo", None)
        if isinstance(memo, dict):
            for e in endpoints:
                memo.pop(f"settings:{e}", None)

    # ---- config areas (media management, naming, indexer/download client/import list options, general, UI) ---------
    def _area(self, area: str) -> str:
        if area not in self.SETTINGS_CONFIG:
            raise ConnectorError("config", f"Unknown settings area '{area}'")
        return f"{self.api_prefix}/config/{area}"

    async def settings_config(self, area: str) -> dict[str, Any]:
        data = await self.get(self._area(area))  # type: ignore[attr-defined]
        enums = self._enums()
        refs = await self._ref_options(set(data), CONFIG_REFS)
        groups = CONFIG_GROUPS.get(area, {})
        fields = []
        for k, v in data.items():
            t = kind_of(v)
            if k in CONFIG_HIDDEN or t is None or k.startswith("include") or k.endswith("Example"):
                continue
            f: dict[str, Any] = {"key": k, "label": humanize(k), "type": t, "value": v}
            if k in CONFIG_SECRETS:
                f["type"], f["value"] = "secret", SECRET if v not in (None, "") else ""
            elif k in enums:
                opts = [{"value": a, "label": b} for a, b in enums[k]]
                if v not in [a for a, _ in enums[k]]:  # a value this ArrHub version doesn't know: keep it selectable
                    opts.append({"value": v, "label": str(v)})
                f["type"], f["options"] = "select", opts
            elif k in refs:
                f["type"], f["options"] = "select", refs[k]
            elif t == "text" and LONG_TEXT.search(k):
                f["type"] = "format"
            if groups:
                f["group"] = groups.get(k, "Other")
            if area == "host" and k in CONFIG_RISKY:
                f["risky"] = True
            if area == "host" and k in CONFIG_RESTART:
                f["restart"] = True
            if k in UNITS:
                f["unit"] = UNITS[k]
            if k in HELP:
                f["help"] = HELP[k]
            fields.append(f)
        return {"area": area, "fields": fields}

    async def settings_config_save(self, area: str, changes: dict[str, Any]) -> dict[str, Any]:
        path = self._area(area)
        if not changes:
            raise ConnectorError("config", "Nothing to change")
        data = await self.get(path)  # type: ignore[attr-defined]
        enums = self._enums()
        diff = []
        for k, v in changes.items():
            if k in CONFIG_HIDDEN or k not in data:
                raise ConnectorError("config", f"Unknown setting '{k}'")
            if k in CONFIG_SECRETS:
                if v == SECRET:
                    continue
                if not (v is None or isinstance(v, str)):
                    raise ConnectorError("config", f"Invalid value for {humanize(k)}")
                if v != data[k]:
                    diff.append({"field": humanize(k), "from": "(set)" if data[k] else None, "to": "(changed)" if v else None, "secret": True})
                    data[k] = v
                continue
            nv = coerce(k, data[k], v)
            if k in enums and nv not in [a for a, _ in enums[k]] and nv != data[k]:
                raise ConnectorError("config", f"Invalid choice for {humanize(k)}")
            if data[k] != nv:
                d = {"field": humanize(k), "from": data[k], "to": nv}
                if area == "host" and k in CONFIG_RESTART:
                    d["restart"] = True
                diff.append(d)
                data[k] = nv
        if diff:
            await self.request("PUT", f"{path}/{data.get('id', 1)}", json=data)  # type: ignore[attr-defined]
        return {"changed": diff, "restart": any(d.get("restart") for d in diff)}

    async def settings_restart(self) -> dict[str, Any]:
        await self.request("POST", f"{self.api_prefix}/system/restart", expect_json=False)  # type: ignore[attr-defined]
        return {"restarting": True}

    # ---- root folders ------------------------------------------------------------------------
    async def settings_root_folders(self) -> list[dict[str, Any]]:
        self._feature("rootfolders")
        data = await self.get(f"{self.api_prefix}/rootfolder")  # type: ignore[attr-defined]
        return [{"id": r.get("id"), "path": r.get("path"), "accessible": r.get("accessible", True), "free": r.get("freeSpace"),
                 "unmapped": len(r.get("unmappedFolders") or [])} for r in data or []]

    async def settings_root_folder_add(self, path: str) -> dict[str, Any]:
        self._feature("rootfolders")
        r = await self.request("POST", f"{self.api_prefix}/rootfolder", json={"path": path})  # type: ignore[attr-defined]
        self._invalidate("rootfolder")
        return {"id": r.get("id"), "path": r.get("path")}

    async def settings_root_folder_delete(self, rid: int) -> dict[str, Any]:
        rows = {r["id"]: r for r in await self.settings_root_folders()}
        if rid not in rows:
            raise ConnectorError("not_found", "Root folder not found", 404)
        await self.request("DELETE", f"{self.api_prefix}/rootfolder/{rid}", expect_json=False)  # type: ignore[attr-defined]
        self._invalidate("rootfolder")
        return {"path": rows[rid]["path"]}

    # ---- providers (download clients, indexers, import lists, connections, metadata, apps, proxies) ----------------
    def _kind(self, kind: str) -> str:
        if kind not in self.SETTINGS_PROVIDERS:
            raise ConnectorError("config", f"Unknown provider type '{kind}'")
        return f"{self.api_prefix}/{kind}"

    @staticmethod
    def _provider_out(item: dict, options: dict[str, list[dict]] | None = None) -> dict[str, Any]:
        return {"id": item.get("id"), "name": item.get("name"), "implementation": item.get("implementation"),
                "implementation_name": item.get("implementationName") or item.get("implementation"),
                "template": template_key(item), "definition": item.get("definitionName") if item.get("definitionName") != item.get("implementation") else None,
                "protocol": item.get("protocol"), "privacy": item.get("privacy"), "info_link": item.get("infoLink"),
                "description": item.get("description"), "tags": item.get("tags") or [],
                "props": provider_props(item, options), "fields": mask_fields(item.get("fields") or [])}

    async def _schema(self, kind: str) -> list[dict]:
        base = self._kind(kind)
        return await self.memoized(f"schema:{kind}", 600, lambda: self.get(f"{base}/schema")) or []  # type: ignore[attr-defined]

    async def settings_providers(self, kind: str) -> dict[str, Any]:
        base = self._kind(kind)
        r = await self.soft(items=self.get(base), tags=self.get(f"{self.api_prefix}/tag"))  # type: ignore[attr-defined]
        if r["items"] is None:
            raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load"])[0])  # type: ignore[attr-defined]
        keys = {k for i in r["items"] for k in i}
        options = await self._ref_options(keys, PROP_REFS)
        return {"kind": kind, "items": [self._provider_out(i, options) for i in r["items"]],
                "tags": [{"id": t.get("id"), "label": t.get("label")} for t in (r["tags"] or [])]}

    async def settings_provider_schema(self, kind: str) -> list[dict[str, Any]]:
        """The types that can be added (light list; the full form comes from settings_provider_template)."""
        out = []
        for t in await self._schema(kind):
            out.append({"template": template_key(t), "implementation": t.get("implementation"),
                        "label": t.get("name") if t.get("definitionName") and t.get("name") else (t.get("implementationName") or t.get("implementation")),
                        "protocol": t.get("protocol"), "privacy": t.get("privacy"), "description": t.get("description"),
                        "language": t.get("language"), "presets": [p.get("name") for p in t.get("presets") or [] if p.get("name")]})
        return sorted(out, key=lambda x: str(x["label"] or "").lower())

    async def _template(self, kind: str, key: str | None, preset: str | None = None) -> dict:
        tpl = next((t for t in await self._schema(kind) if template_key(t) == key), None) \
            or next((t for t in await self._schema(kind) if t.get("implementation") == key), None)
        if not tpl:
            raise ConnectorError("config", f"Unknown type '{key}'")
        cur = copy.deepcopy(tpl)
        if preset:
            p = next((x for x in tpl.get("presets") or [] if x.get("name") == preset), None)
            if p:
                cur = {**cur, **{k: copy.deepcopy(v) for k, v in p.items() if k not in ("name", "id", "presets")}}
        cur.pop("id", None)
        cur.pop("presets", None)
        cur["name"] = (tpl.get("name") if tpl.get("definitionName") else None) or preset or ""
        return cur

    async def settings_provider_template(self, kind: str, key: str, preset: str | None = None) -> dict[str, Any]:
        cur = await self._template(kind, key, preset)
        options = await self._ref_options(set(cur), PROP_REFS)
        return {**self._provider_out({**cur, "id": None}, options), "preset": preset}

    async def _build_provider(self, kind: str, body: dict[str, Any], pid: int | None) -> tuple[dict, list[dict]]:
        """Merge the user's edits into a fresh copy (existing item or schema template)."""
        base = self._kind(kind)
        if pid is not None:
            cur = await self.get(f"{base}/{pid}")  # type: ignore[attr-defined]
        else:
            cur = await self._template(kind, body.get("template") or body.get("implementation"), body.get("preset"))
            cur["name"] = ""
        diff: list[dict] = []
        if "name" in body:
            name = str(body["name"] or "").strip()
            if not name or len(name) > 100:
                raise ConnectorError("config", "Name is required")
            if name != cur.get("name"):
                diff.append({"field": "Name", "from": cur.get("name") or None, "to": name})
            cur["name"] = name
        editable = {p["key"] for p in provider_props(cur)} - {"name"}
        for k, v in (body.get("props") or {}).items():
            if k not in editable:
                raise ConnectorError("config", f"'{k}' can't be changed")
            nv = coerce(k, cur.get(k), v)
            if k in PROP_ENUMS and isinstance(cur.get(k), str) and nv not in [a for a, _ in PROP_ENUMS[k]] and nv != cur.get(k):
                raise ConnectorError("config", f"Invalid choice for {humanize(k)}")
            if cur.get(k) != nv:
                diff.append({"field": humanize(k), "from": cur.get(k), "to": nv})
                cur[k] = nv
        if "tags" in body:
            tags = [int(t) for t in body["tags"] or []]
            if sorted(tags) != sorted(cur.get("tags") or []):
                diff.append({"field": "Tags", "from": cur.get("tags") or [], "to": tags})
            cur["tags"] = tags
        diff += _apply_fields(cur.get("fields") or [], body.get("fields") or {})
        return cur, diff

    async def settings_provider_save(self, kind: str, pid: int | None, body: dict[str, Any]) -> dict[str, Any]:
        item, diff = await self._build_provider(kind, body, pid)
        self._invalidate(kind)
        if pid is not None and not diff:
            return {"changed": [], "id": pid, "name": item.get("name")}
        base = self._kind(kind)
        if pid is None:
            r = await self.request("POST", base, json=item)  # type: ignore[attr-defined]
            return {"changed": diff, "id": r.get("id"), "name": r.get("name"), "created": True}
        await self.request("PUT", f"{base}/{pid}", json=item)  # type: ignore[attr-defined]
        return {"changed": diff, "id": pid, "name": item.get("name")}

    async def settings_provider_test(self, kind: str, pid: int | None, body: dict[str, Any]) -> dict[str, Any]:
        item, _ = await self._build_provider(kind, body, pid)
        if pid is None and not item.get("name"):
            item["name"] = "ArrHub test"
        try:
            await self.request("POST", f"{self._kind(kind)}/test", json=item, expect_json=False, timeout=httpx.Timeout(60.0, connect=5.0))  # type: ignore[attr-defined]
        except ConnectorError as e:
            if e.kind in ("validation", "bad_response"):
                return {"ok": False, "message": e.message}
            raise
        return {"ok": True, "message": "Test succeeded"}

    async def settings_provider_delete(self, kind: str, pid: int) -> dict[str, Any]:
        base = self._kind(kind)
        cur = await self.get(f"{base}/{pid}")  # type: ignore[attr-defined]
        await self.request("DELETE", f"{base}/{pid}", expect_json=False)  # type: ignore[attr-defined]
        self._invalidate(kind)
        return {"name": cur.get("name")}

    # ---- simple resources (delay/release/sync profiles, remote path mappings, exclusions, tags) -------------------------
    def _res(self, res: str) -> dict[str, Any]:
        if res not in self.SETTINGS_RESOURCES:
            raise ConnectorError("config", f"Unknown settings list '{res}'")
        return RESOURCES[res]

    async def settings_resources(self, res: str) -> dict[str, Any]:
        spec = self._res(res)
        p = self.api_prefix
        if res == "tag":
            r = await self.soft(detail=self.get(f"{p}/tag/detail"), tags=self.get(f"{p}/tag"))  # type: ignore[attr-defined]
            rows = r["detail"] if isinstance(r["detail"], list) else r["tags"]
            if rows is None:
                raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load tags"])[0])  # type: ignore[attr-defined]
            tags = {t.get("id"): t.get("label") for t in rows}
        else:
            r = await self.soft(items=self.get(f"{p}/{spec['path']}"), tags=self.get(f"{p}/tag"))  # type: ignore[attr-defined]
            if r["items"] is None:
                raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load"])[0])  # type: ignore[attr-defined]
            rows, tags = r["items"], {t.get("id"): t.get("label") for t in r["tags"] or []}
        present = {k for x in rows for k in x} or set(spec["defaults"])
        fields = []
        refs = {f["key"]: f["ref"] for f in spec["fields"] if f["type"] == "ref"}
        options = await self._ref_options(set(refs), refs) if refs else {}
        for f in spec["fields"]:
            if f["key"] not in present and f["key"] not in spec["defaults"]:
                continue
            g = {k: v for k, v in f.items() if k != "ref"}
            if f["type"] == "ref":
                g["type"], g["options"] = ("select", options[f["key"]]) if f["key"] in options else ("int", None)
            fields.append(g)
        items = []
        for x in rows:
            x = dict(x)
            usage = 0
            if res == "tag":
                x["_usage"], usage = _usage(x)
            values = {f["key"]: (_as_list(x.get(f["key"])) if f["type"] == "list" else x.get(f["key"])) for f in fields if f["key"] in x}
            prot = spec.get("protected")
            items.append({"id": x.get("id"), "title": spec["title"](x, tags), "subtitle": spec["subtitle"](x, tags), "values": values,
                          "protected": bool(prot and prot(x)), "in_use": usage > 0})
        return {"res": res, "one": spec["one"], "fields": fields, "items": items, "defaults": spec["defaults"],
                "tags": [{"id": k, "label": v} for k, v in tags.items()]}

    async def settings_resource_save(self, res: str, rid: int | None, values: dict[str, Any]) -> dict[str, Any]:
        spec = self._res(res)
        path = f"{self.api_prefix}/{spec['path']}"
        if rid is not None:
            cur = await self.get(f"{path}/{rid}")  # type: ignore[attr-defined]
        else:
            cur = copy.deepcopy(spec["defaults"])
            if res == "delayprofile":
                existing = await self.get(path) or []  # type: ignore[attr-defined]
                cur["order"] = max([int(x.get("order") or 0) for x in existing] + [0]) + 1
        types = {f["key"]: f for f in spec["fields"]}
        diff = []
        for k, v in values.items():
            f = types.get(k)
            if f is None:
                raise ConnectorError("config", f"Unknown setting '{k}'")
            old = cur.get(k)
            if f["type"] == "tags":
                if not isinstance(v, list) or not all(isinstance(t, int) and not isinstance(t, bool) for t in v):
                    raise ConnectorError("config", f"Invalid value for {f['label']}")
                if res == "delayprofile" and cur.get("id") == 1 and v:
                    raise ConnectorError("config", "The default delay profile can't have tags")
                nv: Any = sorted(set(v))
                same = sorted(old or []) == nv
            elif f["type"] == "list":
                if not isinstance(v, list) or not all(isinstance(s, str) for s in v):
                    raise ConnectorError("config", f"Invalid value for {f['label']}")
                nv = [s.strip() for s in v if s.strip()]
                if isinstance(old, str):  # older Sonarr: comma-separated text
                    nv = ",".join(nv)
                same = (_as_list(old) == _as_list(nv))
            elif f["type"] in ("int", "ref"):
                if not isinstance(v, int) or isinstance(v, bool):
                    raise ConnectorError("config", f"Invalid value for {f['label']}")
                nv, same = v, old == v
            elif f["type"] == "bool":
                if not isinstance(v, bool):
                    raise ConnectorError("config", f"Invalid value for {f['label']}")
                nv, same = v, old == v
            else:  # text, path, select
                if not isinstance(v, str) or len(v) > 2000:
                    raise ConnectorError("config", f"Invalid value for {f['label']}")
                nv = v.strip() if f["type"] != "text" or k in ("label", "name", "host") else v
                if f["type"] == "select" and nv not in [o["value"] for o in f.get("options") or []]:
                    raise ConnectorError("config", f"Invalid choice for {f['label']}")
                same = old == nv
            if not same:
                diff.append({"field": f["label"], "from": old, "to": nv})
                cur[k] = nv
        for req in ("name", "label"):
            if req in types and req in cur and not str(cur.get(req) or "").strip():
                raise ConnectorError("config", f"{types[req]['label']} is required")
        if res == "delayprofile" and cur.get("id") != 1 and not cur.get("tags"):
            raise ConnectorError("config", "A delay profile other than the default needs at least one tag")
        if res == "remotepathmapping" and not all(str(cur.get(k) or "").strip() for k in ("host", "remotePath", "localPath")):
            raise ConnectorError("config", "Host, remote path and local path are all required")
        self._invalidate(spec["path"])
        if rid is not None and not diff:
            return {"changed": [], "id": rid}
        if rid is None:
            r = await self.request("POST", path, json=cur)  # type: ignore[attr-defined]
            return {"changed": diff, "id": (r or {}).get("id") if isinstance(r, dict) else None, "created": True}
        await self.request("PUT", f"{path}/{rid}", json=cur)  # type: ignore[attr-defined]
        return {"changed": diff, "id": rid}

    async def settings_resource_delete(self, res: str, rid: int) -> dict[str, Any]:
        spec = self._res(res)
        path = f"{self.api_prefix}/{spec['path']}"
        cur = await self.get(f"{path}/{rid}")  # type: ignore[attr-defined]
        prot = spec.get("protected")
        if prot and prot(cur):
            raise ConnectorError("config", f"This {spec['one']} can't be removed")
        if res == "tag":
            try:
                detail = await self.get(f"{path}/detail/{rid}")  # type: ignore[attr-defined]
            except ConnectorError:
                detail = {}
            text, used = _usage(detail or {})
            if used:
                raise ConnectorError("config", f"Tag '{cur.get('label')}' is still in use ({text[8:]}). Remove it from those first.")
        await self.request("DELETE", f"{path}/{rid}", expect_json=False)  # type: ignore[attr-defined]
        self._invalidate(spec["path"])
        return {"name": spec["title"](cur, {})}

    # ---- quality definitions (file size limits) -------------------------------------------------
    async def settings_quality_definitions(self) -> list[dict[str, Any]]:
        self._feature("qualitydefinitions")
        data = await self.get(f"{self.api_prefix}/qualitydefinition")  # type: ignore[attr-defined]
        rows = sorted(data or [], key=lambda d: d.get("weight") or 0)
        return [{"id": d.get("id"), "quality": (d.get("quality") or {}).get("name"), "title": d.get("title"),
                 "min": d.get("minSize"), "preferred": d.get("preferredSize"), "max": d.get("maxSize")} for d in rows]

    async def settings_quality_definitions_save(self, changes: dict[str, dict[str, Any]]) -> dict[str, Any]:
        self._feature("qualitydefinitions")
        if not changes:
            raise ConnectorError("config", "Nothing to change")
        data = {str(d.get("id")): d for d in await self.get(f"{self.api_prefix}/qualitydefinition") or []}  # type: ignore[attr-defined]
        diff, changed = [], []
        api = {"title": "title", "min": "minSize", "preferred": "preferredSize", "max": "maxSize"}
        label = {"title": "title", "min": "minimum", "preferred": "preferred", "max": "maximum"}
        for did, ch in changes.items():
            d = data.get(str(did))
            if d is None:
                raise ConnectorError("config", f"Unknown quality definition {did}")
            name = d.get("title") or (d.get("quality") or {}).get("name")
            touched = False
            for k, v in ch.items():
                if k not in api:
                    raise ConnectorError("config", f"Unknown setting '{k}'")
                if k == "title":
                    if not isinstance(v, str) or not v.strip() or len(v) > 100:
                        raise ConnectorError("config", f"{name}: title is required")
                    v = v.strip()
                elif v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > 10000):
                    raise ConnectorError("config", f"{name}: invalid {label[k]} size")
                if d.get(api[k]) != v:
                    diff.append({"field": f"{name}: {label[k]}" + ("" if k == "title" else " (MB/min)"), "from": d.get(api[k]), "to": v})
                    d[api[k]] = v
                    touched = True
            lo, pref, hi = d.get("minSize") or 0, d.get("preferredSize"), d.get("maxSize")
            if (hi is not None and lo > hi) or (pref is not None and (pref < lo or (hi is not None and pref > hi))):
                raise ConnectorError("config", f"{name}: sizes must go minimum ≤ preferred ≤ maximum")
            if touched:
                changed.append(d)
        if changed:
            try:
                await self.request("PUT", f"{self.api_prefix}/qualitydefinition/update", json=changed)  # type: ignore[attr-defined]
            except ConnectorError as e:
                if e.kind != "not_found" and e.status_code != 405:
                    raise
                for d in changed:  # older versions: one at a time
                    await self.request("PUT", f"{self.api_prefix}/qualitydefinition/{d['id']}", json=d)  # type: ignore[attr-defined]
        return {"changed": diff}

    # ---- custom formats (conditions) ----------------------------------------------------------------
    @staticmethod
    def _spec_out(s: dict) -> dict[str, Any]:
        return {"name": s.get("name") or "", "implementation": s.get("implementation"),
                "implementation_name": s.get("implementationName") or s.get("implementation"), "info_link": s.get("infoLink"),
                "negate": bool(s.get("negate")), "required": bool(s.get("required")), "fields": mask_fields(s.get("fields") or [])}

    async def settings_custom_formats(self, managed: set[int] | None = None) -> dict[str, Any]:
        self._feature("customformats")
        r = await self.soft(cfs=self.get(f"{self.api_prefix}/customformat"),  # type: ignore[attr-defined]
                            schema=self.memoized("schema:customformat", 600, lambda: self.get(f"{self.api_prefix}/customformat/schema")))  # type: ignore[attr-defined]
        if r["cfs"] is None:
            raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load custom formats"])[0])  # type: ignore[attr-defined]
        formats = [{"id": c.get("id"), "name": c.get("name"), "include_when_renaming": bool(c.get("includeCustomFormatWhenRenaming")),
                    "trash_managed": c.get("id") in (managed or set()),
                    "specifications": [self._spec_out(s) for s in c.get("specifications") or []]} for c in r["cfs"]]
        formats.sort(key=lambda c: str(c["name"] or "").lower())
        return {"formats": formats, "schema": [self._spec_out(s) for s in r["schema"] or []]}

    async def settings_custom_format_save(self, cid: int | None, body: dict[str, Any]) -> dict[str, Any]:
        self._feature("customformats")
        p = self.api_prefix
        schema = {s.get("implementation"): s for s in await self.memoized("schema:customformat", 600, lambda: self.get(f"{p}/customformat/schema")) or []}  # type: ignore[attr-defined]
        cur = await self.get(f"{p}/customformat/{cid}") if cid is not None else {"name": "", "includeCustomFormatWhenRenaming": False, "specifications": []}  # type: ignore[attr-defined]
        diff: list[dict] = []
        if "name" in body:
            name = str(body["name"] or "").strip()
            if not name or len(name) > 100:
                raise ConnectorError("config", "Name is required")
            if name != cur.get("name"):
                diff.append({"field": "Name", "from": cur.get("name") or None, "to": name})
                cur["name"] = name
        if not str(cur.get("name") or "").strip():
            raise ConnectorError("config", "Name is required")
        if "include_when_renaming" in body:
            v = body["include_when_renaming"]
            if not isinstance(v, bool):
                raise ConnectorError("config", "Invalid value for 'Include in {Custom Formats} renaming'")
            if v != bool(cur.get("includeCustomFormatWhenRenaming")):
                diff.append({"field": "Include in {Custom Formats} renaming", "from": not v, "to": v})
                cur["includeCustomFormatWhenRenaming"] = v
        if "specifications" in body:
            old_by_name = {s.get("name"): s for s in cur.get("specifications") or []}
            new_specs = []
            for s in body["specifications"] or []:
                impl = s.get("implementation")
                tpl = schema.get(impl)
                if not tpl:
                    raise ConnectorError("config", f"Unknown condition type '{impl}'")
                name = str(s.get("name") or "").strip()
                if not name:
                    raise ConnectorError("config", "Every condition needs a name")
                spec = copy.deepcopy(tpl)
                spec.pop("presets", None)
                spec["name"], spec["negate"], spec["required"] = name, bool(s.get("negate")), bool(s.get("required"))
                old = old_by_name.get(name)
                if old and old.get("implementation") == impl:  # start from the stored values so untouched fields keep them
                    byname = {f.get("name"): f for f in old.get("fields") or []}
                    for f in spec.get("fields") or []:
                        if f.get("name") in byname:
                            f["value"] = copy.deepcopy(byname[f["name"]].get("value"))
                _apply_fields(spec.get("fields") or [], s.get("fields") or {})
                new_specs.append(spec)
            if not new_specs:
                raise ConnectorError("config", "Add at least one condition")
            names = [s["name"] for s in new_specs]
            if len(set(names)) != len(names):
                raise ConnectorError("config", "Condition names must be unique")
            diff += _spec_diff(cur.get("specifications") or [], new_specs)
            cur["specifications"] = new_specs
        elif cid is None:
            raise ConnectorError("config", "Add at least one condition")
        if cid is not None and not diff:
            return {"changed": [], "id": cid, "name": cur.get("name")}
        if cid is None:
            r = await self.request("POST", f"{p}/customformat", json=cur)  # type: ignore[attr-defined]
            return {"changed": diff, "id": r.get("id"), "name": r.get("name") or cur["name"], "created": True}
        await self.request("PUT", f"{p}/customformat/{cid}", json=cur)  # type: ignore[attr-defined]
        return {"changed": diff, "id": cid, "name": cur.get("name")}

    async def settings_custom_format_delete(self, cid: int) -> dict[str, Any]:
        self._feature("customformats")
        cur = await self.get(f"{self.api_prefix}/customformat/{cid}")  # type: ignore[attr-defined]
        await self.request("DELETE", f"{self.api_prefix}/customformat/{cid}", expect_json=False)  # type: ignore[attr-defined]
        return {"name": cur.get("name")}

    # ---- quality profiles + custom format scores ----------------------------------------------
    @staticmethod
    def _profile_out(p: dict) -> dict[str, Any]:
        items = []
        for it in reversed(p.get("items") or []):  # API is lowest-first; show best first
            if it.get("items"):
                items.append({"key": f"g{it.get('id')}", "id": it.get("id"), "name": it.get("name"), "allowed": bool(it.get("allowed")),
                              "qualities": [q.get("quality", {}).get("name") for q in reversed(it["items"])]})
            else:
                q = it.get("quality") or {}
                items.append({"key": f"q{q.get('id')}", "id": q.get("id"), "name": q.get("name"), "allowed": bool(it.get("allowed")), "qualities": []})
        return {"id": p.get("id"), "name": p.get("name"), "upgrade_allowed": bool(p.get("upgradeAllowed")), "cutoff": p.get("cutoff"),
                "min_format_score": p.get("minFormatScore", 0), "cutoff_format_score": p.get("cutoffFormatScore", 0),
                "min_upgrade_format_score": p.get("minUpgradeFormatScore"), "items": items,
                "language": (p.get("language") or {}).get("id") if isinstance(p.get("language"), dict) else None,
                "scores": {str(f.get("format")): f.get("score", 0) for f in p.get("formatItems") or []}}

    async def settings_profiles(self) -> dict[str, Any]:
        self._feature("profiles")
        r = await self.soft(profiles=self.get(f"{self.api_prefix}/qualityprofile"), cfs=self.get(f"{self.api_prefix}/customformat"))  # type: ignore[attr-defined]
        if r["profiles"] is None:
            raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load quality profiles"])[0])  # type: ignore[attr-defined]
        langs: list[dict] = []
        if any(isinstance(p.get("language"), dict) for p in r["profiles"]):
            langs = (await self._ref_options({"uiLanguage"}, CONFIG_REFS)).get("uiLanguage", [])
        return {"profiles": [self._profile_out(p) for p in r["profiles"]], "languages": langs,
                "custom_formats": sorted([{"id": c.get("id"), "name": c.get("name")} for c in r["cfs"] or []], key=lambda c: (c["name"] or "").lower())}

    async def settings_profile_create(self, name: str, copy_from: int) -> dict[str, Any]:
        self._feature("profiles")
        name = (name or "").strip()
        if not name or len(name) > 100:
            raise ConnectorError("config", "Name is required")
        src = await self.get(f"{self.api_prefix}/qualityprofile/{copy_from}")  # type: ignore[attr-defined]
        src = copy.deepcopy(src)
        src.pop("id", None)
        src["name"] = name
        r = await self.request("POST", f"{self.api_prefix}/qualityprofile", json=src)  # type: ignore[attr-defined]
        self._invalidate("qualityprofile")
        return {"id": r.get("id"), "name": r.get("name") or name, "copied_from": src.get("name")}

    async def settings_profile_delete(self, pid: int) -> dict[str, Any]:
        self._feature("profiles")
        cur = await self.get(f"{self.api_prefix}/qualityprofile/{pid}")  # type: ignore[attr-defined]
        await self.request("DELETE", f"{self.api_prefix}/qualityprofile/{pid}", expect_json=False)  # type: ignore[attr-defined]
        self._invalidate("qualityprofile")
        return {"name": cur.get("name")}

    async def settings_profile_save(self, pid: int, body: dict[str, Any]) -> dict[str, Any]:
        self._feature("profiles")
        p = await self.get(f"{self.api_prefix}/qualityprofile/{pid}")  # type: ignore[attr-defined]
        out = self._profile_out(p)
        diff: list[dict] = []
        simple = {"name": "name", "upgrade_allowed": "upgradeAllowed", "min_format_score": "minFormatScore",
                  "cutoff_format_score": "cutoffFormatScore", "min_upgrade_format_score": "minUpgradeFormatScore"}
        labels = {"name": "Name", "upgrade_allowed": "Upgrades allowed", "min_format_score": "Minimum custom format score",
                  "cutoff_format_score": "Upgrade until custom format score", "min_upgrade_format_score": "Minimum score increment",
                  "cutoff": "Upgrade until"}
        for k, api_k in simple.items():
            if k in body and api_k in p:
                nv = coerce(k, p[api_k], body[k])
                if k == "name" and not str(nv or "").strip():
                    raise ConnectorError("config", "Name is required")
                if p[api_k] != nv:
                    diff.append({"field": labels[k], "from": p[api_k], "to": nv})
                    p[api_k] = nv
        if "language" in body and isinstance(p.get("language"), dict):
            lid = body["language"]
            if not isinstance(lid, int) or isinstance(lid, bool):
                raise ConnectorError("config", "Invalid language")
            if lid != p["language"].get("id"):
                names = {o["value"]: o["label"] for o in (await self._ref_options({"uiLanguage"}, CONFIG_REFS)).get("uiLanguage", [])}
                diff.append({"field": "Language", "from": p["language"].get("name"), "to": names.get(lid, f"#{lid}")})
                p["language"] = {"id": lid, "name": names.get(lid, "")}
        by_key = {i["key"]: i for i in out["items"]}
        allowed = body.get("allowed") or {}
        for key, val in allowed.items():
            if key not in by_key or not isinstance(val, bool):
                raise ConnectorError("config", f"Unknown quality '{key}'")
        for it in p.get("items") or []:
            key = f"g{it.get('id')}" if it.get("items") else f"q{(it.get('quality') or {}).get('id')}"
            if key in allowed and bool(it.get("allowed")) != allowed[key]:
                diff.append({"field": f"Quality {by_key[key]['name']}", "from": "Allowed" if it.get("allowed") else "Not allowed",
                             "to": "Allowed" if allowed[key] else "Not allowed"})
                it["allowed"] = allowed[key]
        if "cutoff" in body:
            if body["cutoff"] not in [i["id"] for i in out["items"]]:
                raise ConnectorError("config", "Unknown cutoff quality")
            if body["cutoff"] != p.get("cutoff"):
                name = {i["id"]: i["name"] for i in out["items"]}
                diff.append({"field": labels["cutoff"], "from": name.get(p.get("cutoff")), "to": name.get(body["cutoff"])})
                p["cutoff"] = body["cutoff"]
        allowed_ids = {i["id"] for i in self._profile_out(p)["items"] if i["allowed"]}
        if not allowed_ids:
            raise ConnectorError("config", "Allow at least one quality")
        if p.get("cutoff") not in allowed_ids:
            raise ConnectorError("config", "The 'upgrade until' quality must be allowed")
        scores = body.get("scores") or {}
        names = {str(f.get("format")): f.get("name") for f in p.get("formatItems") or []}
        for fid, sc in scores.items():
            if fid not in names or not isinstance(sc, int) or isinstance(sc, bool) or abs(sc) > 1_000_000:
                raise ConnectorError("config", f"Invalid score for custom format {fid}")
        for f in p.get("formatItems") or []:
            fid = str(f.get("format"))
            if fid in scores and scores[fid] != f.get("score", 0):
                diff.append({"field": f"Score: {f.get('name')}", "from": f.get("score", 0), "to": scores[fid]})
                f["score"] = scores[fid]
        if diff:
            await self.request("PUT", f"{self.api_prefix}/qualityprofile/{pid}", json=p)  # type: ignore[attr-defined]
            self._invalidate("qualityprofile")
        return {"changed": diff, "name": p.get("name")}


def _apply_fields(fields: list[dict], values: dict[str, Any]) -> list[dict]:
    """Write form values into a provider's/condition's field list (in place); return the diff. Secrets keep their stored value."""
    by = {f.get("name"): f for f in fields}
    diff = []
    for name, v in values.items():
        f = by.get(name)
        if f is None:
            raise ConnectorError("config", f"Unknown field '{name}'")
        if is_secret(f):
            if v == SECRET:
                continue  # unchanged: keep the stored secret
            if v != f.get("value"):
                diff.append({"field": f.get("label") or name, "from": "(set)" if f.get("value") else None, "to": "(changed)", "secret": True})
            f["value"] = v
            continue
        nv = coerce_field(name, f.get("value"), v)
        if f.get("value") != nv:
            diff.append({"field": f.get("label") or name, "from": f.get("value"), "to": nv})
            f["value"] = nv
    return diff


def _spec_sig(s: dict) -> tuple:
    return (s.get("implementation"), bool(s.get("negate")), bool(s.get("required")),
            tuple(sorted((str(f.get("name")), repr(f.get("value"))) for f in s.get("fields") or [])))


def _spec_diff(old: list[dict], new: list[dict]) -> list[dict]:
    o = {s.get("name"): s for s in old}
    n = {s.get("name"): s for s in new}
    out: list[dict] = []
    describe: Callable[[dict], str] = lambda s: (  # noqa: E731
        f"{s.get('implementationName') or s.get('implementation')}"
        + (", negated" if s.get("negate") else "") + (", required" if s.get("required") else "")
        + "".join(f" · {f.get('label') or f.get('name')}: {f.get('value')}" for f in s.get("fields") or [] if f.get("value") not in (None, "", [])))
    for name in o.keys() - n.keys():
        out.append({"field": f"Condition: {name}", "from": describe(o[name]), "to": "(removed)"})
    for name in n.keys() - o.keys():
        out.append({"field": f"Condition: {name}", "from": "(new)", "to": describe(n[name])})
    for name in o.keys() & n.keys():
        if _spec_sig(o[name]) != _spec_sig(n[name]):
            out.append({"field": f"Condition: {name}", "from": describe(o[name]), "to": describe(n[name])})
    return sorted(out, key=lambda d: d["field"])
