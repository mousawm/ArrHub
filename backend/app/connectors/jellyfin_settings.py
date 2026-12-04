"""Jellyfin → Dashboard settings: General, Branding, Users, Library display, NFO, Playback, Transcoding and Networking.

Each page is one or more of Jellyfin's configuration documents (GET /System/Configuration[/{name}]). Saving
re-reads the document, changes only the edited keys and posts the whole document back, as the dashboard does.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from .app_settings import AppSettingsMixin, F, flatten, form, lst, opts, section, unflatten_into
from .base import ConnectorError

# area -> [(key prefix, GET path, POST path)]
DOCS: dict[str, list[tuple[str, str, str]]] = {
    "general": [("", "/System/Configuration", "/System/Configuration")],
    "library": [("", "/System/Configuration", "/System/Configuration"), ("metadata", "/System/Configuration/metadata", "/System/Configuration/metadata")],
    "nfo": [("nfo", "/System/Configuration/xbmcmetadata", "/System/Configuration/xbmcmetadata")],
    "playback": [("", "/System/Configuration", "/System/Configuration")],
    "transcoding": [("", "/System/Configuration/encoding", "/System/Configuration/encoding")],
    "network": [("", "/System/Configuration/network", "/System/Configuration/network")],
    "branding": [("", "/Branding/Configuration", "/System/Configuration/branding")],
}
NET = dict(risky=True, restart=True)
HW = opts(("none", "None"), ("amf", "AMD AMF"), ("qsv", "Intel QuickSync (QSV)"), ("nvenc", "Nvidia NVENC"), ("vaapi", "Video Acceleration API (VAAPI)"),
          ("rkmpp", "Rockchip MPP (RKMPP)"), ("videotoolbox", "Apple VideoToolBox"), ("v4l2m2m", "Video4Linux2 (V4L2)"))
LIBRARY_KEYS = ["EnableFolderView", "DisplaySpecialsWithinSeasons", "EnableGroupingIntoCollections", "EnableGroupingMoviesIntoCollections",
                "EnableGroupingShowsIntoCollections", "EnableExternalContentInSuggestions", "LibraryMonitorDelay", "LibraryUpdateDuration",
                "ImageSavingConvention", "SortRemoveCharacters", "SortRemoveWords", "SortReplaceCharacters", "DummyChapterDuration",
                "ChapterImageResolution", "SaveMetadataHidden", "EnableRealtimeMonitor"]
PLAYBACK_KEYS = ["MinResumePct", "MaxResumePct", "MinResumeDurationSeconds", "MinAudiobookResume", "MaxAudiobookResume",
                 "InactiveSessionThreshold", "RemoteClientBitrateLimit"]

FORMS: dict[str, dict[str, Any]] = {
    "general": {"groups": [
        ("Server", [F("ServerName", label="Server name"), F("UICulture", label="Preferred display language"),
                    F("QuickConnectAvailable", label="Enable Quick Connect on this server")]),
        ("Paths", [F("CachePath", "path", "Cache path"), F("MetadataPath", "path", "Metadata path")]),
        ("Metadata", [F("PreferredMetadataLanguage", label="Preferred metadata language"), F("MetadataCountryCode", label="Country/region")]),
        ("Performance", [F("LibraryScanFanoutConcurrency", label="Parallel library scan tasks limit", help="0 = automatic."),
                         F("LibraryMetadataRefreshConcurrency", label="Parallel library metadata refresh limit", help="0 = automatic."),
                         F("ParallelImageEncodingLimit", label="Parallel image encoding limit", help="0 = automatic.")]),
        ("Logging", [F("ActivityLogRetentionDays", label="Activity log retention", unit="days"), F("LogFileRetentionDays", label="Log file retention", unit="days"),
                     F("EnableSlowResponseWarning", label="Warn about slow responses"), F("SlowResponseThresholdMs", label="Slow response threshold", unit="ms"),
                     F("AllowClientLogUpload", label="Allow client log upload")]),
    ], "auto": "Other", "auto_skip": r"^TrickplayOptions\."},
    "library": {"groups": [
        ("Display", [F("EnableFolderView", label="Display a folder view to show plain media folders"),
                     F("DisplaySpecialsWithinSeasons", label="Display specials within seasons they aired in"),
                     F("EnableGroupingIntoCollections", label="Group movies into collections"), F("EnableGroupingMoviesIntoCollections", label="Group movies into collections"),
                     F("EnableGroupingShowsIntoCollections", label="Group shows into collections"),
                     F("EnableExternalContentInSuggestions", label="Enable external content in suggestions"),
                     F("metadata.UseFileCreationTimeForDateAdded", label="Date added: use file creation date instead of scan date")]),
        ("Library scanning", [F("LibraryMonitorDelay", label="Real-time monitoring delay", unit="seconds"),
                              F("LibraryUpdateDuration", label="Library update duration", unit="seconds"), F("EnableRealtimeMonitor", label="Enable real-time monitoring")]),
        ("Metadata and images", [F("ImageSavingConvention", label="Image saving convention", options=opts(("Legacy", "Legacy"), ("Compatible", "Compatible"))),
                                 F("SaveMetadataHidden", label="Save metadata as hidden files"), F("DummyChapterDuration", label="Dummy chapter duration", unit="seconds"),
                                 F("ChapterImageResolution", label="Chapter image resolution")]),
        ("Sorting", [F("SortRemoveCharacters", label="Characters removed when sorting"), F("SortRemoveWords", label="Words removed when sorting"),
                     F("SortReplaceCharacters", label="Characters replaced with spaces when sorting")]),
    ]},
    "nfo": {"groups": [("NFO settings", [F("nfo.UserId", label="Save user watch data to NFO files for"),
                                         F("nfo.ReleaseDateFormat", label="Release date format"),
                                         F("nfo.SaveImagePathsInNfo", label="Save image paths within NFO files"),
                                         F("nfo.EnablePathSubstitution", label="Enable path substitution"),
                                         F("nfo.EnableExtraThumbsDuplication", label="Copy extrafanart to extrathumbs")])]},
    "playback": {"groups": [
        ("Resume", [F("MinResumePct", label="Minimum resume percentage", unit="%"), F("MaxResumePct", label="Maximum resume percentage", unit="%"),
                    F("MinResumeDurationSeconds", label="Minimum resume duration", unit="seconds"),
                    F("MinAudiobookResume", label="Minimum audiobook resume", unit="minutes"), F("MaxAudiobookResume", label="Maximum audiobook remaining", unit="minutes")]),
        ("Streaming", [F("RemoteClientBitrateLimit", label="Internet streaming bitrate limit", unit="bits/s, 0 = no limit"),
                       F("InactiveSessionThreshold", label="Inactive session threshold", unit="minutes")]),
    ], "auto": "Trickplay", "auto_match": r"^TrickplayOptions\."},
    "transcoding": {"groups": [
        ("Hardware acceleration", [F("HardwareAccelerationType", label="Hardware acceleration", options=HW), F("VaapiDevice", "path", "VA-API device"),
                                   F("QsvDevice", label="QSV device"), F("EnableHardwareEncoding", label="Enable hardware encoding"),
                                   F("HardwareDecodingCodecs", label="Enable hardware decoding for"),
                                   F("EnableDecodingColorDepth10Hevc", label="10-bit HEVC decoding"), F("EnableDecodingColorDepth10Vp9", label="10-bit VP9 decoding"),
                                   F("EnableDecodingColorDepth10HevcRext", label="HEVC RExt 8/10-bit decoding"),
                                   F("EnableDecodingColorDepth12HevcRext", label="HEVC RExt 12-bit decoding"),
                                   F("PreferSystemNativeHwDecoder", label="Prefer OS native DXVA or VA-API decoders"),
                                   F("EnableEnhancedNvdecDecoder", label="Enable enhanced NVDEC decoder"),
                                   F("EnableIntelLowPowerH264HwEncoder", label="Intel low-power H.264 encoder"),
                                   F("EnableIntelLowPowerHevcHwEncoder", label="Intel low-power HEVC encoder"),
                                   F("AllowHevcEncoding", label="Allow encoding in HEVC format"), F("AllowAv1Encoding", label="Allow encoding in AV1 format")]),
        ("Tone mapping", [F("EnableTonemapping", label="Enable tone mapping"), F("EnableVppTonemapping", label="Enable VPP tone mapping"),
                          F("EnableVideoToolboxTonemapping", label="Enable VideoToolbox tone mapping"), F("TonemappingAlgorithm", label="Algorithm"),
                          F("TonemappingMode", label="Mode"), F("TonemappingRange", label="Range"), F("TonemappingDesat", label="Desaturation"),
                          F("TonemappingPeak", label="Peak"), F("TonemappingParam", label="Parameter"),
                          F("VppTonemappingBrightness", label="VPP brightness gain"), F("VppTonemappingContrast", label="VPP contrast gain")]),
        ("Encoding", [F("EncodingThreadCount", label="Encoding thread count", help="-1 = automatic, 0 = maximum."), F("TranscodingTempPath", "path", "Transcode path"),
                      F("EncoderPreset", label="Encoding preset"), F("H264Crf", label="H.264 encoding CRF"), F("H265Crf", label="H.265 encoding CRF"),
                      F("DeinterlaceMethod", label="Deinterlacing method"), F("DeinterlaceDoubleRate", label="Double the frame rate when deinterlacing"),
                      F("EnableAudioVbr", label="Enable VBR audio encoding"), F("DownMixAudioBoost", label="Audio boost when downmixing"),
                      F("DownMixStereoAlgorithm", label="Stereo downmix algorithm"), F("MaxMuxingQueueSize", label="Max muxing queue size")]),
        ("Throttling and segments", [F("EnableThrottling", label="Throttle transcodes"), F("ThrottleDelaySeconds", label="Throttle after", unit="seconds"),
                                     F("EnableSegmentDeletion", label="Delete segments"), F("SegmentKeepSeconds", label="Time to keep segments", unit="seconds")]),
        ("Subtitles and fonts", [F("EnableSubtitleExtraction", label="Allow subtitle extraction on the fly"), F("EnableFallbackFont", label="Enable fallback fonts"),
                                 F("FallbackFontPath", "path", "Fallback font folder")]),
    ], "auto": "Other"},
    "network": {"groups": [
        ("Server address", [F("LocalNetworkAddresses", label="Bind to local network address", **NET), F("BaseUrl", label="Base URL", **NET),
                            F("EnableHttps", label="Enable HTTPS", **NET), F("RequireHttps", label="Require HTTPS", **NET),
                            F("CertificatePath", "path", "Custom SSL certificate path", restart=True), F("CertificatePassword", label="Certificate password", secret=True, restart=True)]),
        ("Ports", [F("InternalHttpPort", label="Local HTTP port number", min=1, max=65535, **NET), F("InternalHttpsPort", label="Local HTTPS port number", min=1, max=65535, **NET),
                   F("PublicHttpPort", label="Public HTTP port number"), F("PublicHttpsPort", label="Public HTTPS port number")]),
        ("LAN networks", [F("LocalNetworkSubnets", label="LAN networks", help="Subnets considered on the local network, e.g. 192.168.1.0/24.", restart=True),
                          F("KnownProxies", label="Known proxies", help="Reverse proxies whose forwarded headers are trusted.", restart=True),
                          F("EnableIPv4", label="Enable IPv4", **NET), F("EnableIPv6", label="Enable IPv6", **NET), F("AutoDiscovery", label="Allow auto discovery"),
                          F("EnableUPnP", label="Enable automatic port mapping"), F("IgnoreVirtualInterfaces", label="Ignore virtual interfaces"),
                          F("VirtualInterfaceNames", label="Virtual interface names")]),
        ("Remote access", [F("EnableRemoteAccess", label="Allow remote connections to this server", risky=True),
                           F("RemoteIPFilter", label="Remote IP address filter"), F("IsRemoteIPFilterBlacklist", label="Remote IP filter is a blocklist"),
                           F("EnablePublishedServerUriByRequest", label="Published server URI by request"),
                           F("PublishedServerUriBySubnet", label="Published server URIs", help="One per line: subnet=URI.")]),
    ], "auto": "Other"},
    "branding": {"groups": [("", [F("LoginDisclaimer", "long", "Login disclaimer"), F("CustomCss", "long", "Custom CSS code"),
                                  F("SplashscreenEnabled", label="Enable the splash screen")])]},
}
FORMS["general"]["hide"] = r"^(" + "|".join(LIBRARY_KEYS + PLAYBACK_KEYS) + r")$"

POLICY = [F("IsAdministrator", "bool", "Allow this user to manage the server"), F("IsDisabled", "bool", "Disable this user"),
          F("IsHidden", "bool", "Hide this user from login screens"), F("EnableRemoteAccess", "bool", "Allow remote connections"),
          F("EnableAllFolders", "bool", "Access to all libraries", help="Turning this off keeps the libraries already picked for the user; pick them in Jellyfin."),
          F("EnableMediaPlayback", "bool", "Allow media playback"), F("EnableAudioPlaybackTranscoding", "bool", "Allow audio playback that requires transcoding"),
          F("EnableVideoPlaybackTranscoding", "bool", "Allow video playback that requires transcoding"),
          F("EnablePlaybackRemuxing", "bool", "Allow playback that requires conversion without re-encoding"),
          F("ForceRemoteSourceTranscoding", "bool", "Force transcoding of remote media sources such as Live TV"),
          F("EnableContentDownloading", "bool", "Allow media downloading"), F("EnableContentDeletion", "bool", "Allow media deletion from all libraries"),
          F("EnableLiveTvAccess", "bool", "Allow Live TV access"), F("EnableLiveTvManagement", "bool", "Allow Live TV recording management"),
          F("EnableRemoteControlOfOtherUsers", "bool", "Allow remote control of other users"), F("EnableSharedDeviceControl", "bool", "Allow remote control of shared devices"),
          F("EnablePublicSharing", "bool", "Allow public sharing"), F("EnableCollectionManagement", "bool", "Allow this user to manage collections"),
          F("EnableSubtitleManagement", "bool", "Allow this user to edit subtitles"), F("EnableLyricManagement", "bool", "Allow this user to edit lyrics"),
          F("EnableUserPreferenceAccess", "bool", "Allow this user to change their own preferences"),
          F("SyncPlayAccess", "select", "SyncPlay access", options=opts(("CreateAndJoinGroups", "Create and join groups"), ("JoinGroups", "Join groups"), ("None", "No access"))),
          F("RemoteClientBitrateLimit", "int", "Internet streaming bitrate limit", unit="bits/s, 0 = no limit"),
          F("LoginAttemptsBeforeLockout", "int", "Failed login tries before lockout", help="0 = default, -1 = never lock out."),
          F("MaxActiveSessions", "int", "Maximum simultaneous sessions", help="0 = no limit.")]
POLICY_KEYS = {f["key"] for f in POLICY}

SECTIONS = [
    section("general", "General", "Server", form("general", "General", "Server name, language, paths, performance and logging.", restart=True)),
    section("branding", "Branding", "Server", form("branding", "Branding", "The login disclaimer, custom CSS and splash screen.")),
    section("users", "Users", "Server", lst("users", "Users", "Accounts that can sign in to Jellyfin and what they're allowed to do. Library access and parental controls stay in Jellyfin.")),
    section("library", "Display & library", "Libraries", form("library", "Display and library", "How libraries are shown, scanned and sorted. Each library's own options are set in Jellyfin.")),
    section("nfo", "NFO settings", "Libraries", form("nfo", "NFO settings", "How Jellyfin writes Kodi-style NFO metadata files.")),
    section("playback", "Resume & streaming", "Playback", form("playback", "Resume and streaming", "When playback resumes, internet bitrate limits and trickplay previews.")),
    section("transcoding", "Transcoding", "Playback", form("transcoding", "Transcoding", "Hardware acceleration, tone mapping and encoder settings. The FFmpeg path can only be set on the server.")),
    section("network", "Networking", "Advanced", form("network", "Networking", "Ports, HTTPS, LAN networks and remote access. Jellyfin applies most of these after a restart.", restart=True)),
]
LISTS = {
    "users": {
        "one": "user",
        "fields": [F("Name", "text", "Name", fixed=True), F("Password", "secret", "Password", help="Leave empty to keep the current password."), *POLICY],
        "defaults": {"Name": "", "Password": "", "IsAdministrator": False, "IsDisabled": False, "EnableRemoteAccess": True, "EnableAllFolders": True,
                     "EnableMediaPlayback": True},
        "required": ["Name"],
        "title": lambda r: r["Name"],
        "subtitle": lambda r: " · ".join(x for x in ["Administrator" if r.get("IsAdministrator") else "User", "disabled" if r.get("IsDisabled") else "",
                                                       "hidden" if r.get("IsHidden") else "", "no password" if not r.get("Password") else ""] if x),
        "protected": lambda r: r.get("_last_admin"),
    },
}


class JellyfinSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS
    SETTINGS_LISTS = LISTS
    RESTARTABLE = True
    HIDDEN_KEYS = re.compile(r"^(IsStartupWizardCompleted|PreviousVersion|PreviousVersionStr|EncoderAppPath|EncoderAppPathDisplay|"
                             r"CodecsUsed|EnableNormalizedItemByNameIds|IsPortAuthorized|EnableCaseSensitiveItemIds|DisableLiveTvChannelUserDataName|"
                             r"SkipDeserializationForBasicTypes|RemoveOldPlugins|PluginRepositories|CorsHosts|EnableLegacyAuthorization)$")
    SECRET_KEYS = re.compile(r"(Password|ApiKey|Token|Secret)$")

    async def _form_load(self, area: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        self._docs: dict[str, Any] = {}
        for prefix, get, _ in DOCS[area]:
            doc = await self.get(get)  # type: ignore[attr-defined]
            if not isinstance(doc, dict):
                raise ConnectorError("bad_response", f"Jellyfin didn't return {get}")
            self._docs[prefix] = doc
            out.update(flatten(doc, f"{prefix}." if prefix else ""))
        return out

    async def _form_options(self, area: str, data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        if area == "nfo":
            users = await self.soft(users=self.get("/Users"))  # type: ignore[attr-defined]
            return {"nfo.UserId": [{"value": "", "label": "Nobody"}, *[{"value": u.get("Id"), "label": u.get("Name")} for u in users["users"] or []]]}
        if area == "transcoding" and isinstance(data.get("HardwareDecodingCodecs"), list):
            codecs = ["h264", "hevc", "mpeg2video", "mpeg4", "vc1", "vp8", "vp9", "av1"]
            return {"HardwareDecodingCodecs": [{"value": c, "label": c.upper()} for c in dict.fromkeys([*codecs, *data["HardwareDecodingCodecs"]])]}
        return {}

    def _build(self, spec: dict[str, Any], key: str, value: Any, group: str | None, dyn: dict[str, list[dict]]) -> dict[str, Any] | None:
        if key == "HardwareDecodingCodecs":
            spec = {**spec, "type": "multi"}
        if key == "nfo.UserId" and value is None:
            value = ""
        return super()._build(spec, key, value, group, dyn)

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        for prefix, _, post in DOCS[area]:
            mine = {k[len(prefix) + 1:] if prefix else k: v for k, v in changes.items()
                    if (k.startswith(f"{prefix}.") if prefix else not any(k.startswith(f"{p}.") for p, _, _ in DOCS[area] if p))}
            if not mine:
                continue
            doc = copy.deepcopy(self._docs[prefix])
            for k, v in mine.items():
                unflatten_into(doc, k, None if (k == "UserId" and v == "") else v)
            await self.request("POST", post, json=doc, expect_json=False)  # type: ignore[attr-defined]

    async def _restart(self) -> None:
        await self.request("POST", "/System/Restart", expect_json=False)  # type: ignore[attr-defined]

    # ---- users -----------------------------------------------------------------------------------
    async def _list_load(self, res: str) -> list[dict[str, Any]]:
        users = await self.get("/Users")  # type: ignore[attr-defined]
        rows = []
        for u in users or []:
            pol = u.get("Policy") or {}
            row = {"id": u.get("Id"), "Name": u.get("Name"), "Password": "********" if u.get("HasPassword") else ""}
            row.update({k: pol[k] for k in POLICY_KEYS if k in pol})
            rows.append(row)
        admins = [r for r in rows if r.get("IsAdministrator") and not r.get("IsDisabled")]
        for r in rows:
            r["_last_admin"] = len(admins) == 1 and admins[0] is r
        return rows

    async def _list_create(self, res: str, values: dict[str, Any]) -> Any:
        name = str(values.get("Name") or "").strip()
        if not name or len(name) > 100:
            raise ConnectorError("config", "Give the user a name")
        user = await self.request("POST", "/Users/New", json={"Name": name, "Password": values.get("Password") or ""})  # type: ignore[attr-defined]
        uid = (user or {}).get("Id") if isinstance(user, dict) else None
        if uid:
            pol = {k: v for k, v in values.items() if k in POLICY_KEYS}
            if pol:
                await self._set_policy(uid, pol)
        return uid

    async def _set_policy(self, uid: str, changes: dict[str, Any]) -> None:
        user = await self.get(f"/Users/{uid}")  # type: ignore[attr-defined]
        policy = copy.deepcopy((user or {}).get("Policy") or {})
        policy.update(changes)
        await self.request("POST", f"/Users/{uid}/Policy", json=policy, expect_json=False)  # type: ignore[attr-defined]

    async def _list_update(self, res: str, rid: str, row: dict[str, Any], changes: dict[str, Any]) -> None:
        if row.get("_last_admin") and (changes.get("IsAdministrator") is False or changes.get("IsDisabled") is True):
            raise ConnectorError("config", "This is the only enabled administrator. Make someone else an administrator first.")
        pol = {k: v for k, v in changes.items() if k in POLICY_KEYS}
        if pol:
            await self._set_policy(rid, pol)
        if changes.get("Password"):
            await self.request("POST", f"/Users/{rid}/Password", json={"NewPw": changes["Password"], "ResetPassword": False}, expect_json=False)  # type: ignore[attr-defined]

    async def _list_delete(self, res: str, rid: str, row: dict[str, Any]) -> None:
        await self.request("DELETE", f"/Users/{rid}", expect_json=False)  # type: ignore[attr-defined]
