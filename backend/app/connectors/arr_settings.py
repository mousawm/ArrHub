"""Sonarr/Radarr settings editing (Stage 12, D39).

Everything goes through the app's own API. Writes always start from a fresh GET and apply
only the fields the user changed, so a stale browser tab can't overwrite other settings.
Secret fields (passwords, API keys) never reach the browser: they are replaced by a
placeholder that is swapped back for the stored value on save.
"""
from __future__ import annotations

import copy
import re
from typing import Any, ClassVar

from .base import ConnectorError

SECRET = "__arrhub_unchanged__"
SECRET_PRIVACY = {"password", "apikey"}
CONFIG_AREAS = ("mediamanagement", "naming")
PROVIDER_KINDS = ("downloadclient", "indexer", "importlist", "notification")
PROVIDER_LABEL = {"downloadclient": "download client", "indexer": "indexer", "importlist": "import list", "notification": "connection"}
# top-level provider keys that are not user settings (read-only, structural or handled separately)
PROVIDER_FIXED = {"id", "implementation", "implementationName", "configContract", "infoLink", "message", "presets",
                  "fields", "tags", "protocol", "supportsRss", "supportsSearch", "link", "listType", "listOrder",
                  "minRefreshInterval", "testCommand", "downloadClientId", "indexerId"}

LABELS: dict[str, str] = {
    # media management
    "autoUnmonitorPreviouslyDownloadedEpisodes": "Unmonitor deleted episodes",
    "autoUnmonitorPreviouslyDownloadedMovies": "Unmonitor deleted movies",
    "recycleBin": "Recycling bin path", "recycleBinCleanupDays": "Recycling bin cleanup (days)",
    "downloadPropersAndRepacks": "Propers and repacks", "createEmptySeriesFolders": "Create empty series folders",
    "createEmptyMovieFolders": "Create empty movie folders", "deleteEmptyFolders": "Delete empty folders",
    "fileDate": "Change file date", "rescanAfterRefresh": "Rescan folder after refresh",
    "setPermissionsLinux": "Set permissions", "chmodFolder": "chmod folder", "chownGroup": "chown group",
    "episodeTitleRequired": "Episode title required", "skipFreeSpaceCheckWhenImporting": "Skip free space check",
    "minimumFreeSpaceWhenImporting": "Minimum free space (MB)", "copyUsingHardlinks": "Use hardlinks instead of copy",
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
    # providers
    "enable": "Enabled", "enableRss": "RSS", "enableAutomaticSearch": "Automatic search",
    "enableInteractiveSearch": "Interactive search", "priority": "Priority", "removeCompletedDownloads": "Remove completed",
    "removeFailedDownloads": "Remove failed", "seasonSearchMaximumSingleEpisodeAge": "Season search max single-episode age",
    "enableAuto": "Enabled (automatic add)", "searchForMissingEpisodes": "Search for missing episodes",
    "searchOnAdd": "Search on add", "shouldMonitor": "Monitor", "monitor": "Monitor", "rootFolderPath": "Root folder",
    "qualityProfileId": "Quality profile", "minimumAvailability": "Minimum availability",
}
ENUMS: dict[str, dict[str, list[tuple[Any, str]]]] = {
    "*": {
        "downloadPropersAndRepacks": [("preferAndUpgrade", "Prefer and upgrade"), ("doNotUpgrade", "Do not upgrade automatically"), ("doNotPrefer", "Do not prefer")],
        "rescanAfterRefresh": [("always", "Always"), ("afterManual", "After manual refresh"), ("never", "Never")],
        "episodeTitleRequired": [("always", "Always"), ("bulkSeasonReleases", "Only for bulk season releases"), ("never", "Never")],
    },
    "sonarr": {
        "fileDate": [("none", "None"), ("localAirDate", "Local air date"), ("utcAirDate", "UTC air date")],
        "colonReplacementFormat": [(0, "Delete"), (1, "Replace with dash"), (2, "Replace with space dash"),
                                   (3, "Replace with space dash space"), (4, "Smart replace"), (5, "Custom")],
        "multiEpisodeStyle": [(0, "Extend"), (1, "Duplicate"), (2, "Repeat"), (3, "Scene"), (4, "Range"), (5, "Prefixed range")],
    },
    "radarr": {
        "fileDate": [("none", "None"), ("cinemas", "In cinemas date"), ("release", "Physical release date")],
        "colonReplacementFormat": [("delete", "Delete"), ("dash", "Replace with dash"), ("spaceDash", "Replace with space dash"),
                                   ("spaceDashSpace", "Replace with space dash space"), ("smart", "Smart replace")],
    },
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


def provider_props(item: dict) -> list[dict]:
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
        props.append({"key": k, "label": humanize(k), "type": t, "value": v})
    return props


class ArrSettingsMixin:
    """Mixed into Sonarr/Radarr connectors. Requires request/get and api_prefix from ServarrConnector."""
    api_prefix: ClassVar[str]

    def _enums(self) -> dict[str, list[tuple[Any, str]]]:
        return {**ENUMS["*"], **ENUMS.get(self.meta.type, {})}  # type: ignore[attr-defined]

    # ---- config areas (media management, naming) --------------------------------------------
    async def settings_config(self, area: str) -> dict[str, Any]:
        if area not in CONFIG_AREAS:
            raise ConnectorError("config", f"Unknown settings area '{area}'")
        data = await self.get(f"{self.api_prefix}/config/{area}")  # type: ignore[attr-defined]
        enums = self._enums()
        fields = []
        for k, v in data.items():
            t = kind_of(v)
            if k == "id" or t is None or k.startswith("include") or k.endswith("Example"):
                continue
            f: dict[str, Any] = {"key": k, "label": humanize(k), "type": t, "value": v}
            if k in enums:
                f["type"], f["options"] = "select", [{"value": a, "label": b} for a, b in enums[k]]
            elif t == "text" and LONG_TEXT.search(k):
                f["type"] = "format"
            fields.append(f)
        return {"area": area, "fields": fields}

    async def settings_config_save(self, area: str, changes: dict[str, Any]) -> dict[str, Any]:
        if area not in CONFIG_AREAS:
            raise ConnectorError("config", f"Unknown settings area '{area}'")
        if not changes:
            raise ConnectorError("config", "Nothing to change")
        data = await self.get(f"{self.api_prefix}/config/{area}")  # type: ignore[attr-defined]
        enums = self._enums()
        diff = []
        for k, v in changes.items():
            if k == "id" or k not in data:
                raise ConnectorError("config", f"Unknown setting '{k}'")
            nv = coerce(k, data[k], v)
            if k in enums and nv not in [a for a, _ in enums[k]]:
                raise ConnectorError("config", f"Invalid choice for {humanize(k)}")
            if data[k] != nv:
                diff.append({"field": humanize(k), "from": data[k], "to": nv})
                data[k] = nv
        if diff:
            await self.request("PUT", f"{self.api_prefix}/config/{area}/{data.get('id', 1)}", json=data)  # type: ignore[attr-defined]
        return {"changed": diff}

    # ---- root folders ------------------------------------------------------------------------
    async def settings_root_folders(self) -> list[dict[str, Any]]:
        data = await self.get(f"{self.api_prefix}/rootfolder")  # type: ignore[attr-defined]
        return [{"id": r.get("id"), "path": r.get("path"), "accessible": r.get("accessible", True), "free": r.get("freeSpace"),
                 "unmapped": len(r.get("unmappedFolders") or [])} for r in data or []]

    async def settings_root_folder_add(self, path: str) -> dict[str, Any]:
        r = await self.request("POST", f"{self.api_prefix}/rootfolder", json={"path": path})  # type: ignore[attr-defined]
        return {"id": r.get("id"), "path": r.get("path")}

    async def settings_root_folder_delete(self, rid: int) -> dict[str, Any]:
        rows = {r["id"]: r for r in await self.settings_root_folders()}
        if rid not in rows:
            raise ConnectorError("not_found", "Root folder not found", 404)
        await self.request("DELETE", f"{self.api_prefix}/rootfolder/{rid}", expect_json=False)  # type: ignore[attr-defined]
        return {"path": rows[rid]["path"]}

    # ---- providers (download clients, indexers, import lists, connections) -----------------------
    def _kind(self, kind: str) -> str:
        if kind not in PROVIDER_KINDS:
            raise ConnectorError("config", f"Unknown provider type '{kind}'")
        return f"{self.api_prefix}/{kind}"

    def _provider_out(self, item: dict) -> dict[str, Any]:
        return {"id": item.get("id"), "name": item.get("name"), "implementation": item.get("implementation"),
                "implementation_name": item.get("implementationName") or item.get("implementation"),
                "protocol": item.get("protocol"), "info_link": item.get("infoLink"), "tags": item.get("tags") or [],
                "props": provider_props(item), "fields": mask_fields(item.get("fields") or [])}

    async def settings_providers(self, kind: str) -> dict[str, Any]:
        base = self._kind(kind)
        r = await self.soft(items=self.get(base), tags=self.get(f"{self.api_prefix}/tag"))  # type: ignore[attr-defined]
        if r["items"] is None:
            raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load"])[0])  # type: ignore[attr-defined]
        return {"kind": kind, "items": [self._provider_out(i) for i in r["items"]],
                "tags": [{"id": t.get("id"), "label": t.get("label")} for t in (r["tags"] or [])]}

    async def settings_provider_schema(self, kind: str) -> list[dict[str, Any]]:
        data = await self.get(f"{self._kind(kind)}/schema")  # type: ignore[attr-defined]
        return [self._provider_out({**i, "id": None, "name": i.get("implementationName")}) for i in data or []]

    async def _build_provider(self, kind: str, body: dict[str, Any], pid: int | None) -> tuple[dict, list[dict]]:
        """Merge the user's edits into a fresh copy (existing item or schema template)."""
        base = self._kind(kind)
        if pid is not None:
            cur = await self.get(f"{base}/{pid}")  # type: ignore[attr-defined]
        else:
            impl = body.get("implementation")
            tpl = next((t for t in await self.get(f"{base}/schema") or [] if t.get("implementation") == impl), None)  # type: ignore[attr-defined]
            if not tpl:
                raise ConnectorError("config", f"Unknown implementation '{impl}'")
            cur = copy.deepcopy(tpl)
            cur.pop("id", None)
            cur["name"] = ""
            cur.pop("presets", None)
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
            if cur.get(k) != nv:
                diff.append({"field": humanize(k), "from": cur.get(k), "to": nv})
                cur[k] = nv
        if "tags" in body:
            tags = [int(t) for t in body["tags"] or []]
            if sorted(tags) != sorted(cur.get("tags") or []):
                diff.append({"field": "Tags", "from": cur.get("tags") or [], "to": tags})
            cur["tags"] = tags
        fields = {f.get("name"): f for f in cur.get("fields") or []}
        for name, v in (body.get("fields") or {}).items():
            f = fields.get(name)
            if f is None:
                raise ConnectorError("config", f"Unknown field '{name}'")
            if is_secret(f):
                if v == SECRET:
                    continue  # unchanged: keep the stored secret
                if v != f.get("value"):
                    diff.append({"field": f.get("label") or name, "from": "(set)" if f.get("value") else None, "to": "(changed)", "secret": True})
                f["value"] = v
                continue
            if isinstance(f.get("value"), list) or isinstance(v, list):
                nv = v if isinstance(v, list) else [v]
            elif f.get("value") is None:
                nv = v  # untyped default: trust the form type
            else:
                nv = coerce(name, f.get("value"), v)
            if f.get("value") != nv:
                diff.append({"field": f.get("label") or name, "from": f.get("value"), "to": nv})
                f["value"] = nv
        return cur, diff

    async def settings_provider_save(self, kind: str, pid: int | None, body: dict[str, Any]) -> dict[str, Any]:
        item, diff = await self._build_provider(kind, body, pid)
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
        try:
            await self.request("POST", f"{self._kind(kind)}/test", json=item, expect_json=False)  # type: ignore[attr-defined]
        except ConnectorError as e:
            if e.kind in ("validation", "bad_response"):
                return {"ok": False, "message": e.message}
            raise
        return {"ok": True, "message": "Test succeeded"}

    async def settings_provider_delete(self, kind: str, pid: int) -> dict[str, Any]:
        base = self._kind(kind)
        cur = await self.get(f"{base}/{pid}")  # type: ignore[attr-defined]
        await self.request("DELETE", f"{base}/{pid}", expect_json=False)  # type: ignore[attr-defined]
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
                "scores": {str(f.get("format")): f.get("score", 0) for f in p.get("formatItems") or []}}

    async def settings_profiles(self) -> dict[str, Any]:
        r = await self.soft(profiles=self.get(f"{self.api_prefix}/qualityprofile"), cfs=self.get(f"{self.api_prefix}/customformat"))  # type: ignore[attr-defined]
        if r["profiles"] is None:
            raise ConnectorError("bad_response", (self.partial_errors or ["Couldn't load quality profiles"])[0])  # type: ignore[attr-defined]
        return {"profiles": [self._profile_out(p) for p in r["profiles"]],
                "custom_formats": sorted([{"id": c.get("id"), "name": c.get("name")} for c in r["cfs"] or []], key=lambda c: (c["name"] or "").lower())}

    async def settings_profile_save(self, pid: int, body: dict[str, Any]) -> dict[str, Any]:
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
        return {"changed": diff, "name": p.get("name")}
