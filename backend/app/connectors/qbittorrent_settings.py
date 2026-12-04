"""qBittorrent → Settings: every page of Tools → Options, plus categories and tags (WebUI API v2)."""
from __future__ import annotations

import json
import re
from typing import Any

from .app_settings import AppSettingsMixin, F, form, lst, opts, section
from .base import ConnectorError

BPS = "bytes/s, 0 = no limit"
PROXY_STR = opts(("None", "None"), ("HTTP", "HTTP"), ("SOCKS5", "SOCKS5"), ("SOCKS4", "SOCKS4"))
PROXY_INT = opts((-1, "None"), (1, "HTTP"), (2, "SOCKS5"), (3, "HTTP with authentication"), (4, "SOCKS5 with authentication"), (5, "SOCKS4"))


def _proxy_opts(v: Any) -> list[dict]:
    return PROXY_STR if isinstance(v, str) else PROXY_INT


RISKY = dict(risky=True)
FORMS: dict[str, dict[str, Any]] = {
    "downloads": {"groups": [
        ("When adding a torrent", [
            F("torrent_content_layout", label="Torrent content layout", options=opts(("Original", "Original"), ("Subfolder", "Create subfolder"), ("NoSubfolder", "Don't create subfolder"))),
            F("add_to_top_of_queue", label="Add to top of queue"), F("add_stopped_enabled", label="Don't start the download automatically"),
            F("start_paused_enabled", label="Don't start the download automatically"),
            F("torrent_stop_condition", label="Torrent stop condition", options=opts(("None", "None"), ("MetadataReceived", "Metadata received"), ("FilesChecked", "Files checked"))),
            F("merge_trackers", label="Merge trackers to existing torrent"),
            F("auto_delete_mode", label="Delete .torrent files afterwards", options=opts((0, "Never"), (1, "If added"), (2, "Always"))),
            F("preallocate_all", label="Pre-allocate disk space for all files"), F("incomplete_files_ext", label="Append .!qB extension to incomplete files"),
            F("use_unwanted_folder", label="Keep unselected files in \".unwanted\" folder"),
        ]),
        ("Saving management", [
            F("auto_tmm_enabled", label="Default torrent management mode: automatic"),
            F("torrent_changed_tmm_enabled", label="Relocate torrent when its category changes"),
            F("save_path_changed_tmm_enabled", label="Relocate affected torrents when the default save path changes"),
            F("category_changed_tmm_enabled", label="Relocate affected torrents when their category's save path changes"),
            F("use_subcategories", label="Use subcategories"), F("use_category_paths_in_manual_mode", label="Use category paths in manual mode"),
            F("save_path", "path", "Default save path"), F("temp_path_enabled", label="Keep incomplete torrents elsewhere"),
            F("temp_path", "path", "Incomplete torrents folder"), F("export_dir", "path", "Copy .torrent files to"),
            F("export_dir_fin", "path", "Copy .torrent files for finished downloads to"),
        ]),
        ("Excluded file names", [F("excluded_file_names_enabled", label="Exclude file names"), F("excluded_file_names", "long", "Excluded file names", help="One pattern per line.")]),
        ("Email notification on download completion", [
            F("mail_notification_enabled", label="Send an email when a download finishes"), F("mail_notification_sender", label="From"),
            F("mail_notification_email", label="To"), F("mail_notification_smtp", label="SMTP server"),
            F("mail_notification_ssl_enabled", label="Server requires a secure connection (SSL)"),
            F("mail_notification_auth_enabled", label="Authentication"), F("mail_notification_username", label="Username"),
            F("mail_notification_password", label="Password", secret=True),
        ]),
        ("Run external program", [
            F("autorun_on_torrent_added_enabled", label="Run on torrent added"), F("autorun_on_torrent_added_program", "format", "Program (torrent added)"),
            F("autorun_enabled", label="Run on torrent finished"), F("autorun_program", "format", "Program (torrent finished)"),
        ]),
    ]},
    "connection": {"groups": [
        ("Listening port", [
            F("bittorrent_protocol", label="Peer connection protocol", options=opts((0, "TCP and μTP"), (1, "TCP"), (2, "μTP"))),
            F("listen_port", label="Port used for incoming connections", min=0, max=65535), F("upnp", label="Use UPnP / NAT-PMP port forwarding"),
            F("random_port", label="Use a random port on each start"),
        ]),
        ("Connection limits", [
            F("max_connec", label="Global maximum number of connections", help="-1 = no limit"),
            F("max_connec_per_torrent", label="Maximum connections per torrent", help="-1 = no limit"),
            F("max_uploads", label="Global maximum upload slots", help="-1 = no limit"),
            F("max_uploads_per_torrent", label="Maximum upload slots per torrent", help="-1 = no limit"),
        ]),
        ("Proxy server", [
            F("proxy_type", label="Type", options_fn=_proxy_opts), F("proxy_ip", label="Host"), F("proxy_port", label="Port", min=0, max=65535),
            F("proxy_auth_enabled", label="Authentication"), F("proxy_username", label="Username"), F("proxy_password", label="Password", secret=True),
            F("proxy_hostname_lookup", label="Perform hostname lookup via proxy"), F("proxy_bittorrent", label="Use proxy for BitTorrent purposes"),
            F("proxy_peer_connections", label="Use proxy for peer connections"), F("proxy_rss", label="Use proxy for RSS purposes"),
            F("proxy_misc", label="Use proxy for general purposes"), F("proxy_torrents_only", label="Use proxy only for torrents"),
        ]),
        ("IP filtering", [
            F("ip_filter_enabled", label="IP filtering"), F("ip_filter_path", "path", "Filter path (.dat, .p2p, .p2b)"),
            F("ip_filter_trackers", label="Apply to trackers"), F("banned_IPs", "long", "Manually banned IP addresses", help="One per line."),
        ]),
    ]},
    "speed": {"groups": [
        ("Global rate limits", [F("dl_limit", label="Download", unit=BPS), F("up_limit", label="Upload", unit=BPS)]),
        ("Alternative rate limits", [
            F("alt_dl_limit", label="Download", unit=BPS), F("alt_up_limit", label="Upload", unit=BPS),
            F("scheduler_enabled", label="Schedule the use of alternative rate limits"),
            F("schedule_from_hour", label="From (hour)", min=0, max=23), F("schedule_from_min", label="From (minute)", min=0, max=59),
            F("schedule_to_hour", label="To (hour)", min=0, max=23), F("schedule_to_min", label="To (minute)", min=0, max=59),
            F("scheduler_days", label="When", options=opts((0, "Every day"), (1, "Weekdays"), (2, "Weekends"), (3, "Monday"), (4, "Tuesday"),
                                                         (5, "Wednesday"), (6, "Thursday"), (7, "Friday"), (8, "Saturday"), (9, "Sunday"))),
        ]),
        ("Rate limits settings", [
            F("limit_utp_rate", label="Apply rate limit to μTP protocol"), F("limit_tcp_overhead", label="Apply rate limit to transport overhead"),
            F("limit_lan_peers", label="Apply rate limit to peers on LAN"),
        ]),
    ]},
    "bittorrent": {"groups": [
        ("Privacy", [
            F("dht", label="Enable DHT (decentralized network) to find more peers"), F("pex", label="Enable Peer Exchange (PeX) to find more peers"),
            F("lsd", label="Enable Local Peer Discovery to find more peers"),
            F("encryption", label="Encryption mode", options=opts((0, "Allow encryption"), (1, "Require encryption"), (2, "Disable encryption"))),
            F("anonymous_mode", label="Enable anonymous mode"),
        ]),
        ("Torrent queueing", [
            F("max_active_checking_torrents", label="Max active checking torrents"), F("queueing_enabled", label="Torrent queueing"),
            F("max_active_downloads", label="Maximum active downloads"), F("max_active_uploads", label="Maximum active uploads"),
            F("max_active_torrents", label="Maximum active torrents"), F("dont_count_slow_torrents", label="Do not count slow torrents in these limits"),
            F("slow_torrent_dl_rate_threshold", label="Download rate threshold", unit="KiB/s"),
            F("slow_torrent_ul_rate_threshold", label="Upload rate threshold", unit="KiB/s"),
            F("slow_torrent_inactive_timer", label="Torrent inactivity timer", unit="seconds"),
        ]),
        ("Seeding limits", [
            F("max_ratio_enabled", label="When ratio reaches"), F("max_ratio", "float", "Ratio"),
            F("max_seeding_time_enabled", label="When total seeding time reaches"), F("max_seeding_time", label="Seeding time", unit="minutes"),
            F("max_inactive_seeding_time_enabled", label="When inactive seeding time reaches"),
            F("max_inactive_seeding_time", label="Inactive seeding time", unit="minutes"),
            F("max_ratio_act", label="Then", options=opts((0, "Stop torrent"), (1, "Remove torrent"), (3, "Remove torrent and its files"), (2, "Enable super seeding"))),
        ]),
        ("Trackers", [F("add_trackers_enabled", label="Automatically add these trackers to new downloads"),
                      F("add_trackers", "long", "Trackers", help="One tracker URL per line."),
                      F("add_trackers_from_url_enabled", label="Automatically add trackers from URL"), F("add_trackers_url", label="Trackers URL")]),
    ]},
    "rss": {"groups": [
        ("RSS reader", [F("rss_processing_enabled", label="Enable fetching RSS feeds"), F("rss_refresh_interval", label="Feeds refresh interval", unit="minutes"),
                        F("rss_fetch_delay", label="Same host request delay", unit="seconds"),
                        F("rss_max_articles_per_feed", label="Maximum number of articles per feed")]),
        ("RSS torrent auto downloader", [F("rss_auto_downloading_enabled", label="Enable auto downloading of RSS torrents")]),
        ("RSS smart episode filter", [F("rss_download_repack_proper_episodes", label="Download REPACK/PROPER episodes"),
                                      F("rss_smart_episode_filters", "long", "Filters", help="One regular expression per line.")]),
    ]},
    "webui": {"groups": [
        ("Language", [F("locale", label="User interface language")]),
        ("Web user interface", [
            F("web_ui_address", label="IP address", **RISKY), F("web_ui_port", label="Port", min=1, max=65535, **RISKY),
            F("web_ui_upnp", label="Use UPnP / NAT-PMP to forward the port from my router"),
            F("use_https", label="Use HTTPS instead of HTTP", **RISKY), F("web_ui_https_cert_path", "path", "Certificate"),
            F("web_ui_https_key_path", "path", "Key"),
        ]),
        ("Authentication", [
            F("bypass_local_auth", label="Bypass authentication for clients on localhost", **RISKY),
            F("bypass_auth_subnet_whitelist_enabled", label="Bypass authentication for clients in whitelisted IP subnets", **RISKY),
            F("bypass_auth_subnet_whitelist", "long", "Whitelisted IP subnets", help="One subnet per line, e.g. 192.168.0.0/24.", **RISKY),
            F("web_ui_max_auth_fail_count", label="Ban client after consecutive failures"),
            F("web_ui_ban_duration", label="Ban for", unit="seconds"), F("web_ui_session_timeout", label="Session timeout", unit="seconds"),
        ]),
        ("Alternative web UI", [F("alternative_webui_enabled", label="Use alternative web UI", **RISKY), F("alternative_webui_path", "path", "Files location")]),
        ("Security", [
            F("web_ui_clickjacking_protection_enabled", label="Enable clickjacking protection"),
            F("web_ui_csrf_protection_enabled", label="Enable cross-site request forgery (CSRF) protection", **RISKY),
            F("web_ui_secure_cookie_enabled", label="Enable cookie Secure flag (requires HTTPS)"),
            F("web_ui_host_header_validation_enabled", label="Enable host header validation", **RISKY),
            F("web_ui_domain_list", label="Server domains", help="Separate with ';'. Use * as a wildcard.", **RISKY),
            F("web_ui_use_custom_http_headers_enabled", label="Add custom HTTP headers"), F("web_ui_custom_http_headers", "long", "Custom HTTP headers"),
            F("web_ui_reverse_proxy_enabled", label="Enable reverse proxy support", **RISKY),
            F("web_ui_reverse_proxies_list", label="Trusted proxies list", **RISKY),
        ]),
        ("Dynamic DNS", [
            F("dyndns_enabled", label="Update my dynamic domain name"), F("dyndns_service", label="Service", options=opts((0, "DynDNS"), (1, "NO-IP"))),
            F("dyndns_domain", label="Domain name"), F("dyndns_username", label="Username"), F("dyndns_password", label="Password", secret=True),
        ]),
    ]},
    # everything qBittorrent returns that isn't on another page (Tools → Options → Advanced and newer additions)
    "advanced": {"groups": [
        ("qBittorrent", [F("resume_data_storage_type", label="Resume data storage type (restart required)", options=opts(("Legacy", "Fastresume files"), ("SQLite", "SQLite database (experimental)"))),
                         F("memory_working_set_limit", label="Physical memory (RAM) usage limit", unit="MiB"),
                         F("save_resume_data_interval", label="Save resume data interval", unit="minutes"),
                         F("refresh_interval", label="Refresh interval", unit="ms"), F("reannounce_when_address_changed", label="Reannounce to all trackers when IP or port changed")]),
        ("libtorrent", [F("upload_slots_behavior", label="Upload slots behavior", options=opts((0, "Fixed slots"), (1, "Upload rate based"))),
                        F("upload_choking_algorithm", label="Upload choking algorithm", options=opts((0, "Round-robin"), (1, "Fastest upload"), (2, "Anti-leech"))),
                        F("utp_tcp_mixed_mode", label="μTP-TCP mixed mode algorithm", options=opts((0, "Prefer TCP"), (1, "Peer proportional (throttles TCP)")))]),
    ], "auto": "Other", "auto_skip": r"^(scan_dirs|web_ui_password|web_ui_api_key|api_key)$"},
}
# keys that belong to a named page (so "advanced" only collects the rest)
_PLACED = {(e if isinstance(e, str) else e["key"]) for a, fm in FORMS.items() if a != "advanced" for _, es in fm["groups"] for e in es}
FORMS["advanced"]["hide"] = "^(" + "|".join(sorted(_PLACED)) + ")$"

SECTIONS = [
    section("downloads", "Downloads", "Options", form("downloads", "Downloads", "Where torrents are saved, what happens when one is added, and notifications when it finishes.")),
    section("connection", "Connection", "Options", form("connection", "Connection", "Listening port, connection limits, proxy and IP filtering.")),
    section("speed", "Speed", "Options", form("speed", "Speed", "Global and alternative rate limits, and when the alternative limits apply. Limits are in bytes per second; 0 means no limit.")),
    section("bittorrent", "BitTorrent", "Options", form("bittorrent", "BitTorrent", "Privacy, queueing and seeding limits.")),
    section("rss", "RSS", "Options", form("rss", "RSS", "RSS feed fetching and the automatic downloader. Feeds and rules themselves are managed in qBittorrent.")),
    section("webui", "Web UI", "Options", form("webui", "Web UI", "Address, authentication and security of qBittorrent's web interface. The username and password ArrHub logs in with aren't shown here.")),
    section("advanced", "Advanced", "Options", form("advanced", "Advanced", "Low-level qBittorrent and libtorrent settings. Change these only if you know you need to.")),
    section("categories", "Categories", "Organise",
            lst("categories", "Categories", "Categories group torrents and give them their own save path. Sonarr and Radarr usually use one each (for example tv-sonarr and radarr).")),
    section("tags", "Tags", "Organise", lst("tags", "Tags", "Free-form labels for torrents.")),
]

LISTS: dict[str, dict[str, Any]] = {
    "categories": {
        "one": "category", "fields": [F("name", "text", "Name", fixed=True), F("savePath", "path", "Save path", help="Empty uses the default save path (plus the category name in automatic mode)."),
                                      F("download_path", "path", "Incomplete torrents folder", help="Optional; qBittorrent 4.4 and later.")],
        "defaults": {"name": "", "savePath": ""}, "required": ["name"],
        "title": lambda r: r["name"], "subtitle": lambda r: r.get("savePath") or "Default save path",
    },
    "tags": {"one": "tag", "fields": [F("name", "text", "Name", fixed=True)], "defaults": {"name": ""}, "required": ["name"], "can_edit": False,
             "title": lambda r: r["name"], "subtitle": None},
}


class QBittorrentSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS
    SETTINGS_LISTS = LISTS
    # ArrHub logs in with the Web UI username/password: neither is editable here
    HIDDEN_KEYS = re.compile(r"^(web_ui_username|web_ui_password|web_ui_api_key|api_key|scan_dirs)$")

    async def _form_load(self, area: str) -> dict[str, Any]:
        await self._session()  # type: ignore[attr-defined]
        data = await self.get("/api/v2/app/preferences")  # type: ignore[attr-defined]
        if not isinstance(data, dict):
            raise ConnectorError("bad_response", "qBittorrent didn't return its preferences")
        return data

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        await self.request("POST", "/api/v2/app/setPreferences", expect_json=False, data={"json": json.dumps(changes)})  # type: ignore[attr-defined]

    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        await self._session()  # type: ignore[attr-defined]
        if res == "categories":
            data = await self.get("/api/v2/torrents/categories")  # type: ignore[attr-defined]
            rows = []
            for name, c in sorted((data or {}).items()):
                c = c if isinstance(c, dict) else {}
                row = {"id": name, "name": name, "savePath": c.get("savePath") or ""}
                if "download_path" in c:
                    row["download_path"] = c.get("download_path") or ""
                rows.append(row)
            return rows
        data = await self.get("/api/v2/torrents/tags")  # type: ignore[attr-defined]
        return [{"id": t, "name": t} for t in sorted(data or []) if isinstance(t, str)]

    @staticmethod
    def _name(v: Any, what: str) -> str:
        name = str(v or "").strip()
        if not name or len(name) > 200 or any(c in name for c in "\\\n\r\t") or (what == "tag" and "," in name):
            raise ConnectorError("config", f"That isn't a valid {what} name")
        return name

    async def _list_create(self, res: str, values: dict[str, Any]) -> Any:
        if res == "categories":
            name = self._name(values.get("name"), "category")
            data = {"category": name, "savePath": values.get("savePath") or ""}
            if values.get("download_path"):
                data["downloadPathEnabled"], data["downloadPath"] = "true", values["download_path"]
            await self.request("POST", "/api/v2/torrents/createCategory", expect_json=False, data=data)  # type: ignore[attr-defined]
            return name
        name = self._name(values.get("name"), "tag")
        await self.request("POST", "/api/v2/torrents/createTags", expect_json=False, data={"tags": name})  # type: ignore[attr-defined]
        return name

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        cur = {**row, **changes}
        data = {"category": rid, "savePath": cur.get("savePath") or ""}
        if "download_path" in cur:
            data["downloadPathEnabled"] = "true" if cur.get("download_path") else "false"
            data["downloadPath"] = cur.get("download_path") or ""
        await self.request("POST", "/api/v2/torrents/editCategory", expect_json=False, data=data)  # type: ignore[attr-defined]

    async def _list_delete(self, res: str, rid: str, row: dict[str, Any]) -> None:
        if res == "categories":
            await self.request("POST", "/api/v2/torrents/removeCategories", expect_json=False, data={"categories": rid})  # type: ignore[attr-defined]
        else:
            await self.request("POST", "/api/v2/torrents/deleteTags", expect_json=False, data={"tags": rid})  # type: ignore[attr-defined]
