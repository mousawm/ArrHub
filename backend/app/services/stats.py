"""Statistics (D46): what is watched, by whom and when, and what the library is made of.

Nothing here is shown as zero when it isn't known: a number that couldn't be found out is None, and says why.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from ..connectors.base import ref
from ..db import Integration, Play
from . import crossapp
from .kv import kv_get
from .watching import MIN_SECONDS, PLAYERS, SINCE_KEY, aware, norm, watching

MONTHS = 12
AT_ONCE_S = 60       # titles that all say they were started within this of each other were marked, not watched
AT_ONCE_MIN = 3
WATCHED_SHARE = 0.7  # a movie or episode counts as watched from here on
TOP_TITLES = 10
NEVER_WATCHED = 100
ARRS = ("sonarr", "radarr")
QUALITIES = [(2160, "4K"), (1080, "1080p"), (720, "720p"), (1, "Below 720p"), (0, "Unknown")]


def zone(name: str | None) -> tzinfo:
    try:
        return ZoneInfo(name) if name else timezone.utc
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return timezone.utc


# ---- watching ---------------------------------------------------------------------------------------
def marked(plays: list[Play]) -> set[int]:
    """Plays that can't have been: several titles started at the same moment, because someone marked a whole season as watched."""
    out: set[int] = set()
    by_user: dict[tuple, list[Play]] = defaultdict(list)
    for p in plays:
        if p.source == "server" and p.started:
            by_user[(p.integration_id, p.user_id)].append(p)
    for ps in by_user.values():
        ps.sort(key=lambda p: p.started)
        run = [ps[0]]
        for p in [*ps[1:], None]:
            if p is not None and (p.started - run[-1].started).total_seconds() < AT_ONCE_S:
                run.append(p)
                continue
            if len(run) >= AT_ONCE_MIN:
                out |= {x.id for x in run}
            run = [p] if p is not None else []
    return out


def _spread(start: datetime, seconds: int, tz: tzinfo):
    """A play's time over the hours it ran through: (local time, seconds) for each."""
    at, left = start.astimezone(timezone.utc), min(seconds, 24 * 3600)
    while left > 0:
        local = at.astimezone(tz)
        take = min(left, 3600 - local.minute * 60 - local.second)
        yield local, take
        at, left = at + timedelta(seconds=take), left - take


def _bucket(d: datetime, unit: str) -> str:
    day = d.date()
    if unit == "year":
        return day.replace(month=1, day=1).isoformat()
    if unit == "month":
        return day.replace(day=1).isoformat()
    return (day - timedelta(days=day.weekday()) if unit == "week" else day).isoformat()


def _buckets(first: datetime, last: datetime, unit: str) -> list[str]:
    out, step = [], {"day": 1, "week": 7, "month": 32, "year": 367}[unit]
    d = datetime.fromisoformat(_bucket(first, unit)).date()
    while d <= last.date():
        out.append(d.isoformat())
        d += timedelta(days=step)  # goes past the end of a month or year, and back to its first day
        d = d.replace(day=1) if unit == "month" else d.replace(month=1, day=1) if unit == "year" else d
    return out


def _title_key(p: Play) -> str:
    return f"{'series' if p.kind == 'episode' else p.kind}:{norm(p.title)}" + (f":{p.year or ''}" if p.kind == "movie" else "")


def _ref(p: Play) -> dict | None:
    return None if p.kind == "other" else ref(p.kind, p.title, p.tmdb, p.tvdb, p.imdb, p.year)


def person_key(iid: int, user_id: str) -> str:
    return f"{iid}:{user_id}"


async def watched(db: Session, rows: list[Integration], days: int | None, tz_name: str | None, person: str | None, people: bool,
                  now: datetime | None = None) -> dict[str, Any]:
    """Everything about watching in a period: for everyone, or for one person."""
    players = [r for r in rows if r.type in PLAYERS]
    by_id = {r.id: r for r in players}
    if not players:
        return {"servers": []}
    await watching.ensure(players, timeout=25)
    now, tz = now or datetime.now(timezone.utc), zone(tz_name)
    everything = [p for p in db.query(Play).filter(Play.integration_id.in_(by_id)).all() if p.source == "server" or (p.seconds or 0) >= MIN_SECONDS]
    names, seen_at = _people(everything, by_id)
    if person:
        everything = [p for p in everything if person_key(p.integration_id, p.user_id) == person]
    by_hand = marked(everything)
    undated = [p for p in everything if p.started is None or p.id in by_hand]
    skip = {p.id for p in undated}
    dated = [p for p in everything if p.id not in skip]
    start = None
    if days:
        start = (now.astimezone(tz) - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        dated = [p for p in dated if aware(p.started) >= start]
    plays = dated if days else dated + undated  # what has no date can only count towards all time

    since = kv_get(db, SINCE_KEY)
    out: dict[str, Any] = {
        "servers": [{**crossapp.app_ref(r), "recording_since": since.get(str(r.id)), "synced": watching.synced[r.id].isoformat() if r.id in watching.synced else None,
                     "syncing": watching.syncing(r.id), "error": watching.errors.get(r.id), "keeps": "all" if r.type == "plex" else "last"} for r in players],
        "days": days, "history": bool(everything), "first": min((aware(p.started) for p in dated), default=None),
        "totals": _totals(plays, dated, undated if not days else [], names if not person else None),
        "over_time": _over_time(dated, start, now, tz, days), "hours": _hours(dated, tz), "streams": _streams(dated),
        "titles": _titles(dated, by_id, names if people and not person else None),
    }
    out["first"] = out["first"].isoformat() if out["first"] else None
    if people:
        out["people"] = _by_person(plays, skip, names, seen_at, by_id)
    return out


def _people(plays: list[Play], by_id: dict[int, Integration]) -> tuple[dict[str, str], dict[str, str | None]]:
    """Everyone with an account, and anyone who has one no more but watched something."""
    names: dict[str, str] = {person_key(p.integration_id, p.user_id): p.user_name for p in sorted(plays, key=lambda p: p.id)}
    seen: dict[str, str | None] = {}
    for iid in by_id:
        for v in watching.viewers.get(iid) or []:
            k = person_key(iid, str(v["id"]))
            names[k], seen[k] = v["name"] or "Someone", v.get("last_seen")
    return names, seen


def _seconds(plays: list[Play]) -> int:
    return sum(p.seconds or 0 for p in plays)


def _finished(plays: list[Play]) -> list[Play]:
    """One play for each movie or episode that was really watched, not just started."""
    units: dict[tuple, list[Play]] = defaultdict(list)
    for p in plays:
        units[(p.integration_id, p.user_id, p.unit)].append(p)
    out: dict[str, Play] = {}
    for ps in units.values():
        length = max((p.runtime or 0 for p in ps), default=0)
        if any(p.source == "server" for p in ps) or not length or _seconds(ps) >= WATCHED_SHARE * length:
            out.setdefault(ps[0].unit, ps[0])
    return list(out.values())


def _totals(plays: list[Play], dated: list[Play], undated: list[Play], names: dict[str, str] | None) -> dict[str, Any]:
    done = _finished(plays)
    return {"seconds": _seconds(dated), "timed_seconds": _seconds([p for p in dated if p.source == "seen"]), "plays": len(dated),
            "movies": sum(p.kind == "movie" for p in done), "episodes": sum(p.kind == "episode" for p in done),
            "shows": len({_title_key(p) for p in done if p.kind == "episode"}),
            "kinds": {k: _seconds([p for p in dated if p.kind == k]) for k in ("movie", "episode", "other")},
            "undated": len({(p.integration_id, p.user_id, p.unit) for p in undated}),
            "people": len({person_key(p.integration_id, p.user_id) for p in dated}) if names is not None else None, "accounts": len(names) if names is not None else None}


def _over_time(dated: list[Play], start: datetime | None, now: datetime, tz: tzinfo, days: int | None) -> dict[str, Any]:
    if not dated:
        return {"unit": "day", "points": []}
    first = start or min(aware(p.started) for p in dated).astimezone(tz)
    span = (now - first).days
    unit = "day" if span <= 31 else "week" if span <= 120 else "month" if span <= 3 * 366 else "year"
    points = {b: {"date": b, "movie": 0, "episode": 0, "other": 0} for b in _buckets(first, now.astimezone(tz), unit)}
    for p in dated:
        b = points.get(_bucket(aware(p.started).astimezone(tz), unit))
        if b:
            b[p.kind] += p.seconds or 0
    return {"unit": unit, "points": list(points.values())}


def _hours(dated: list[Play], tz: tzinfo) -> list[list[int]] | None:
    """Seconds watched for each weekday (Monday first) and hour."""
    if not dated:
        return None
    grid = [[0] * 24 for _ in range(7)]
    for p in dated:
        for local, s in _spread(aware(p.started), p.seconds or 0, tz):
            grid[local.weekday()][local.hour] += s
    return grid


def _streams(dated: list[Play]) -> dict[str, Any] | None:
    """How it was streamed and on what. Only known for what ArrHub saw playing."""
    seen = [p for p in dated if p.source == "seen"]
    if not seen:
        return None

    def by(name) -> list[dict[str, Any]]:
        groups: dict[str, list[Play]] = defaultdict(list)
        for p in seen:
            groups[name(p)].append(p)
        return sorted(({"key": k, "plays": len(ps), "seconds": _seconds(ps)} for k, ps in groups.items()), key=lambda x: (-x["seconds"], x["key"]))
    return {"plays": len(seen), "seconds": _seconds(seen), "methods": by(lambda p: p.method or "unknown"),
            "apps": by(lambda p: p.client or "Unknown app")[:8], "devices": by(lambda p: p.device or "Unknown device")[:8]}


def _titles(plays: list[Play], by_id: dict[int, Integration], names: dict[str, str] | None) -> list[dict[str, Any]]:
    groups: dict[str, list[Play]] = defaultdict(list)
    for p in plays:
        groups[_title_key(p)].append(p)
    ranked = sorted(groups.items(), key=lambda kv: (-_seconds(kv[1]), kv[0]))[:TOP_TITLES]
    out = []
    for key, ps in ranked:
        p = max(ps, key=lambda p: (bool(p.tmdb or p.tvdb), p.id))
        who = list(dict.fromkeys(person_key(x.integration_id, x.user_id) for x in sorted(ps, key=lambda x: -(x.seconds or 0))))
        out.append({"key": key, "title": p.title, "year": p.year if p.kind == "movie" else None, "kind": "series" if p.kind == "episode" else p.kind,
                    "image": crossapp.image_url(by_id[p.integration_id], p.image), "ref": _ref(p), "seconds": _seconds(ps),
                    "episodes": len({x.unit for x in ps}) if p.kind == "episode" else None, "viewers": len(who),
                    "people": [names.get(w, "Someone") for w in who] if names is not None else None})
    return out


def _by_person(plays: list[Play], skip: set[int], names: dict[str, str], seen_at: dict[str, str | None], by_id: dict[int, Integration]) -> list[dict[str, Any]]:
    groups: dict[str, list[Play]] = {k: [] for k in names}
    for p in plays:
        groups.setdefault(person_key(p.integration_id, p.user_id), []).append(p)
    several = len(by_id) > 1
    out = []
    for key, ps in groups.items():
        row, dated, done = by_id.get(int(key.split(":")[0])), [p for p in ps if p.id not in skip], _finished(ps)
        last = max(dated, key=lambda p: aware(p.started), default=None)
        out.append({"key": key, "name": names.get(key, "Someone"), "server": row.name if row and several else None, "last_seen": seen_at.get(key),
                    "seconds": _seconds(dated), "plays": len(dated), "movies": sum(p.kind == "movie" for p in done), "episodes": sum(p.kind == "episode" for p in done),
                    "last": {"title": last.title, "episode": last.episode, "at": aware(last.started).isoformat(), "ref": _ref(last)} if last else None})
    return sorted(out, key=lambda x: (-x["seconds"], x["name"].lower()))


# ---- library ----------------------------------------------------------------------------------------
def _months(now: datetime, tz: tzinfo) -> list[str]:
    d, out = now.astimezone(tz).date().replace(day=1), []
    for _ in range(MONTHS):
        out.append(d.isoformat())
        d = (d - timedelta(days=1)).replace(day=1)
    return out[::-1]


def _per_month(months: list[str], tz: tzinfo, movies: list[str] | None, others: list[str] | None, name: str) -> list[dict[str, Any]]:
    from .watching import when
    points = {m: {"date": m, "movies": None if movies is None else 0, name: None if others is None else 0} for m in months}
    for key, dates in (("movies", movies), (name, others)):
        for d in dates or []:
            t = when(d)
            m = points.get(t.astimezone(tz).date().replace(day=1).isoformat()) if t else None
            if m:
                m[key] += 1
    return list(points.values())


def _folder(path: str | None) -> str:
    """The library folder a title's own folder is in."""
    p = (path or "").rstrip("/\\")
    cut = max(p.rfind("/"), p.rfind("\\"))
    return p[:cut] if cut > 0 else p or "Unknown"


async def library(db: Session, rows: list[Integration], tz_name: str | None, now: datetime | None = None) -> dict[str, Any]:
    now, tz = now or datetime.now(timezone.utc), zone(tz_name)
    arrs = [r for r in rows if r.type in ARRS]
    seerrs = [r for r in rows if r.type == "seerr"]
    bazarrs = [r for r in rows if r.type == "bazarr"]
    months = _months(now, tz)
    since = f"{months[0]}T00:00:00Z"
    libs, errors = await crossapp.gather(arrs, lambda c: c.library(), timeout=20)
    imports, errs = await crossapp.gather([r for r, _ in libs], lambda c: c.imports_since(since), timeout=30)
    errors += errs
    subs, errs = await crossapp.gather(bazarrs, _subtitles)
    errors += errs

    def dates(found: list[tuple[Integration, list]], type_: str, pick=lambda x: x) -> list[str] | None:
        mine = [xs for r, xs in found if r.type == type_]
        return [d for xs in mine for d in (pick(x) for x in xs or []) if d] if mine else None
    out = {"apps": [crossapp.app_ref(r) for r in arrs], "disk": _disk(libs) if libs else None,
           "added": _per_month(months, tz, dates(libs, "radarr", lambda x: x.get("added")), dates(libs, "sonarr", lambda x: x.get("added")), "shows") if libs else None,
           "downloads": _per_month(months, tz, dates(imports, "radarr"), dates(imports, "sonarr"), "episodes") if imports else None,
           "subtitles": [{"app": crossapp.app_ref(r), **s} for r, s in subs] if subs else None,
           "bazarr": bool(bazarrs), "seerr": bool(seerrs)}
    out["unwatched"], out["requests"] = None, None
    players = [r for r in rows if r.type in PLAYERS]
    if players:
        await watching.ensure(players, timeout=25)
        silent = [r for r in players if r.id not in watching.titles]  # without every server's word, "nobody watched it" would be a guess
        if silent:
            errors += [{**crossapp.app_ref(r), "message": watching.errors.get(r.id) or "Still reading its watch history", "reasons": []} for r in silent]
        else:
            seen = _Watched(db, players)
            out["unwatched"] = _never_watched(libs, seen) if libs else None
            reqs, errs = await crossapp.gather(seerrs, lambda c: _requests(c, seen), timeout=30)
            errors += errs
            if reqs:
                out["requests"] = {k: sum(x[k] for _, x in reqs) for k in ("arrived", "watched")} | {
                    "waiting": [{**w, "image": crossapp.image_url(r, w["image"])} for r, x in reqs for w in x["waiting"]][:12]}
    out["players"] = [crossapp.app_ref(r) for r in players]
    out["errors"] = errors
    return out


def _disk(libs: list[tuple[Integration, list[dict]]]) -> dict[str, Any]:
    folders: dict[tuple, dict[str, Any]] = {}
    totals: dict[str, Any] = {"movies": None, "shows": None, "episodes": None, "size": 0}
    for row, items in libs:
        for k in ("movies",) if row.type == "radarr" else ("shows", "episodes"):
            totals[k] = totals[k] or 0
        for x in items:
            if not x.get("has_file"):
                continue
            size = x.get("size") or 0
            totals["size"] += size
            f = folders.setdefault((row.id, _folder(x.get("path"))), {"folder": _folder(x.get("path")), "app": crossapp.app_ref(row), "titles": 0, "size": 0})
            f["titles"] += 1
            f["size"] += size
            if row.type == "radarr":
                totals["movies"] += 1
            else:
                totals["shows"] += 1
                totals["episodes"] += x.get("have") or 0
    return {**totals, "folders": sorted(folders.values(), key=lambda f: -f["size"])}


class _Watched:
    """Whether anyone has watched, or at least started, a title; and whether a media server has it at all."""

    def __init__(self, db: Session, players: list[Integration]) -> None:
        self.played: set[str] = set()
        self.known: set[str] = set()
        for p in db.query(Play).filter(Play.integration_id.in_([r.id for r in players])).all():
            self.played |= self.keys("series" if p.kind == "episode" else p.kind, p.title, p.year, p.tmdb, p.tvdb, p.imdb)
        for r in players:
            for t in watching.titles.get(r.id, {}).values():
                self.known |= self.keys(t["kind"], t.get("title"), t.get("year"), t.get("tmdb"), t.get("tvdb"), t.get("imdb"))

    @staticmethod
    def keys(kind: str, title: str | None, year: Any, tmdb: Any, tvdb: Any, imdb: Any) -> set[str]:
        out = {f"{kind}:{n}:{v}" for n, v in (("tmdb", tmdb), ("tvdb", tvdb), ("imdb", imdb)) if v}
        return out | ({f"{kind}:title:{norm(title)}:{year or ''}"} if title else set())

    def state(self, keys: set[str]) -> bool | None:
        """True: watched. False: a server has it and nobody has. None: no server has it."""
        return True if keys & self.played else False if keys & self.known else None


def _never_watched(libs: list[tuple[Integration, list[dict]]], seen: _Watched) -> dict[str, Any]:
    items, missing, total = [], 0, 0
    for row, lib in libs:
        kind = "movie" if row.type == "radarr" else "series"
        for x in lib:
            if not x.get("has_file"):
                continue
            total += 1
            state = seen.state(seen.keys(kind, x.get("title"), x.get("year"), x.get("tmdb_id"), x.get("tvdb_id"), x.get("imdb_id")))
            if state is None:
                missing += 1
            elif not state:
                items.append({"key": f"{row.id}:{x['id']}", "title": x.get("title"), "year": x.get("year"), "kind": kind, "size": x.get("size") or 0, "added": x.get("added"),
                              "image": crossapp.image_url(row, x.get("poster")), "app": crossapp.app_ref(row),
                              "ref": ref(kind, x.get("title"), x.get("tmdb_id"), x.get("tvdb_id"), x.get("imdb_id"), x.get("year"))})
    items.sort(key=lambda i: -i["size"])
    return {"items": items[:NEVER_WATCHED], "count": len(items), "size": sum(i["size"] for i in items), "titles": total, "not_on_server": missing}


async def _subtitles(c: Any) -> dict[str, Any]:
    b = await c.get("/api/badges")
    return {"episodes": b.get("episodes"), "movies": b.get("movies")}


async def _requests(c: Any, seen: _Watched) -> dict[str, Any]:
    reqs = await c.arrived_requests()
    done, waiting = 0, []
    for q in reqs:
        kind = "movie" if q["type"] == "movie" else "series"
        if seen.state(seen.keys(kind, None, None, q["tmdb_id"], q["tvdb_id"], None)):
            done += 1
        else:
            waiting.append(q)
    # by id alone a show can be missed when the server knows it by other ids, so what's left is looked up by name too
    named, still = await c._enrich(waiting), []
    for q in named:
        kind = "movie" if q["type"] == "movie" else "series"
        if q.get("title") and seen.state(seen.keys(kind, q["title"], q.get("year"), None, None, None)):
            done += 1
        else:
            still.append({"title": q.get("title") or "Unknown title", "year": q.get("year"), "kind": kind, "image": q.get("poster"), "requested": q["created_at"],
                          "ref": ref(kind, q.get("title"), q["tmdb_id"], q["tvdb_id"], None, q.get("year"))})
    still.sort(key=lambda w: w["requested"] or "")
    return {"arrived": len(reqs), "watched": done, "waiting": still}


async def quality(rows: list[Integration]) -> dict[str, Any]:
    """Files by resolution. Apart from the rest, as Sonarr has to be asked for every show."""
    arrs = [r for r in rows if r.type in ARRS]
    ok, errors = await crossapp.gather(arrs, lambda c: c.file_qualities(), timeout=90)
    has = {t: any(r.type == t for r, _ in ok) for t in ARRS}
    out = []
    for least, label in QUALITIES:
        b: dict[str, Any] = {"label": label, "movies": 0 if has["radarr"] else None, "episodes": 0 if has["sonarr"] else None, "size": 0}
        above = min((q for q, _ in QUALITIES if q > least), default=10**6)
        for row, found in ok:
            for res, n in found.items():
                if least <= res < above:
                    b["movies" if row.type == "radarr" else "episodes"] += n["files"]
                    b["size"] += n["size"]
        if b["movies"] or b["episodes"]:
            out.append(b)
    return {"qualities": out if ok else None, "errors": errors}
