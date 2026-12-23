"""What needs attention right now: the list at the top of Home and the counts in the sidebar.

Alerts say what is worth a notification. This says what is wrong, so it also covers problems whose alert rule is off,
and it lists a problem once however many apps report it. Acknowledged and snoozed alerts stay out.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..db import Alert, Integration, KeyValue
from . import alerts
from .alerts import Candidate, load_rules, rule_for
from .poller import poller

# The most pressing kind first, within the same severity
ORDER = ("app_offline", "dependency", "import_stuck", "torrent_errored", "disk_full", "indexer_failing", "app_health", "subtitle_providers",
         "trash_sync", "brain", "host_ram", "guest_ram")
# Where a problem's button goes, when it isn't simply its app
ACTIONS = {"import_stuck": "Open queue", "torrent_errored": "Open queue", "guest_ram": "Open guests", "trash_sync": "Open sync history"}
# Sonarr, Radarr and Prowlarr each report the same failing indexers, by name
FAILING_INDEXERS = re.compile(r"^Indexers unavailable due to failures(?: for more than \d+ hours?)?:\s*(.+)$", re.IGNORECASE)
SAME_DISK = 0.005  # two apps measure the same disk moments apart, so what's free differs a little


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _names(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else f"{', '.join(xs[:-1])} and {xs[-1]}"


def _indexers(c: Candidate) -> list[str]:
    """The failing indexers this is about, without the " (Prowlarr)" that Prowlarr adds to the ones it syncs."""
    if c.data.get("indexer"):
        return [c.data["indexer"]]
    m = FAILING_INDEXERS.match(c.data.get("health") or "")
    return [re.sub(r"\s*\(Prowlarr\)$", "", n.strip()) for n in m.group(1).split(", ") if n.strip()] if m else []


def _current(db: Session, rows: list[Integration], rules: dict[str, dict], include_off: bool) -> tuple[list[tuple[Candidate, bool, datetime | None]], set[str]]:
    """(problem, whether its rule is off, since when) for everything wrong now, and the indexers someone acknowledged."""
    now = datetime.now(timezone.utc)
    open_rows = {a.fingerprint: a for a in db.query(Alert).filter(Alert.resolved_at.is_(None)).all()}
    checked = [r for r in rows if r.id in poller.cache]
    live = alerts.evaluate(checked, poller.cache, poller.summaries, rules)
    ids, checked_ids = {r.id for r in rows}, {r.id for r in checked}
    known = {c.fingerprint for c in live}
    for a in open_rows.values():  # what isn't read from the apps, and apps that weren't checked yet since ArrHub started
        if a.fingerprint not in known and (a.integration_id is None or (a.integration_id in ids and a.integration_id not in checked_ids)):
            live.append(Candidate(a.fingerprint, a.severity, a.category, a.title, a.message or "", a.link or "", a.integration_id))
    out, quiet = [], set()
    for c in live:
        rule = rules.get(rule_for(c.fingerprint) or "", {})
        off, a = not rule.get("enabled", True), open_rows.get(c.fingerprint)
        if a and (a.acknowledged_at or (a.snoozed_until and _aware(a.snoozed_until) > now)):
            quiet.update(_indexers(c))
            continue
        if off and not include_off:
            continue
        if not off and not a and rule.get("duration"):  # held back until it has lasted long enough
            continue
        # an app that has an update isn't a problem, though Prowlarr and co. call it a warning
        if c.severity in ("error", "warning") and c.data.get("source") != "UpdateCheck":
            out.append((c, off, _aware(a.first_seen) if a else None))
    return out, quiet


def _merge(found: list[tuple[Candidate, bool, datetime | None]], quiet: set[str]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for c, off, since in found:
        rule = rule_for(c.fingerprint) or ""
        names = _indexers(c)
        if names:
            names = [n for n in names if n not in quiet]
            if not names:
                continue
            key, rule = "indexers", "indexer_failing"
        elif c.data.get("total"):
            d = c.data
            key = next((k for k, g in groups.items() if g["disk"] and g["disk"]["total"] == d["total"]
                        and abs(g["disk"]["free"] - d["free"]) <= (0 if c.integration_id in g["ids"] else SAME_DISK * d["total"])), c.fingerprint)
        elif c.subject and rule in ("app_health", "dependency"):
            key = f"{rule}:{c.subject.lower()}"
        else:
            key = c.fingerprint
        g = groups.setdefault(key, {"key": key, "rule": rule, "items": [], "ids": [], "names": [], "disk": c.data if c.data.get("total") else None,
                                    "severity": c.severity, "off": True, "since": None})
        g["items"].append(c)
        if c.integration_id and c.integration_id not in g["ids"]:
            g["ids"].append(c.integration_id)
        g["names"] += [n for n in names or [c.data.get("label")] if n and n not in g["names"]]
        g["off"] = g["off"] and off
        g["severity"] = min(g["severity"], c.severity, key=lambda s: alerts.SEVERITY_RANK.get(s, 3))
        if since and (g["since"] is None or since < g["since"]):
            g["since"] = since
    return list(groups.values())


def _words(g: dict[str, Any]) -> tuple[str, str]:
    """What's wrong, and what else there is to know. The apps are listed next to it, so the title doesn't name them again."""
    first, names = g["items"][0], g["names"]
    if g["key"] == "indexers":
        if len(names) == 1:
            return f"Indexer {names[0]} is failing", next((c.message for c in g["items"] if c.data.get("indexer")), "")
        return f"{len(names)} indexers are failing", _names(names)
    if g["disk"]:
        title = (first.subject or first.title) if len(names) == 1 else f"The disk with {_names(names)} is {first.data['used']:.0f}% full"
        return title, first.message
    return first.subject or first.title, "" if first.data.get("health") else first.message


def _action(g: dict[str, Any], apps: list[dict]) -> dict[str, Any]:
    first, app = g["items"][0], apps[0] if apps else None
    if g["rule"] == "app_offline" and app:
        return {"label": "Check connection", "href": f"/settings/integrations?edit={app['id']}"}
    if g["key"] == "indexers" and app:
        return {"label": "Open indexers", "href": f"/app/{app['id']}/indexers"} if app["type"] == "prowlarr" else {"label": f"Open {app['name']}", "href": f"/app/{app['id']}"}
    if first.link.startswith(("https://", "http://")):
        return {"label": "How to fix", "href": first.link}
    if g["rule"] in ACTIONS:
        return {"label": ACTIONS[g["rule"]], "href": first.link}
    if g["rule"] == "brain":
        return {"label": "Open lists" if first.link.endswith("/lists") else "Open log", "href": first.link}
    to = next((a for a in g["all_apps"] if first.link == f"/app/{a['id']}"), app)  # "can't search: Prowlarr is offline" is fixed in Prowlarr
    return {"label": f"Open {to['name']}" if to else "Open", "href": first.link if first.link.startswith("/") else "/notifications"}


def attention(db: Session, rows: list[Integration], user_id: int) -> dict[str, Any]:
    """{"items": every problem once, worst first; "rules_off": how many alert rules are off}. `rows` are the enabled apps."""
    pref = db.get(KeyValue, f"user:{user_id}:home_settings")
    include_off = ((pref.value if pref else None) or {}).get("show_unalerted", True) is not False
    rules = load_rules(db)
    all_apps = [{"id": r.id, "name": r.name, "type": r.type} for r in rows]
    groups = _merge(*_current(db, rows, rules, include_off))
    groups.sort(key=lambda g: (alerts.SEVERITY_RANK[g["severity"]], ORDER.index(g["rule"]) if g["rule"] in ORDER else len(ORDER), -(g["disk"] or {}).get("used", 0)))
    items = []
    for g in groups:
        g["all_apps"] = all_apps
        apps = [a for a in all_apps if a["id"] in g["ids"]]
        if g["key"] == "indexers":  # they are managed in Prowlarr
            apps.sort(key=lambda a: a["type"] != "prowlarr")
        title, detail = _words(g)
        items.append({"key": g["key"], "severity": g["severity"], "title": title, "detail": detail, "apps": apps, "action": _action(g, apps),
                      "since": g["since"], "unalerted": g["off"], "rule": g["rule"]})
    return {"items": items, "rules_off": sum(1 for r in rules.values() if not r.get("enabled", True))}


def per_app(items: list[dict[str, Any]]) -> dict[int, int]:
    """How many of the problems each app has a part in."""
    return dict(Counter(a["id"] for i in items for a in i["apps"]))
