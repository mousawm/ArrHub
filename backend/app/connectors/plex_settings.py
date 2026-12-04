"""Plex Media Server → Settings: every server preference Plex exposes (GET /:/prefs), grouped the way Plex groups them.

Plex describes each preference itself (label, summary, type, choices, group, advanced), so the pages follow
whatever the running server offers. Hidden preferences and anything holding a token are left out.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode

from .app_settings import AppSettingsMixin, form, section
from .base import ConnectorError

GROUPS = {"general": "general", "library": "library", "network": "network", "transcoder": "transcoder", "dlna": "dlna",
          "butler": "butler", "extras": "extras", "channels": "extras"}
# Plex settings ArrHub's connection depends on
RISKY = {"secureConnections", "ManualPortMappingPort", "ManualPortMappingMode", "customConnections", "allowedNetworks", "LanNetworksBandwidth",
         "TreatWanIpAsLocal", "EnableIPv6", "PreferredNetworkInterface", "enableHttpPipelining", "WanPerStreamMaxUploadRate"}
HIDE = re.compile(r"(token|password|secret|cert|PlexOnline|MachineIdentifier|ProcessedMachineIdentifier|AcceptedEULA|PublishServerOnPlexOnlineKey)", re.I)

SECTIONS = [
    section("general", "General", "Settings", form("general", "General", "Server name, updates, and general behaviour.")),
    section("library", "Library", "Settings", form("library", "Library", "Scanning, media analysis and how items are added.")),
    section("network", "Network", "Settings", form("network", "Network", "Secure connections, LAN networks and remote access ports.")),
    section("transcoder", "Transcoder", "Settings", form("transcoder", "Transcoder", "Transcoder quality, hardware acceleration and throttling.")),
    section("dlna", "DLNA", "Settings", form("dlna", "DLNA", "DLNA server for TVs and players that don't run Plex.")),
    section("butler", "Scheduled tasks", "Settings", form("butler", "Scheduled tasks", "When Plex runs maintenance, and which maintenance tasks it runs.")),
    section("extras", "Extras", "Settings", form("extras", "Extras", "Trailers, extras and channels.")),
    section("other", "Other", "Settings", form("other", "Other", "Preferences Plex doesn't put in a group.")),
]
FORMS: dict[str, dict[str, Any]] = {a: {"groups": []} for a in ("general", "library", "network", "transcoder", "dlna", "butler", "extras", "other")}


def _enum(raw: str, typ: str) -> list[dict[str, Any]]:
    out = []
    for part in raw.split("|"):
        if not part:
            continue
        v, _, lab = part.partition(":")
        val: Any = v
        if typ == "int":
            try:
                val = int(v)
            except ValueError:
                pass
        out.append({"value": val, "label": lab or v})
    return out


class PlexSettingsMixin(AppSettingsMixin):
    SETTINGS_SECTIONS = SECTIONS
    SETTINGS_FORMS = FORMS

    async def _prefs(self) -> list[dict[str, Any]]:
        data = await self.get("/:/prefs")  # type: ignore[attr-defined]
        mc = (data or {}).get("MediaContainer") if isinstance(data, dict) else None
        rows = (mc or {}).get("Setting") if isinstance(mc, dict) else None
        if not isinstance(rows, list):
            raise ConnectorError("bad_response", "Plex didn't return its preferences")
        return [r for r in rows if isinstance(r, dict) and r.get("id") and not r.get("hidden") and not HIDE.search(str(r.get("id")))]

    async def _form_load(self, area: str) -> dict[str, Any]:
        self._pref_rows = [r for r in await self._prefs() if GROUPS.get(str(r.get("group") or ""), "other") == area]
        return {r["id"]: r.get("value") for r in self._pref_rows}

    def _fields(self, area: str, data: dict[str, Any], dyn: dict[str, list[dict]]) -> list[dict[str, Any]]:
        fields = []
        rows = sorted(getattr(self, "_pref_rows", []), key=lambda r: bool(r.get("advanced")))
        for r in rows:
            k, v, typ = r["id"], r.get("value"), str(r.get("type") or "text")
            t = {"bool": "bool", "int": "int", "double": "float"}.get(typ, "text")
            if t == "bool" and not isinstance(v, bool):
                v = str(v).lower() in ("1", "true")
            f: dict[str, Any] = {"key": k, "label": r.get("label") or k, "type": t, "value": v, "group": "Advanced" if r.get("advanced") else "Basic"}
            if r.get("summary"):
                f["help"] = re.sub(r"<[^>]+>", "", str(r["summary"]))[:400]
            if r.get("enumValues") and t != "bool":
                f["type"], f["options"] = "select", _enum(str(r["enumValues"]), typ)
                if v not in [o["value"] for o in f["options"]]:
                    f["options"].append({"value": v, "label": str(v)})
            if k in RISKY:
                f["risky"] = True
            fields.append(f)
        return fields

    async def _form_store(self, area: str, changes: dict[str, Any], data: dict[str, Any], fields: dict[str, dict]) -> None:
        params = {k: ("1" if v else "0") if isinstance(v, bool) else ("" if v is None else str(v)) for k, v in changes.items()}
        await self.request("PUT", f"/:/prefs?{urlencode(params)}", expect_json=False)  # type: ignore[attr-defined]
