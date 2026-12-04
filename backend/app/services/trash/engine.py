"""Built-in TRaSH planner and applier (D32–D35).

The planner reads Sonarr/Radarr through their API and the cached guide, and returns every change it
would make in the same normalized shape the Recyclarr results use (so one UI renders both). The
applier writes them in dependency order: custom formats → quality profiles → quality sizes → naming
→ removal of custom formats ArrHub added that are no longer selected.

Rules follow Recyclarr's proven behaviour (v9 source): quality items are handled highest-first and
reversed (recursively) for the API; wanted qualities go on top, everything else is kept but
disabled; new quality groups get ids from max(1000, existing) + 1; quality sizes at or above the
service limit are sent as "unlimited" (null); custom formats are matched by the id ArrHub stored,
then by name (case-insensitive), and a name matching several formats is reported, not guessed.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from ...connectors.base import BaseConnector, ConnectorError
from .guides import Guide, ServiceGuide

LABELS = {"customFormats": "Custom formats", "qualityProfiles": "Quality profiles",
          "qualitySizes": "Quality sizes", "naming": "Media naming"}

NAMING_FIELDS = {
    "radarr": {"folder": ("movieFolderFormat", "Movie folder format", ("folder",)),
               "file": ("standardMovieFormat", "Movie file format", ("file",))},
    "sonarr": {"series": ("seriesFolderFormat", "Series folder format", ("series",)),
               "season": ("seasonFolderFormat", "Season folder format", ("season",)),
               "standard": ("standardEpisodeFormat", "Standard episode format", ("episodes", "standard")),
               "daily": ("dailyEpisodeFormat", "Daily episode format", ("episodes", "daily")),
               "anime": ("animeEpisodeFormat", "Anime episode format", ("episodes", "anime"))},
}
RENAME_FIELD = {"radarr": "renameMovies", "sonarr": "renameEpisodes"}
# (max limit, preferred limit) for quality sizes, by whether the app has the raised limits.
SIZE_LIMITS = {"radarr": ((2000, 1999), (400, 399), (5, 9, 0, 9049)),
               "sonarr": ((1000, 995), (400, 395), (4, 0, 8, 2158))}


# ---- owner's selection per Sonarr/Radarr instance ------------------------------------------------
class ProfileSel(BaseModel):
    trash_id: str = Field(max_length=64)
    name: str | None = Field(None, max_length=100)        # name in Sonarr/Radarr (defaults to the guide's)
    groups: dict[str, list[str]] = Field(default_factory=dict)  # CF group trash_id -> optional CFs turned on
    extra_cfs: list[str] = Field(default_factory=list, max_length=200)
    scores: dict[str, int] = Field(default_factory=dict)  # per-CF score overrides


class Selection(BaseModel):
    enabled: bool = True
    profiles: list[ProfileSel] = Field(default_factory=list, max_length=20)
    quality_size: str | None = Field(None, max_length=40)        # guide quality-size type, None = leave alone
    naming: dict[str, str] | None = None                           # field -> guide key, None = leave alone
    delete_unused: bool = True                                     # remove CFs ArrHub added that are no longer used

    def manages_anything(self) -> bool:
        return bool(self.profiles or self.quality_size or self.naming)


def groups_for(g: ServiceGuide, profile_id: str) -> list[dict]:
    out = []
    for grp in g.groups:
        qp = grp.get("quality_profiles") or {}
        inc, exc = (qp.get("include") or {}).values(), (qp.get("exclude") or {}).values()
        if (inc and profile_id in inc) or (not inc and exc and profile_id not in exc):
            out.append(grp)
    return out


def _truthy(v: Any) -> bool:
    return v is True or str(v).lower() == "true"


def default_profile_sel(g: ServiceGuide, profile_id: str) -> ProfileSel:
    groups = {grp["trash_id"]: [c["trash_id"] for c in grp["custom_formats"] if _truthy(c.get("default")) and not _truthy(c.get("required"))]
              for grp in groups_for(g, profile_id) if _truthy(grp.get("default"))}
    return ProfileSel(trash_id=profile_id, groups=groups)


def profile_cfs(g: ServiceGuide, sel: ProfileSel) -> dict[str, str]:
    """trash_id -> why it's included ('profile' | group name | 'extra')."""
    p = g.profiles[sel.trash_id]
    out: dict[str, str] = {tid: "profile" for tid in (p.get("formatItems") or {}).values()}
    offered = {grp["trash_id"]: grp for grp in groups_for(g, sel.trash_id)}
    for gid, optional in sel.groups.items():
        grp = offered.get(gid)
        if not grp:
            continue
        for c in grp["custom_formats"]:
            if _truthy(c.get("required")) or c["trash_id"] in optional:
                out.setdefault(c["trash_id"], grp["name"])
    for tid in sel.extra_cfs:
        out.setdefault(tid, "extra")
    return {k: v for k, v in out.items() if k in g.cfs}


def validate_selection(guide: Guide, service: str, sel: Selection) -> list[str]:
    g = guide.svc(service)
    errs: list[str] = []
    seen: set[str] = set()
    for p in sel.profiles:
        if p.trash_id not in g.profiles:
            errs.append(f"Unknown TRaSH profile {p.trash_id}")
            continue
        name = (p.name or g.profiles[p.trash_id]["name"]).strip().lower()
        if name in seen:
            errs.append(f"Two profiles would be named '{name}'")
        seen.add(name)
        offered = {grp["trash_id"]: grp for grp in groups_for(g, p.trash_id)}
        for gid, opt in p.groups.items():
            if gid not in offered:
                errs.append(f"CF group {gid} doesn't apply to {g.profiles[p.trash_id]['name']}")
                continue
            ids = {c["trash_id"] for c in offered[gid]["custom_formats"]}
            errs += [f"{c} isn't in group {offered[gid]['name']}" for c in opt if c not in ids]
        errs += [f"Unknown custom format {c}" for c in [*p.extra_cfs, *p.scores] if c not in g.cfs]
        errs += [f"Score for {c} is out of range" for c, v in p.scores.items() if abs(v) > 1_000_000]
        errs += conflict_errors(g, profile_cfs(g, p), g.profiles[p.trash_id]["name"])
    if sel.quality_size and sel.quality_size not in g.sizes:
        errs.append(f"Unknown quality size type {sel.quality_size}")
    if sel.naming is not None:
        fields = NAMING_FIELDS[service]
        for k, v in sel.naming.items():
            if k not in fields:
                errs.append(f"Unknown naming field {k}")
            elif _naming_value(g, service, k, v) is None:
                errs.append(f"Unknown {fields[k][1].lower()} option {v}")
    return errs


def conflict_errors(g: ServiceGuide, cfs: dict[str, str], profile: str) -> list[str]:
    out = []
    for group in g.conflicts:
        hit = [name for tid, name in group.items() if tid in cfs]
        if len(hit) > 1:
            out.append(f"{profile}: {' and '.join(hit)} can't be used together (TRaSH conflicts)")
    return out


def _naming_value(g: ServiceGuide, service: str, field_key: str, key: str) -> str | None:
    node: Any = g.naming
    for part in NAMING_FIELDS[service][field_key][2]:
        node = (node or {}).get(part)
    return node.get(key) if isinstance(node, dict) else None


def naming_options(g: ServiceGuide, service: str) -> dict[str, dict]:
    out = {}
    for k, (_, label, path) in NAMING_FIELDS[service].items():
        node: Any = g.naming
        for part in path:
            node = (node or {}).get(part)
        if isinstance(node, dict) and node:
            out[k] = {"label": label, "options": node}
    return out


# ---- service snapshot -------------------------------------------------------------------------
@dataclass
class Snapshot:
    service: str
    version: tuple[int, ...]
    cfs: list[dict]
    profiles: list[dict]
    schema: dict
    definitions: list[dict]
    naming: dict
    languages: list[dict]


def _ver(v: str | None) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:4]) or (0,)


async def snapshot(c: BaseConnector, service: str, sel: Selection) -> Snapshot:
    api = c.api_prefix  # type: ignore[attr-defined]
    status = await c.get(f"{api}/system/status")
    if (status.get("appName") or service).lower() != service:
        raise ConnectorError("config", f"This integration answers as {status.get('appName')}, not {service.title()}")
    need_profiles = bool(sel.profiles)
    cfs = await c.get(f"{api}/customformat")
    profiles = await c.get(f"{api}/qualityprofile") if need_profiles else []
    schema = await c.get(f"{api}/qualityprofile/schema") if need_profiles else {}
    defs = await c.get(f"{api}/qualitydefinition") if sel.quality_size else []
    naming = await c.get(f"{api}/config/naming") if sel.naming else {}
    langs = await c.get(f"{api}/language") if need_profiles and service == "radarr" else []
    return Snapshot(service, _ver(status.get("version")), cfs or [], profiles or [], schema or {}, defs or [], naming or {}, langs or [])


# ---- planning ---------------------------------------------------------------------------------
@dataclass
class Section:
    key: str
    changes: list[dict] = field(default_factory=list)
    unchanged: int = 0
    outcomes: list[dict] = field(default_factory=list)
    status: str | None = None
    blocked_by: str | None = None

    def out(self) -> dict:
        return {"key": self.key, "label": LABELS[self.key], "status": self.status, "blocked_by": self.blocked_by,
                "outcomes": self.outcomes, "changes": self.changes, "unchanged": self.unchanged}


def outcome(severity: str, message: str, subject: str | None = None, blocking: bool = False) -> dict:
    return {"severity": severity, "message": message, "blocking": blocking, "subject": subject}


@dataclass
class Plan:
    service: str
    name: str
    sel: Selection
    snap: Snapshot
    sections: dict[str, Section]
    cf_ops: list[dict] = field(default_factory=list)        # {op: create|update|adopt, trash_id, id?, body}
    cf_deletes: list[dict] = field(default_factory=list)    # {id, name, trash_id}
    profile_ops: list[dict] = field(default_factory=list)   # {op, trash_id, id?, body, scores: {trash_id: score}}
    size_updates: list[dict] = field(default_factory=list)
    naming_body: dict | None = None
    cf_ids: dict[str, int] = field(default_factory=dict)    # resolved trash_id -> service id (existing)
    profile_ids: dict[str, int] = field(default_factory=dict)
    skipped_cfs: set[str] = field(default_factory=set)

    @property
    def total(self) -> int:
        return sum(len(s.changes) for s in self.sections.values())

    def result(self, status: str | None = None, failure_text: str | None = None) -> dict:
        counts = {"create": 0, "update": 0, "delete": 0}
        for s in self.sections.values():
            for ch in s.changes:
                counts[ch["action"]] += 1
        secs = [s.out() for s in self.sections.values()]
        if status is None:
            bad = [s for s in self.sections.values() if s.status in ("failed", "partial", "blocked") or any(o["severity"] == "error" for o in s.outcomes)]
            status = "partial" if bad else "succeeded"
        return {"name": self.name, "service": self.service, "status": status, "failure": None, "failure_text": failure_text,
                "fault": None, "outcomes": [], "sections": secs, "counts": counts, "total": sum(counts.values())}


def _spec_key(spec: dict, field_names: set[str] | None = None) -> tuple:
    fields = spec.get("fields")
    if isinstance(fields, dict):
        f = fields
    else:
        f = {x.get("name"): x.get("value") for x in (fields or []) if field_names is None or x.get("name") in field_names}
    return (spec.get("name"), spec.get("implementation"), bool(spec.get("negate")), bool(spec.get("required")),
            tuple(sorted((k, _norm(v)) for k, v in f.items())))


def _norm(v: Any) -> Any:
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, list):
        return tuple(_norm(x) for x in v)
    return v


def cf_body(cf: dict) -> dict:
    specs = []
    for s in cf.get("specifications") or []:
        fields = s.get("fields") or {}
        flist = [{"name": k, "value": v} for k, v in fields.items()] if isinstance(fields, dict) else fields
        specs.append({"name": s["name"], "implementation": s["implementation"], "negate": bool(s.get("negate")),
                      "required": bool(s.get("required")), "fields": flist})
    return {"name": cf["name"], "includeCustomFormatWhenRenaming": bool(cf.get("includeCustomFormatWhenRenaming")),
            "specifications": specs}


def _cf_diff(guide_cf: dict, svc_cf: dict) -> list[dict]:
    det = []
    if svc_cf.get("name") != guide_cf["name"]:
        det.append({"field": "Name", "from": svc_cf.get("name"), "to": guide_cf["name"]})
    if bool(svc_cf.get("includeCustomFormatWhenRenaming")) != bool(guide_cf.get("includeCustomFormatWhenRenaming")):
        det.append({"field": "Include when renaming", "from": _yn(svc_cf.get("includeCustomFormatWhenRenaming")),
                    "to": _yn(guide_cf.get("includeCustomFormatWhenRenaming"))})
    gspecs = guide_cf.get("specifications") or []
    names = {k for s in gspecs for k in ((s.get("fields") or {}).keys() if isinstance(s.get("fields"), dict) else [])}
    want = {_spec_key(s) for s in gspecs}
    have = {_spec_key(s, names) for s in svc_cf.get("specifications") or []}
    if want != have:
        changed = sorted({k[0] for k in want ^ have if k[0]})
        det.append({"field": "Conditions changed", "to": ", ".join(changed[:8]) + (" …" if len(changed) > 8 else "")})
    return det


def _yn(v: Any) -> str:
    return "Yes" if v else "No"


def _walk_quality(items: list[dict]):
    for it in items:
        if it.get("quality"):
            yield it
        for sub in it.get("items") or []:
            if sub.get("quality"):
                yield sub


def _reverse(items: list[dict]) -> list[dict]:
    return [{**it, "items": _reverse(it.get("items") or [])} for it in reversed(items)]


def _find_quality(items: list[dict], name: str) -> dict | None:
    for it in _walk_quality(items):
        if it["quality"].get("name", "").lower() == name.lower():
            return it
    return None


def _find_group(items: list[dict], name: str) -> dict | None:
    for it in items:
        if not it.get("quality") and (it.get("name") or "").lower() == name.lower():
            return it
    return None


def organize(source: list[dict], wanted_cfg: list[dict]) -> tuple[list[dict], list[str]]:
    """Recyclarr's QualityItemOrganizer (sort 'top'). Both lists highest-first."""
    invalid: list[str] = []
    wanted: list[dict] = []
    for q in wanted_cfg:
        allowed = bool(q.get("allowed", True))
        if q.get("items"):
            existing = _find_group(source, q["name"])
            grp = copy.deepcopy(existing) if existing else {"name": q["name"], "items": [], "allowed": allowed}
            sub = []
            for n in q["items"]:
                src = _find_quality(source, n)
                if src is None:
                    invalid.append(n)
                else:
                    sub.append({**copy.deepcopy(src), "allowed": allowed, "items": []})
            grp.update(allowed=allowed, items=sub, quality=None)
            grp.pop("quality", None)
            wanted.append(grp)
        else:
            src = _find_quality(source, q["name"])
            if src is None:
                invalid.append(q["name"])
            else:
                wanted.append({**copy.deepcopy(src), "allowed": allowed, "items": []})

    def wanted_q(name: str | None) -> bool:
        return bool(name) and _find_quality(wanted, name) is not None

    unwanted: list[dict] = []
    for it in source:
        if it.get("quality"):
            if not wanted_q(it["quality"].get("name")):
                unwanted.append({**copy.deepcopy(it), "allowed": False})
            continue
        rest = [{**copy.deepcopy(x), "allowed": False} for x in it.get("items") or [] if not wanted_q((x.get("quality") or {}).get("name"))]
        if _find_group(wanted, it.get("name", "")):
            unwanted += rest
        else:
            unwanted.append({**copy.deepcopy(it), "allowed": False, "items": rest})
    flat = []
    for it in unwanted:
        if not it.get("quality") and len(it.get("items") or []) == 1:
            flat.append(it["items"][0])
        elif it.get("quality") or it.get("items"):
            flat.append(it)
    combined = wanted + flat
    ids = [it["id"] for it in combined if not it.get("quality") and isinstance(it.get("id"), int)]
    nxt = max([1000, *ids]) + 1
    for it in combined:
        if not it.get("quality") and not isinstance(it.get("id"), int):
            it["id"] = nxt
            nxt += 1
    return combined, invalid


def describe_items(items: list[dict]) -> str:
    parts = []
    for it in items:
        if not it.get("allowed"):
            continue
        if it.get("quality"):
            parts.append(it["quality"]["name"])
        else:
            parts.append(f"{it.get('name')} ({', '.join(x['quality']['name'] for x in it.get('items') or [])})")
    return ", ".join(parts) or "None"


def plan(guide: Guide, snap: Snapshot, sel: Selection, state: dict, name: str) -> Plan:
    svc = snap.service
    g = guide.svc(svc)
    sections = {k: Section(k) for k in ("customFormats", "qualityProfiles", "qualitySizes", "naming")}
    if not sel.profiles:
        sections.pop("qualityProfiles")
    if not sel.quality_size:
        sections.pop("qualitySizes")
    if sel.naming is None:
        sections.pop("naming")
    p = Plan(svc, name, sel, snap, sections)
    _plan_cfs(p, g, state)
    if sel.profiles:
        _plan_profiles(p, g, state)
    if sel.quality_size:
        _plan_sizes(p, g)
    if sel.naming is not None:
        _plan_naming(p, g)
    return p


def _plan_cfs(p: Plan, g: ServiceGuide, state: dict) -> None:
    sec = p.sections["customFormats"]
    wanted: dict[str, str] = {}
    for ps in p.sel.profiles:
        if ps.trash_id in g.profiles:
            wanted.update(profile_cfs(g, ps))
    by_id = {c["id"]: c for c in p.snap.cfs}
    by_name: dict[str, list[dict]] = {}
    for c in p.snap.cfs:
        by_name.setdefault(c["name"].lower(), []).append(c)
    stored: dict[str, int] = {k: int(v) for k, v in (state.get("cfs") or {}).items()}
    claimed: set[int] = set()
    for tid in sorted(wanted, key=lambda t: g.cfs[t]["name"].lower()):
        gcf = g.cfs[tid]
        svc_cf = by_id.get(stored.get(tid, -1))
        if svc_cf is None:
            matches = [c for c in by_name.get(gcf["name"].lower(), []) if c["id"] not in claimed]
            if len(matches) > 1:
                sec.outcomes.append(outcome("error", f"Several custom formats are named '{gcf['name']}'; rename or delete the extras", gcf["name"]))
                p.skipped_cfs.add(tid)
                continue
            svc_cf = matches[0] if matches else None
        if svc_cf is None:
            p.cf_ops.append({"op": "create", "trash_id": tid, "body": cf_body(gcf)})
            det = [{"field": "Conditions", "to": len(gcf.get("specifications") or [])}]
            if gcf.get("includeCustomFormatWhenRenaming"):
                det.append({"field": "Include when renaming", "from": None, "to": "Yes"})
            sec.changes.append({"action": "create", "name": gcf["name"], "details": det, "guide": True})
            continue
        claimed.add(svc_cf["id"])
        p.cf_ids[tid] = svc_cf["id"]
        diff = _cf_diff(gcf, svc_cf)
        if diff:
            p.cf_ops.append({"op": "update", "trash_id": tid, "id": svc_cf["id"], "body": {**cf_body(gcf), "id": svc_cf["id"]}})
            sec.changes.append({"action": "update", "name": gcf["name"], "details": diff, "guide": True})
        else:
            if stored.get(tid) != svc_cf["id"]:
                p.cf_ops.append({"op": "adopt", "trash_id": tid, "id": svc_cf["id"]})
            sec.unchanged += 1
    if p.sel.delete_unused:
        for tid, cid in stored.items():
            if tid not in wanted and cid in by_id and cid not in claimed:
                p.cf_deletes.append({"id": cid, "name": by_id[cid]["name"], "trash_id": tid})
                sec.changes.append({"action": "delete", "name": by_id[cid]["name"], "details": [
                    {"field": "Note", "note": "Added by ArrHub and no longer selected; its scores are removed from every profile"}]})


def _plan_profiles(p: Plan, g: ServiceGuide, state: dict) -> None:
    sec = p.sections["qualityProfiles"]
    stored = {k: int(v) for k, v in (state.get("profiles") or {}).items()}
    by_id = {x["id"]: x for x in p.snap.profiles}
    cf_names = {c["id"]: c["name"] for c in p.snap.cfs}
    planned_names = {op["trash_id"]: g.cfs[op["trash_id"]]["name"] for op in p.cf_ops if op["op"] == "create"}
    used: set[int] = set()
    for ps in p.sel.profiles:
        gp = g.profiles.get(ps.trash_id)
        if not gp:
            sec.outcomes.append(outcome("error", f"TRaSH profile {ps.trash_id} is no longer in the guide", ps.trash_id))
            continue
        name = (ps.name or gp["name"]).strip()
        cur = by_id.get(stored.get(ps.trash_id, -1))
        if cur is None:
            cur = next((x for x in p.snap.profiles if x["name"].lower() == name.lower() and x["id"] not in used), None)
        if cur is not None:
            used.add(cur["id"])
            p.profile_ids[ps.trash_id] = cur["id"]
        base = copy.deepcopy(cur if cur is not None else p.snap.schema)
        src_items = _reverse(base.get("items") or [])
        items, invalid = organize(src_items, gp.get("items") or [])
        for n in invalid:
            sec.outcomes.append(outcome("warning", f"Quality '{n}' isn't known to {p.service.title()}; skipped", name))
        body = {**base, "name": name, "upgradeAllowed": bool(gp.get("upgradeAllowed", True)), "items": _reverse(items)}
        for k in ("minFormatScore", "cutoffFormatScore", "minUpgradeFormatScore"):
            if k in gp and (k in base or cur is None):
                body[k] = gp[k]
        cutoff = gp.get("cutoff")
        target = _find_group(items, cutoff) if cutoff else None
        if target is None and cutoff:
            q = _find_quality(items, cutoff)
            target = {"id": q["quality"]["id"]} if q else None
        if target is not None:
            body["cutoff"] = target["id"]
        elif cutoff:
            sec.outcomes.append(outcome("warning", f"Cutoff '{cutoff}' isn't one of the allowed qualities", name))
        if p.service == "radarr" and gp.get("language"):
            lang = next((x for x in p.snap.languages if x.get("name", "").lower() == gp["language"].lower()), None)
            if lang:
                body["language"] = {"id": lang["id"], "name": lang["name"]}
        cfs = profile_cfs(g, ps)
        scores = {tid: ps.scores.get(tid, g.score(tid, gp.get("trash_score_set"))) for tid in cfs if tid not in p.skipped_cfs}
        p.profile_ops.append({"op": "update" if cur else "create", "trash_id": ps.trash_id, "id": cur["id"] if cur else None,
                              "body": body, "scores": scores})
        # ---- what changes, in words
        det: list[dict] = []
        old = cur or {}
        if cur is None or bool(old.get("upgradeAllowed")) != body["upgradeAllowed"]:
            det.append({"field": "Upgrades allowed", "from": _yn(old.get("upgradeAllowed")) if cur else None, "to": _yn(body["upgradeAllowed"])})
        if cutoff and (cur is None or old.get("cutoff") != body.get("cutoff")):
            det.append({"field": "Upgrade until quality", "from": _item_name(old.get("items") or [], old.get("cutoff")) if cur else None, "to": cutoff})
        for k, label in (("cutoffFormatScore", "Upgrade until score"), ("minFormatScore", "Minimum format score"),
                         ("minUpgradeFormatScore", "Minimum upgrade score")):
            if k in body and (cur is None or old.get(k) != body[k]):
                det.append({"field": label, "from": old.get(k) if cur else None, "to": body[k]})
        new_q, old_q = describe_items(items), describe_items(src_items) if cur else None
        if cur is None or new_q != old_q:
            det.append({"field": "Qualities", "from": old_q, "to": new_q})
        if "language" in body and (cur is None or (old.get("language") or {}).get("id") != body["language"]["id"]):
            det.append({"field": "Language", "from": (old.get("language") or {}).get("name") if cur else None, "to": body["language"]["name"]})
        cur_scores = {fi.get("format"): fi.get("score", 0) for fi in old.get("formatItems") or []}
        for tid, sc in sorted(scores.items(), key=lambda kv: g.cfs[kv[0]]["name"].lower()):
            cid = p.cf_ids.get(tid)
            before = cur_scores.get(cid) if cid is not None else None
            if before != sc and not (before in (None, 0) and sc == 0 and cur is not None and cid is not None):
                det.append({"field": f"Score: {planned_names.get(tid) or g.cfs[tid]['name']}", "from": before, "to": sc})
        wanted_ids = {p.cf_ids[t] for t in scores if t in p.cf_ids}
        resets = [(cf_names.get(fid, f"#{fid}"), s) for fid, s in cur_scores.items() if s and fid not in wanted_ids]
        for nm, s in sorted(resets):
            det.append({"field": f"Score: {nm}", "from": s, "to": 0, "note": "not part of this TRaSH profile"})
        if det:
            sec.changes.append({"action": "update" if cur else "create", "name": name, "details": det, "guide": True})
        else:
            sec.unchanged += 1


def _item_name(items: list[dict], iid: Any) -> str | None:
    for it in items:
        if not it.get("quality") and it.get("id") == iid:
            return it.get("name")
        for q in [it, *(it.get("items") or [])]:
            if q.get("quality") and q["quality"].get("id") == iid:
                return q["quality"]["name"]
    return None


def size_limits(service: str, version: tuple[int, ...]) -> tuple[float, float]:
    high, low, since = SIZE_LIMITS[service]
    return high if version >= since else low


def _plan_sizes(p: Plan, g: ServiceGuide) -> None:
    sec = p.sections["qualitySizes"]
    gs = g.sizes[p.sel.quality_size]  # validated
    max_lim, pref_lim = size_limits(p.service, p.snap.version)
    defs = {d.get("quality", {}).get("name", "").lower(): d for d in p.snap.definitions}

    def show(v: Any) -> Any:
        return "Unlimited" if v is None else _norm(v)

    for q in gs.get("qualities") or []:
        d = defs.get(q["quality"].lower())
        if d is None:
            sec.outcomes.append(outcome("warning", f"Quality '{q['quality']}' isn't known to {p.service.title()}; skipped", q["quality"]))
            continue
        mn = q.get("min", 0)
        mx = q.get("max")
        mx = None if mx is None or mx >= max_lim else mx
        pref = q.get("preferred")
        pref = None if pref is None or pref >= pref_lim else pref
        det = []
        for label, key, val in (("Minimum", "minSize", mn), ("Preferred", "preferredSize", pref), ("Maximum", "maxSize", mx)):
            curv = d.get(key)
            if curv is not None and key != "minSize" and curv >= (pref_lim if key == "preferredSize" else max_lim):
                curv = None
            if _norm(curv) != _norm(val):
                det.append({"field": label, "from": show(curv), "to": show(val)})
        if det:
            p.size_updates.append({**d, "minSize": mn, "preferredSize": pref, "maxSize": mx})
            sec.changes.append({"action": "update", "name": d.get("title") or q["quality"], "details": det, "guide": True})
        else:
            sec.unchanged += 1


def _plan_naming(p: Plan, g: ServiceGuide) -> None:
    sec = p.sections["naming"]
    cur = p.snap.naming
    body = dict(cur)
    det = []
    rf = RENAME_FIELD[p.service]
    if p.sel.naming and not cur.get(rf):
        body[rf] = True
        det.append({"field": "Rename files", "from": "No", "to": "Yes"})
    for k, key in (p.sel.naming or {}).items():
        api_field, label, _ = NAMING_FIELDS[p.service][k]
        val = _naming_value(g, p.service, k, key)
        if val is not None and cur.get(api_field) != val:
            body[api_field] = val
            det.append({"field": label, "from": cur.get(api_field), "to": val})
    if det:
        p.naming_body = body
        sec.changes.append({"action": "update", "name": "Settings", "details": det, "guide": True})
    else:
        sec.unchanged += 1


# ---- applying ---------------------------------------------------------------------------------
async def apply(c: BaseConnector, p: Plan, state: dict) -> dict:
    """Write the plan. Returns the instance result; updates ``state`` (trash_id -> service ids)."""
    api = c.api_prefix  # type: ignore[attr-defined]
    st_cfs = state.setdefault("cfs", {})
    st_prof = state.setdefault("profiles", {})
    secs = p.sections
    cf_sec = secs["customFormats"]
    ok = fail = 0
    for op in p.cf_ops:
        try:
            if op["op"] == "create":
                made = await c.request("POST", f"{api}/customformat", json=op["body"])
                p.cf_ids[op["trash_id"]] = made["id"]
                ok += 1
            elif op["op"] == "update":
                await c.request("PUT", f"{api}/customformat/{op['id']}", json=op["body"])
                ok += 1
            st_cfs[op["trash_id"]] = p.cf_ids.get(op["trash_id"], op.get("id"))
        except ConnectorError as e:
            fail += 1
            p.skipped_cfs.add(op["trash_id"])
            cf_sec.outcomes.append(outcome("error", f"{op['body']['name'] if 'body' in op else op['trash_id']}: {e.message}", op["trash_id"]))
    for tid, cid in p.cf_ids.items():
        st_cfs.setdefault(tid, cid)
    cf_sec.status = _status(ok, fail)

    if "qualityProfiles" in secs:
        ps = secs["qualityProfiles"]
        if fail and not ok and any(op["op"] in ("create", "update") for op in p.cf_ops):
            ps.status, ps.blocked_by = "blocked", "custom formats"
        else:
            all_cfs = await c.get(f"{api}/customformat")
            pok = pfail = 0
            for op in p.profile_ops:
                body = op["body"]
                by_id = {p.cf_ids[t]: s for t, s in op["scores"].items() if t in p.cf_ids and t not in p.skipped_cfs}
                body["formatItems"] = [{"format": cf["id"], "name": cf["name"], "score": by_id.get(cf["id"], 0)} for cf in all_cfs]
                try:
                    if op["op"] == "create":
                        body.pop("id", None)
                        made = await c.request("POST", f"{api}/qualityprofile", json=body)
                        st_prof[op["trash_id"]] = made["id"]
                    else:
                        await c.request("PUT", f"{api}/qualityprofile/{op['id']}", json={**body, "id": op["id"]})
                        st_prof[op["trash_id"]] = op["id"]
                    pok += 1
                except ConnectorError as e:
                    pfail += 1
                    ps.outcomes.append(outcome("error", f"{body['name']}: {e.message}", body["name"]))
            ps.status = _status(pok, pfail)

    if "qualitySizes" in secs and p.size_updates:
        ss = secs["qualitySizes"]
        try:
            await c.request("PUT", f"{api}/qualitydefinition/update", json=p.size_updates)
            ss.status = "succeeded"
        except ConnectorError as e:
            if e.status_code in (404, 405):
                sok = sfail = 0
                for d in p.size_updates:
                    try:
                        await c.request("PUT", f"{api}/qualitydefinition/{d['id']}", json=d)
                        sok += 1
                    except ConnectorError as e2:
                        sfail += 1
                        ss.outcomes.append(outcome("error", f"{d.get('title')}: {e2.message}", d.get("title")))
                ss.status = _status(sok, sfail)
            else:
                ss.status = "failed"
                ss.outcomes.append(outcome("error", e.message))

    if "naming" in secs and p.naming_body:
        ns = secs["naming"]
        try:
            nid = p.naming_body.get("id")
            await c.request("PUT", f"{api}/config/naming" + (f"/{nid}" if nid is not None else ""), json=p.naming_body)
            ns.status = "succeeded"
        except ConnectorError as e:
            ns.status = "failed"
            ns.outcomes.append(outcome("error", e.message))

    dok = dfail = 0
    for d in p.cf_deletes:
        try:
            await c.request("DELETE", f"{api}/customformat/{d['id']}", expect_json=False)
            st_cfs.pop(d["trash_id"], None)
            dok += 1
        except ConnectorError as e:
            if e.status_code == 404:
                st_cfs.pop(d["trash_id"], None)
                continue
            dfail += 1
            cf_sec.outcomes.append(outcome("error", f"Removing {d['name']}: {e.message}", d["name"]))
    if p.cf_deletes and dfail:
        cf_sec.status = "partial" if (ok or dok) else "failed"
    for s in secs.values():
        if s.status is None:
            s.status = "succeeded"
    return p.result()


def _status(ok: int, fail: int) -> str:
    if not fail:
        return "succeeded"
    return "partial" if ok else "failed"
