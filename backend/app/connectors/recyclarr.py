"""Recyclarr v9+ (github.com/recyclarr/recyclarr): syncs TRaSH Guides quality profiles, custom formats,
quality sizes and naming into Sonarr/Radarr. Since v9 it is an HTTP server (D28).

API facts (verified against the v9.0.0 OpenAPI document, src/Recyclarr.Server/Recyclarr.Server.json):
- Every /api request needs `Authorization: Bearer <RECYCLARR_API_KEY>` (min 32 chars); 401 otherwise.
- Jobs run one at a time, oldest first. Job list is oldest first; up to 50 finished jobs are kept.
  Job status is PascalCase (`Pending`, `Running`, `Succeeded`, `Partial`, `Failed`, `Interrupted`,
  `Skipped`); result enums are camelCase.
- The job list has no `preview` flag, so details are fetched per job (finished jobs never change, so
  they are cached).
- Config, schedule and keys live in Recyclarr's config folder; the API can't change them (D30, D31).
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from ..redact import mask_secrets
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec, event, info_section

ID_RE = re.compile(r"^[0-9a-fA-F-]{36}$")
NAME_RE = re.compile(r"^[A-Za-z0-9 _.\-]{1,80}$")
TEMPLATE_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
SERVICES = {"sonarr", "radarr"}
ACTIVE = {"pending", "running"}
TERMINAL = {"succeeded", "partial", "failed", "interrupted", "skipped"}

WHERE = ("The key you set in Recyclarr's RECYCLARR_API_KEY (or RECYCLARR_API_KEY_FILE) environment "
         "variable. It must be at least 32 characters.")

FAILURES = {
    "serviceUnavailable": "Couldn't reach this Sonarr/Radarr instance",
    "serviceUnauthenticated": "Sonarr/Radarr rejected the API key in Recyclarr's config",
    "serviceUnauthorized": "The API key in Recyclarr's config isn't allowed to make these changes",
    "serviceRateLimited": "Sonarr/Radarr rate-limited Recyclarr",
    "serviceRedirected": "Sonarr/Radarr redirected Recyclarr (a reverse proxy login page?)",
    "serviceHostRejected": "Sonarr/Radarr rejected the hostname (check its Allowed Hosts setting)",
    "serviceIncompatible": "This Sonarr/Radarr version isn't supported by Recyclarr",
    "syncStateUnavailable": "Recyclarr couldn't read its own sync state",
}
PIPELINES = [  # (key in results, label)
    ("customFormats", "Custom formats"),
    ("qualityProfiles", "Quality profiles"),
    ("qualitySizes", "Quality sizes"),
    ("naming", "Media naming"),
    ("mediaManagement", "Media management"),
]
BLOCKERS = {"customFormat": "custom formats", "qualityProfile": "quality profiles", "qualitySize": "quality sizes",
            "mediaNaming": "media naming", "mediaManagement": "media management"}
PROFILE_FIELDS = [("upgradeAllowed", "Upgrades allowed"), ("upgradeUntilQuality", "Upgrade until quality"),
                  ("upgradeUntilScore", "Upgrade until score"), ("minimumFormatScore", "Minimum format score"),
                  ("minimumUpgradeFormatScore", "Minimum upgrade score"), ("language", "Language")]
NAMING_FIELDS = {"renameMovies": "Rename movies", "standardMovieFormat": "Movie file format", "movieFolderFormat": "Movie folder format",
                 "renameEpisodes": "Rename episodes", "seriesFolderFormat": "Series folder format", "seasonFolderFormat": "Season folder format",
                 "standardEpisodeFormat": "Episode file format", "dailyEpisodeFormat": "Daily episode format", "animeEpisodeFormat": "Anime episode format"}
PROPERS = {"preferAndUpgrade": "Prefer and upgrade", "doNotUpgrade": "Do not upgrade", "doNotPrefer": "Do not prefer"}


def _fmt(v: Any) -> Any:
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, dict) and "kind" in v:  # quality size value
        return "Unlimited" if v.get("kind") == "unlimited" else v.get("value")
    if isinstance(v, str) and v in PROPERS:
        return PROPERS[v]
    return v


def _planned(label: str, pv: Any) -> dict[str, Any] | None:
    if isinstance(pv, dict) and pv.get("changed"):
        return {"field": label, "from": _fmt(pv.get("current")), "to": _fmt(pv.get("desired"))}
    return None


def _outcomes(xs: Any) -> list[dict[str, Any]]:
    out = []
    for o in xs or []:
        if not isinstance(o, dict):
            continue
        subj = o.get("subject") or {}
        out.append({"severity": o.get("severity") or "info", "message": mask_secrets(o.get("message") or o.get("code") or ""),
                    "blocking": bool(o.get("blocking")), "subject": subj.get("name") if isinstance(subj, dict) else None})
    return out


def _layout(xs: Any) -> list[str]:
    out = []
    for q in xs or []:
        if isinstance(q, dict) and q.get("allowed"):
            out.append(q.get("name") + (f" ({', '.join(q.get('qualities') or [])})" if q.get("kind") == "group" and q.get("qualities") else ""))
    return out


class RecyclarrConnector(BaseConnector):
    meta = ConnectorMeta(
        type="recyclarr", name="Recyclarr", description="Syncs TRaSH Guides profiles and custom formats to Sonarr and Radarr.",
        section="media", nav="tools", has_web_ui=False, default_port=7982, accent="#10b981", icon="sparkles",
        auth_method="Authorization: Bearer (server API key)", api_version="v1", docs_url="https://recyclarr.dev",
        fields=[FieldSpec(key="api_key", label="API key", type="password", secret=True, placeholder="At least 32 characters",
                          where_to_find=WHERE)],
        capabilities=Capabilities(has_history=True, has_templates=True, has_custom_formats=True),
        notes=("Needs Recyclarr 9 or newer running as a server (the official Docker image does this). "
               "Recyclarr's config, Sonarr/Radarr keys and schedule stay in Recyclarr's own config folder."),
    )

    def default_headers(self) -> dict[str, str]:
        h = super().default_headers()
        if self.creds.get("api_key"):
            h["Authorization"] = f"Bearer {self.creds['api_key']}"
        return h

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        try:
            sched = await self.get("/api/v1/sync/schedule")
        except ConnectorError as e:
            if e.kind == "not_found":
                raise ConnectorError("bad_response", "No Recyclarr API here. Recyclarr 9 or newer running as a server is required") from e
            if e.kind == "auth":
                raise ConnectorError("auth", "Recyclarr rejected the API key (it must match RECYCLARR_API_KEY)", e.status_code) from e
            raise
        if not isinstance(sched, dict) or "cron" not in sched:
            raise ConnectorError("bad_response", "Response does not look like Recyclarr")
        # The API doesn't report Recyclarr's version; v1 of the API means Recyclarr 9.x.
        return None, {"api": "v1 (Recyclarr 9+)", "schedule": sched.get("cron") if sched.get("enabled") else "off",
                      "next_run": sched.get("nextOccurrence")}

    # ---- jobs ----------------------------------------------------------------------------
    @staticmethod
    def _job(d: dict[str, Any]) -> dict[str, Any]:
        status = str(d.get("status") or "").lower()
        progress = [{"name": p.get("name"), "status": str(p.get("status") or "").lower()} for p in d.get("progress") or [] if isinstance(p, dict)]
        return {
            "id": d.get("id"), "status": status, "trigger": str(d.get("trigger") or "").lower(), "preview": bool(d.get("preview")),
            "service": d.get("service"), "instances": list(d.get("instances") or []), "progress": progress,
            "created": d.get("createdAt"), "started": d.get("startedAt"), "finished": d.get("finishedAt"),
            "scheduled_for": d.get("scheduledFor"), "skipped_because": (d.get("skippedBecause") or {}).get("jobId"),
            "active": status in ACTIVE,
        }

    async def job(self, job_id: str) -> dict[str, Any]:
        if not ID_RE.match(job_id or ""):
            raise ConnectorError("config", "Invalid job ID")
        key = f"job:{job_id}"
        hit = self.memo.get(key)
        if hit:
            return hit[1]
        j = self._job(await self.get(f"/api/v1/sync/jobs/{job_id}"))
        if j["status"] in TERMINAL:
            self.memo[key] = (0.0, j)  # finished jobs never change
        return j

    async def jobs(self, limit: int = 50) -> dict[str, Any]:
        raw = await self.get("/api/v1/sync/jobs")
        rows = [x for x in (raw or {}).get("jobs") or [] if isinstance(x, dict) and x.get("id")]
        ids = {str(x["id"]) for x in rows}
        for k in [k for k in self.memo if k.split(":", 1)[0] in ("job", "results") and k.split(":", 1)[1] not in ids]:
            self.memo.pop(k, None)  # Recyclarr evicted the job (it keeps 50)
        rows = list(reversed(rows))[: max(1, min(limit, 60))]  # newest first

        async def detail(r: dict[str, Any]) -> dict[str, Any]:
            try:
                return await self.job(str(r["id"]))
            except ConnectorError:
                return self._job(r)
        items = await asyncio.gather(*(detail(r) for r in rows))
        return {"items": list(items), "active": next((j for j in items if j["active"]), None)}

    async def start_sync(self, preview: bool, service: str | None = None, instances: list[str] | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"preview": bool(preview)}
        if service:
            if service not in SERVICES:
                raise ConnectorError("config", "Service must be sonarr or radarr")
            body["service"] = service
        if instances:
            bad = [i for i in instances if not NAME_RE.match(i)]
            if bad or len(instances) > 20:
                raise ConnectorError("config", "Invalid instance name")
            body["instances"] = instances
        try:
            r = await self.client().post("/api/v1/sync/jobs", json=body)
        except Exception as e:  # noqa: BLE001
            raise ConnectorError("unreachable", f"Couldn't reach Recyclarr: {e}") from e
        if r.status_code == 409:
            raise ConnectorError("config", "Recyclarr has no Sonarr or Radarr instances in its config yet")
        if r.status_code == 400:
            try:
                p = r.json()
            except ValueError:
                p = {}
            unknown = p.get("unknownInstances")
            if unknown:
                raise ConnectorError("config", f"Recyclarr doesn't know {', '.join(unknown)}. Configured: {', '.join(p.get('availableInstances') or []) or 'none'}")
            raise ConnectorError("config", p.get("detail") or p.get("title") or "Recyclarr refused the sync request")
        data = self._handle(r, expect_json=True)
        return {"id": data.get("id"), "status": str(data.get("status") or "pending").lower()}

    # ---- results -------------------------------------------------------------------------
    async def job_results(self, job_id: str) -> dict[str, Any]:
        if not ID_RE.match(job_id or ""):
            raise ConnectorError("config", "Invalid job ID")
        key = f"results:{job_id}"
        hit = self.memo.get(key)
        if hit:
            return hit[1]
        try:
            raw = await self.get(f"/api/v1/sync/jobs/{job_id}/results")
        except ConnectorError as e:
            if e.status_code == 409:
                return {"id": job_id, "available": False, "reason": "This job is still running, or it was skipped and has no results."}
            if e.status_code == 500:
                return {"id": job_id, "available": False, "reason": "Recyclarr couldn't build the results. Its server log has details."}
            raise
        out = self.normalize_results(raw)
        self.memo[key] = (0.0, out)
        # Remember each instance's service, for per-instance sync and the custom format view.
        known = dict(self.memo.get("instances", (0.0, {}))[1])
        for i in out["instances"]:
            if i["name"] and i["service"]:
                known[i["name"]] = i["service"]
        self.memo["instances"] = (0.0, known)
        return out

    @staticmethod
    def normalize_results(raw: dict[str, Any]) -> dict[str, Any]:
        """Turn Recyclarr's deep pipeline results into a flat change list per instance."""
        instances = []
        for inst in (raw or {}).get("instances") or []:
            if not isinstance(inst, dict):
                continue
            pipes = inst.get("pipelines") or {}
            sections = []
            for key, label in PIPELINES:
                p = pipes.get(key)
                if not isinstance(p, dict):
                    continue
                changes, unchanged = RecyclarrConnector._pipeline_changes(key, p)
                sections.append({"key": key, "label": label, "status": p.get("status"),
                                 "blocked_by": BLOCKERS.get(p.get("blockedBy") or "", p.get("blockedBy")),
                                 "outcomes": _outcomes(p.get("outcomes")), "changes": changes, "unchanged": unchanged})
            counts = {"create": 0, "update": 0, "delete": 0}
            for s in sections:
                for c in s["changes"]:
                    counts[c["action"]] = counts.get(c["action"], 0) + 1
            instances.append({
                "name": inst.get("name"), "service": inst.get("service"), "status": inst.get("status"),
                "failure": inst.get("failure"), "failure_text": FAILURES.get(inst.get("failure") or "", inst.get("failure")),
                "fault": (inst.get("fault") or {}).get("reference"), "outcomes": _outcomes(inst.get("planningOutcomes")),
                "sections": sections, "counts": counts, "total": sum(counts.values()),
            })
        return {"id": (raw or {}).get("id"), "available": True, "status": (raw or {}).get("status"),
                "fault": ((raw or {}).get("fault") or {}).get("reference"), "instances": instances,
                "total": sum(i["total"] for i in instances)}

    @staticmethod
    def _pipeline_changes(key: str, p: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
        changes: list[dict[str, Any]] = []
        unchanged = 0
        if key == "customFormats":
            for it in p.get("items") or []:
                if it.get("action") == "unchanged":
                    unchanged += 1
                    continue
                name = (it.get("name") or {}).get("desired") or (it.get("identity") or {}).get("name")
                details = [d for d in (_planned("Name", it.get("name")) if it.get("action") == "update" else None,
                                       _planned("Include when renaming", it.get("includeWhenRenaming"))) if d]
                specs = [s for s in it.get("specifications") or [] if s.get("change") not in (None, "unchanged")]
                if specs and it.get("action") == "update":
                    for verb in ("added", "changed", "removed"):
                        names = [s.get("name") for s in specs if s.get("change") == verb]
                        if names:
                            details.append({"field": f"Conditions {verb}", "to": ", ".join(names)})
                changes.append({"action": it.get("action"), "name": name, "details": details})
            for d in p.get("deletes") or []:
                changes.append({"action": "delete", "name": d.get("name"), "details": []})
        elif key == "qualityProfiles":
            for it in p.get("items") or []:
                details = []
                for f, label in PROFILE_FIELDS:
                    fv = it.get(f)
                    if isinstance(fv, dict):
                        d = _planned(label, fv.get("value"))
                        if d:
                            details.append(d)
                q = (it.get("qualities") or {}).get("value") or {}
                if q.get("changed"):
                    details.append({"field": "Qualities", "from": ", ".join(_layout(q.get("current"))) or "–", "to": ", ".join(_layout(q.get("desired")))})
                for sc in it.get("customFormatScores") or []:
                    v = sc.get("value") or {}
                    if v.get("changed"):
                        details.append({"field": f"Score: {sc.get('name')}", "from": v.get("current"), "to": v.get("desired"),
                                        "note": "reset" if sc.get("reason") == "reset" else None})
                for qs in it.get("qualitySizes") or []:  # Sonarr v5 per-profile sizes
                    for part in ("minimum", "preferred", "maximum"):
                        d = _planned(f"{qs.get('quality')} {part} size", qs.get(part))
                        if d:
                            details.append(d)
                if it.get("action") == "unchanged" and not details:
                    unchanged += 1
                    continue
                name = (it.get("name") or {}).get("desired") or (it.get("identity") or {}).get("name")
                changes.append({"action": it.get("action") if it.get("action") != "unchanged" else "update", "name": name,
                                "details": details, "guide": (it.get("identity") or {}).get("kind") == "guideBacked"})
        elif key == "qualitySizes":
            for it in p.get("items") or []:
                details = [d for d in (_planned("Minimum", it.get("minimum")), _planned("Preferred", it.get("preferred")),
                                       _planned("Maximum", it.get("maximum"))) if d]
                if it.get("action") == "unchanged" or not details:
                    unchanged += 1
                    continue
                changes.append({"action": "update", "name": it.get("quality"), "details": details})
        else:  # naming / mediaManagement: one settings object
            st = p.get("settings")
            if isinstance(st, dict):
                if key == "mediaManagement":
                    details = [d for d in (_planned("Propers and repacks", st.get("propersAndRepacks")),) if d]
                else:
                    details = [d for k, label in NAMING_FIELDS.items() if (d := _planned(label, st.get(k)))]
                if details:
                    changes.append({"action": "update", "name": "Settings", "details": details})
                else:
                    unchanged += 1
        return changes, unchanged

    # ---- other reads ---------------------------------------------------------------------
    async def schedule(self) -> dict[str, Any]:
        s = await self.get("/api/v1/sync/schedule")
        return {"enabled": bool(s.get("enabled")), "cron": s.get("cron"), "time_zone": s.get("timeZone"),
                "previous": s.get("previousOccurrence"), "next": s.get("nextOccurrence")}

    async def diagnostics(self) -> list[dict[str, Any]]:
        d = await self.get("/api/v1/diagnostics")
        return [{"id": x.get("id"), "code": x.get("code"), "severity": x.get("severity") or "info", "message": mask_secrets(x.get("message") or "")}
                for x in (d or {}).get("diagnostics") or [] if isinstance(x, dict)]

    async def instances(self) -> list[dict[str, Any]]:
        """Recyclarr has no instance list endpoint (ADR-012); names come from recent jobs and their results."""
        known: dict[str, str | None] = dict(self.memo.get("instances", (0.0, {}))[1])
        if not known:
            data = await self.jobs(limit=10)
            for j in data["items"]:
                for n in j["instances"]:
                    known.setdefault(n, None)
            done = next((j for j in data["items"] if j["status"] in ("succeeded", "partial", "failed")), None)
            if done:
                try:
                    await self.job_results(done["id"])
                    known.update(self.memo.get("instances", (0.0, {}))[1])
                except ConnectorError:
                    pass
        return [{"name": n, "service": s} for n, s in sorted(known.items())]

    async def templates(self) -> list[dict[str, Any]]:
        async def load() -> list[dict[str, Any]]:
            d = await self.get("/api/v1/config-templates")
            return [{"id": x.get("id"), "service": x.get("service"), "profile": x.get("profileName"), "trash_url": x.get("trashUrl")}
                    for x in (d or {}).get("items") or [] if isinstance(x, dict) and x.get("id")]
        return await self.memoized("templates", 600, load)

    async def template(self, template_id: str) -> dict[str, Any]:
        if not TEMPLATE_RE.match(template_id or ""):
            raise ConnectorError("config", "Invalid template ID")
        resp = await self.get(f"/api/v1/config-templates/{template_id}", expect_json=False, headers={"Accept": "application/yaml"})
        return {"id": template_id, "yaml": resp.text}

    async def custom_formats(self, instance: str) -> dict[str, Any]:
        if not NAME_RE.match(instance or ""):
            raise ConnectorError("config", "Invalid instance name")
        try:
            d = await self.get(f"/api/v1/instances/{instance}/custom-formats")
        except ConnectorError as e:
            if e.status_code == 502:
                raise ConnectorError("unreachable", f"Recyclarr couldn't reach {instance}: {e.message}", 502) from e
            raise
        items = sorted(({"id": x.get("id"), "name": x.get("name")} for x in (d or {}).get("items") or [] if isinstance(x, dict)),
                       key=lambda x: str(x["name"]).lower())
        return {"instance": instance, "items": items}

    async def delete_custom_format(self, instance: str, cf_id: int) -> dict[str, Any]:
        if not NAME_RE.match(instance or ""):
            raise ConnectorError("config", "Invalid instance name")
        await self.request("DELETE", f"/api/v1/instances/{instance}/custom-formats/{int(cf_id)}", expect_json=False)
        return {"ok": True}

    # ---- summary / status / activity -----------------------------------------------------
    async def fetch_summary(self) -> dict[str, Any]:
        r = await self.soft(schedule=self.schedule(), jobs=self.jobs(limit=15), diag=self.diagnostics())
        items = (r["jobs"] or {}).get("items") or []
        real = [j for j in items if not j["preview"] and j["status"] in ("succeeded", "partial", "failed", "interrupted")]
        last = real[0] if real else None
        diag = r["diag"] or []
        sched = r["schedule"] or {}
        return {
            "last_sync": last, "active": (r["jobs"] or {}).get("active"), "schedule_enabled": sched.get("enabled"),
            "next_run": sched.get("next"), "cron": sched.get("cron"), "time_zone": sched.get("time_zone"),
            "problems": len([d for d in diag if d["severity"] in ("error", "warning")]),
            "health": [{"type": "error" if d["severity"] == "error" else "warning", "message": d["message"], "source": "Recyclarr config"}
                       for d in diag if d["severity"] in ("error", "warning")],
        }

    async def app_status(self) -> dict[str, Any]:
        r = await self.soft(schedule=self.schedule(), diag=self.diagnostics(), jobs=self.jobs(limit=15))
        s = r["schedule"] or {}
        items = (r["jobs"] or {}).get("items") or []
        notices = [{"tone": "err" if d["severity"] == "error" else "warn" if d["severity"] == "warning" else "info", "text": d["message"]}
                   for d in r["diag"] or []]
        if r["schedule"] is not None and not s.get("enabled"):
            notices.append({"tone": "info", "text": "Recyclarr's built-in schedule is off. Turn it on in Recyclarr's settings.yml (server.schedule) to sync automatically."})
        last = next((j for j in items if not j["preview"] and j["status"] in TERMINAL - {"skipped"}), None)
        return {"schedule": s, "diagnostics": r["diag"] or [], "last_sync": last, "active": (r["jobs"] or {}).get("active"),
                "sections": [info_section("Schedule", [("Automatic sync", "On" if s.get("enabled") else "Off"), ("Cron", s.get("cron")),
                                                       ("Time zone", s.get("time_zone"))])],
                "notices": notices, "_partial": self.partial_errors or None}

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        data = await self.jobs(limit=limit)
        out = []
        for j in data["items"]:
            if j["preview"] or j["status"] not in ("succeeded", "partial", "failed", "interrupted"):
                continue
            label = {"succeeded": "TRaSH sync finished", "partial": "TRaSH sync partly applied",
                     "failed": "TRaSH sync failed", "interrupted": "TRaSH sync interrupted"}[j["status"]]
            detail = ", ".join(j["instances"]) + (" · scheduled" if j["trigger"] == "scheduled" else "")
            out.append(event(j["finished"] or j["created"], "sync" if j["status"] == "succeeded" else "failed", label, detail, path=f"history?id={j['id']}"))
        return out
