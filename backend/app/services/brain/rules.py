"""What the Brain knows how to do (D41).

A rule looks at every app at once and returns proposals. It never acts on its own: the engine either shows a proposal
(mode "ask") or carries it out (mode "auto"). Proposals are made from live data right before they run, so an old
suggestion can't act on something that has changed since.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ...connectors.base import ConnectorError
from ...db import Integration
from ..crossapp import APP_TIMEOUT_S, _run, _usable, gather, image_url
from ..owners import category_owners, guess_owner
from ..poller import poller
from .log import Memory, aware

GB = 1024**3


@dataclass
class Param:
    key: str
    label: str
    type: str  # number | bool | select
    default: Any
    unit: str = ""
    min: float = 0
    max: float = 10000
    step: float = 1
    help: str = ""
    options: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Proposal:
    rule: str
    fingerprint: str
    title: str    # what it's about
    action: str   # what will be done, in words
    reason: str   # why
    run: Callable[[], Awaitable[Any]]
    integration_id: int | None = None
    data: dict[str, Any] = field(default_factory=dict)
    once: bool = False  # never again after it was done (batches carry their time slot in the fingerprint)


class Context:
    """One look at every app, shared by all rules of a run. Loaded on first use."""

    def __init__(self, rows: list[Integration], protect: dict[str, list[str]]) -> None:
        self.rows = [r for r in rows if r.enabled]
        self.protect = {k: [str(x).strip().lower() for x in v if str(x).strip()] for k, v in protect.items()}
        self.now = datetime.now(timezone.utc)
        self.notes: list[dict[str, Any]] = []
        self.watching: list[dict[str, Any]] = []
        self._cache: dict[str, asyncio.Task] = {}
        self._errors: set[int] = set()

    def note(self, rule: str, text: str, row: Integration | None = None, queue: int | None = None) -> None:
        """Something worth knowing about a run. `queue`: the rule only waits for that many downloads, so nothing is wrong."""
        n = {"rule": rule, "text": text, "app_id": row.id if row else None, **({"queue": queue, "app": row.name} if queue is not None and row else {})}
        if n not in self.notes:
            self.notes.append(n)

    def of(self, *types: str) -> list[Integration]:
        return [r for r in self.rows if r.type in types]

    async def _once(self, key: str, load: Callable[[], Awaitable[Any]]) -> Any:
        if key not in self._cache:
            self._cache[key] = asyncio.create_task(load())
        return await self._cache[key]

    async def call(self, row: Integration, fn: Callable[[Any], Awaitable[Any]], timeout: float = 20) -> Any:
        return await _run(row, fn, timeout)

    async def _many(self, types: tuple[str, ...], op: str, fn: Callable[[Any], Awaitable[Any]], timeout: float = APP_TIMEOUT_S * 2) -> dict[int, Any]:
        rows = self.of(*types)
        ok, errors = await gather([r for r in rows if _usable(r, op)], fn, timeout)
        for e in errors:
            self._errors.add(e["id"])
        return {r.id: v for r, v in ok}

    async def queues(self) -> dict[int, list[dict]]:
        """integration id → queue items. An app that didn't answer has no entry."""
        async def load() -> dict[int, list[dict]]:
            got = await self._many(("sonarr", "radarr"), "queue", lambda c: c.queue())
            return {i: q["items"] for i, q in got.items()}
        return await self._once("queues", load)

    async def torrents(self) -> dict[int, dict]:
        return await self._once("torrents", lambda: self._many(("qbittorrent",), "downloads", lambda c: c.downloads()))

    async def owners(self, client: Integration) -> dict[str, dict]:
        return await self._once(f"owners:{client.id}", lambda: category_owners(client))

    def protected(self, t: dict[str, Any]) -> str | None:
        tag = next((x for x in t.get("tags") or [] if x.lower() in self.protect.get("tags", [])), None)
        if tag:
            return f"Tagged “{tag}”"
        if (t.get("category") or "").lower() in self.protect.get("categories", []) and t.get("category"):
            return f"Category “{t['category']}” is protected"
        host = (t.get("tracker") or "").lower()
        if host and any(host == x or host.endswith("." + x) for x in self.protect.get("trackers", [])):
            return f"Tracker {host} is protected"
        return None


def read_only(row: Integration) -> bool:
    return bool((row.options or {}).get("read_only"))


def hours_since(ts: str | datetime | None, now: datetime) -> float | None:
    if not ts:
        return None
    dt = ts if isinstance(ts, datetime) else datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return (now - aware(dt)).total_seconds() / 3600


def duration(h: float | None) -> str:
    if h is None:
        return "an unknown time"
    if h < 1:
        return f"{max(1, round(h * 60))} min"
    if h < 48:
        return f"{round(h)} hour{'s' if round(h) != 1 else ''}"
    return f"{round(h / 24)} days"


def size_text(n: float | None) -> str:
    if not n:
        return ""
    return f"{n / GB:.1f} GB" if n >= GB else f"{n / 1024**2:.0f} MB"


async def privacy(ctx: Context, client: Integration, t: dict[str, Any]) -> bool | None:
    if t.get("private") is not None:
        return t["private"]
    try:
        return await ctx.call(client, lambda c: c.is_private(t["id"]))
    except (ConnectorError, TimeoutError):
        return None


def _count(n: int, word: str, plural: str | None = None) -> str:
    return f"{n} {word if n == 1 else plural or word + 's'}"


class Rule:
    id: str
    label: str
    summary: str
    needs: list[tuple[str, ...]]        # every group needs one of its app types
    default_mode = "ask"
    destructive = False
    params: list[Param] = []

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        raise NotImplementedError


# ---- 1. remove torrents once they're imported and have seeded enough --------------------------------
class Cleanup(Rule):
    id = "cleanup"
    label = "Remove finished torrents"
    summary = "Deletes a torrent and its files once Sonarr or Radarr has imported it and it has seeded enough. Your library keeps its own copy."
    needs = [("qbittorrent",), ("sonarr", "radarr")]
    destructive = True
    params = [
        Param("ratio", "Ratio reached", "number", 1.0, "×", 0, 100, 0.1, "0 ignores the ratio."),
        Param("hours", "Seeded for", "number", 168, "hours", 0, 8760, 1, "0 ignores the time. 168 hours is a week."),
        Param("match", "Remove when", "select", "any", options=[("any", "Either is reached"), ("both", "Both are reached")]),
        Param("private", "Private trackers", "select", "keep", options=[("keep", "Never remove"), ("same", "Same limits")],
              help="Private trackers often punish early removal. Torrents ArrHub can't identify count as private."),
        Param("files", "Delete the downloaded files too", "bool", True, help="Library files are never touched. Files another torrent still uses are kept."),
    ]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        torrents, queues = await ctx.torrents(), await ctx.queues()
        arrs = ctx.of("sonarr", "radarr")
        out: list[Proposal] = []
        sem = asyncio.Semaphore(6)
        for client in ctx.of("qbittorrent"):
            data = torrents.get(client.id)
            if data is None:
                ctx.note(self.id, f"{client.name} didn't answer, so its torrents weren't checked", client)
                continue
            owners = await ctx.owners(client)
            done = [t for t in data["items"] if t["progress"] >= 100 and t["group"] in ("seeding", "completed", "queued", "paused")]
            by_path: dict[str, int] = {}
            for t in data["items"]:
                if t.get("content_path"):
                    by_path[t["content_path"]] = by_path.get(t["content_path"], 0) + 1

            async def look(t: dict[str, Any]) -> Proposal | None:
                async with sem:
                    return await self._one(ctx, cfg, client, t, owners, arrs, queues, by_path)
            out += [p for p in await asyncio.gather(*(look(t) for t in done)) if p]
        return out

    def _limits(self, t: dict[str, Any], cfg: dict[str, Any], now: datetime) -> tuple[bool, str, float]:
        """(reached?, words, progress 0–100)"""
        ratio, need_r, need_h = t.get("ratio") or 0, float(cfg["ratio"]), float(cfg["hours"])
        h = (t["seeding_time"] / 3600) if t.get("seeding_time") is not None else hours_since(t.get("completed"), now) or 0
        checks = [c for c in ((need_r, ratio >= need_r, min(1, ratio / need_r) if need_r else 1), (need_h, h >= need_h, min(1, h / need_h) if need_h else 1)) if c[0]]
        words = f"ratio {ratio:g}" + (f" (goal {need_r:g})" if need_r else "") + f", seeded {duration(h)}" + (f" (goal {duration(need_h)})" if need_h else "")
        if not checks:
            return True, words, 100
        ok = all(c[1] for c in checks) if cfg["match"] == "both" else any(c[1] for c in checks)
        prog = (min if cfg["match"] == "both" else max)(c[2] for c in checks)
        return ok, words, round(prog * 100)

    async def _one(self, ctx: Context, cfg: dict, client: Integration, t: dict, owners: dict, arrs: list[Integration], queues: dict, by_path: dict[str, int]) -> Proposal | None:
        reached, words, prog = self._limits(t, cfg, ctx.now)
        row = {"id": t["id"], "client_id": client.id, "client": client.name, "name": t["name"], "size": t["size"], "category": t["category"], "ratio": t["ratio"],
               "seeded_hours": round(t["seeding_time"] / 3600, 1) if t.get("seeding_time") is not None else None, "progress": prog, "title": None, "image": None, "timeline": None}

        def keep(state: str, why: str) -> None:
            ctx.watching.append({**row, "state": state, "why": why})

        if why := ctx.protected(t):
            return keep("protected", why)
        owner = owners.get((t["category"] or "").lower()) or (guess_owner(t["category"], arrs) if t["category"] else None)
        asked = [a for a in arrs if not owner or a.id == owner["integration_id"]]
        waiting = None
        for a in arrs:
            if a.id not in queues:
                if a in asked:
                    return keep("unknown", f"{a.name} didn't answer, so the import can't be confirmed")
                continue
            q = next((q for q in queues[a.id] if (q.get("download_id") or "").lower() == t["id"] and q.get("tracked_state") != "imported"), None)
            if q:
                waiting = a.name
        if waiting:
            return keep("importing", f"Still in {waiting}'s queue, not imported yet")
        ev, app = None, None
        for a in asked:
            try:
                got = await evidence(ctx, a, t["id"])
            except (ConnectorError, TimeoutError):
                return keep("unknown", f"{a.name}'s history couldn't be read")
            if got["known"]:
                ev, app = got, a
                break
        if not ev or not (ev["imported"] or ev["ignored"]):
            return keep("not_imported", "No app says it imported this, so it's left alone" if not ev else f"{app.name} grabbed it but hasn't imported it")
        row |= {"title": ev["title"], "image": image_url(app, ev["image"]), "timeline": ev["timeline"]}
        if not reached:
            return keep("seeding", words[0].upper() + words[1:])
        private = await privacy(ctx, client, t) if cfg["private"] == "keep" else False
        if private is not False:
            return keep("protected", "Private tracker" if private else "ArrHub can't tell whether the tracker is private")
        if read_only(client):
            ctx.note(self.id, f"{client.name} is read-only, so nothing is removed there", client)
            return keep("ready", f"{client.name} is read-only")
        # Never delete files the library or another torrent is still using.
        cp = (t.get("content_path") or "").rstrip("/")
        shared = bool(cp) and by_path.get(t["content_path"], 0) > 1
        in_place = ev["in_place"] or (bool(cp) and any(p == cp or p.startswith(cp + "/") for p in ev["paths"]))
        files = bool(cfg["files"]) and not shared and not in_place
        action = "Remove the torrent and its files" if files else "Remove the torrent, keep the files"
        why = f"Imported by {app.name}" if ev["imported"] else f"{app.name} was told to ignore it"
        note = " Another torrent uses the same files." if shared and cfg["files"] else " The library uses these files directly." if in_place and cfg["files"] else ""
        keep("ready", words[0].upper() + words[1:])

        async def run() -> None:
            await ctx.call(client, lambda c: c.download_action("delete", [t["id"]], files))
            poller.poke(client.id)
        return Proposal(self.id, f"cleanup:{client.id}:{t['id']}", ev["title"] or t["name"], action, f"{why}; {words}.{note}", run, client.id,
                        {"size": t["size"] if files else None, "image": row["image"], "timeline": ev["timeline"], "details": [t["name"]], "app": client.name})


async def evidence(ctx: Context, arr: Integration, download_id: str) -> dict[str, Any]:
    """Import history of one download. A confirmed import never changes, so it's remembered for a day."""
    memo = poller.memo.setdefault(arr.id, {})
    key = f"evidence:{download_id}"
    hit = memo.get(key)
    import time
    if hit and time.monotonic() - hit[0] < (86400 if hit[1]["imported"] else 600):
        return hit[1]
    got = await ctx.call(arr, lambda c: c.import_evidence(download_id))
    memo[key] = (time.monotonic(), got)
    return got


# ---- 2. replace downloads that will never finish ------------------------------------------------------
class Stuck(Rule):
    id = "stuck"
    label = "Replace stuck downloads"
    summary = "Gives up on torrents that make no progress, blocklists the release and has Sonarr or Radarr look for another one."
    needs = [("qbittorrent",), ("sonarr", "radarr")]
    destructive = True
    params = [
        Param("stalled_hours", "No progress for", "number", 12, "hours", 1, 720, 1),
        Param("metadata_hours", "No metadata for", "number", 2, "hours", 1, 720, 1, "Magnet links that never find anyone to talk to."),
        Param("private", "Private trackers", "select", "keep", options=[("keep", "Never remove"), ("same", "Same limits")]),
    ]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        torrents, queues = await ctx.torrents(), await ctx.queues()
        out: list[Proposal] = []
        for client in ctx.of("qbittorrent"):
            data = torrents.get(client.id)
            if data is None:
                continue
            prefix = f"stuck:{client.id}:"
            known = Memory.like(prefix)
            open_ = [t for t in data["items"] if t["progress"] < 100]
            active = [t for t in open_ if t["group"] in ("downloading", "stalled")]
            # A dropped VPN or router stalls everything at once. That isn't the torrents' fault, so start counting again.
            offline = data.get("connection") == "disconnected"
            all_stalled = len(active) >= 4 and all(t["group"] == "stalled" for t in active)
            if offline or all_stalled:
                Memory.drop(*known)
                ctx.note(self.id, f"{client.name} has no connection, so nothing counts as stuck" if offline
                         else f"Everything in {client.name} is stalled at once, which looks like a network problem. Nothing is given up on.", client)
                continue
            alive = set()
            for t in active:
                meta = "metaDL" in str(t.get("state") or "") or t.get("state") == "forcedMetaDL"
                if t["group"] != "stalled" and not meta:
                    continue
                key = prefix + t["id"]
                alive.add(key)
                old = known.get(key)
                moved = old is None or old.data.get("downloaded") != t.get("downloaded") or old.data.get("meta") != meta
                mem = Memory.put(key, {"downloaded": t.get("downloaded"), "meta": meta}, restart=moved)
                stuck_h = hours_since(mem.first, ctx.now) or 0
                if stuck_h < float(cfg["metadata_hours" if meta else "stalled_hours"]) or ctx.protected(t):
                    continue
                if p := await self._replace(ctx, cfg, client, t, queues, meta, stuck_h):
                    out.append(p)
            Memory.drop(*(k for k in known if k not in alive))
        return out

    async def _replace(self, ctx: Context, cfg: dict, client: Integration, t: dict, queues: dict, meta: bool, stuck_h: float) -> Proposal | None:
        for a in ctx.of("sonarr", "radarr"):
            items = [q for q in queues.get(a.id) or [] if (q.get("download_id") or "").lower() == t["id"]]
            if not items:
                continue
            if read_only(a):
                ctx.note(self.id, f"{a.name} is read-only, so stuck downloads stay", a)
                return None
            if cfg["private"] == "keep" and await privacy(ctx, client, t) is not False:
                return None
            ids = [q["id"] for q in items]

            async def run() -> None:
                await ctx.call(a, lambda c: c.queue_remove(ids, True, True, False))
                Memory.drop(f"stuck:{client.id}:{t['id']}")
                poller.poke(a.id)
                poller.poke(client.id)
            what = "never found its metadata" if meta else f"stopped at {t['progress']:g}%"
            return Proposal(self.id, f"stuck:{client.id}:{t['id']}", items[0]["media_title"], "Remove it, blocklist the release and search for another",
                            f"The download {what} and hasn't moved for {duration(stuck_h)}.", run, a.id,
                            {"details": [t["name"]], "image": image_url(a, items[0].get("image")), "timeline": items[0].get("timeline"), "app": a.name})
        return None


# ---- 3. clear imports that can't work --------------------------------------------------------------------
DANGEROUS = re.compile(r"potentially dangerous|executable file", re.I)
EMPTY = re.compile(r"no files found are eligible", re.I)
NOT_BETTER = re.compile(r"not an? .{0,60}upgrade|not a preferred word upgrade", re.I)


class Imports(Rule):
    id = "imports"
    label = "Clear dead imports"
    summary = "Deals with finished downloads that can't be imported: fakes and empty ones are replaced, ones you already have in better quality are let go."
    needs = [("sonarr", "radarr")]
    destructive = True
    params = [Param("hours", "Wait before giving up", "number", 3, "hours", 0, 168, 1, "Downloads with dangerous files are removed right away.")]

    @staticmethod
    def judge(messages: list[str]) -> str | None:
        """dangerous | empty | not_better, or None when a person should decide (e.g. an unclear match)."""
        msgs = [m for m in messages if m]
        if any(DANGEROUS.search(m) for m in msgs):
            return "dangerous"
        if msgs and all(EMPTY.search(m) for m in msgs):
            return "empty"
        if msgs and all(NOT_BETTER.search(m) for m in msgs):
            return "not_better"
        return None

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        out = []
        for a in ctx.of("sonarr", "radarr"):
            groups: dict[str, list[dict]] = {}
            for q in (await ctx.queues()).get(a.id) or []:
                if q.get("tracked_state") in ("importPending", "importBlocked", "importFailed") and q.get("attention"):
                    groups.setdefault(q.get("download_id") or f"q{q['id']}", []).append(q)
            prefix = f"import:{a.id}:"
            known = Memory.like(prefix)
            Memory.drop(*(k for k in known if k[len(prefix):] not in groups))
            for did, items in groups.items():
                verdict = self.judge([m for q in items for m in q.get("messages") or []])
                if not verdict:
                    continue
                mem = Memory.put(prefix + did, {})
                waited = hours_since(mem.first, ctx.now) or 0
                if verdict != "dangerous" and waited < float(cfg["hours"]):
                    continue
                if read_only(a):
                    ctx.note(self.id, f"{a.name} is read-only, so dead imports stay", a)
                    continue
                out.append(self._proposal(ctx, a, did, items, verdict))
        return out

    def _proposal(self, ctx: Context, a: Integration, did: str, items: list[dict], verdict: str) -> Proposal:
        ids = [q["id"] for q in items]
        let_go = verdict == "not_better"

        async def run() -> None:
            # "Not better": only the app lets go of it. The torrent keeps seeding until the cleanup rule's limits are met.
            await ctx.call(a, lambda c: c.queue_remove(ids, not let_go, not let_go, let_go))
            Memory.drop(f"import:{a.id}:{did}")
            poller.poke(a.id)
        action, why = {
            "dangerous": ("Remove it, blocklist the release and search for another", "It contains an executable or other dangerous file"),
            "empty": ("Remove it, blocklist the release and search for another", "The app found no video in it that it could import"),
            "not_better": ("Take it off the queue and let it seed", "You already have this in the same or better quality"),
        }[verdict]
        return Proposal(self.id, f"import:{a.id}:{did}", items[0]["media_title"], action, f"{why}.", run, a.id,
                        {"details": [items[0]["release"]], "image": image_url(a, items[0].get("image")), "timeline": items[0].get("timeline"), "app": a.name})


# ---- 4. keep looking for what's missing --------------------------------------------------------------------
class Search(Rule):
    id = "search"
    label = "Keep looking for missing titles"
    summary = "Searches for a few missing movies, episodes or seasons at a time, so your indexers aren't flooded."
    needs = [("sonarr", "radarr")]
    params = [
        Param("batch", "Titles per app each time", "number", 5, "", 1, 50, 1),
        Param("every_hours", "Every", "number", 6, "hours", 1, 168, 1),
        Param("cooldown_days", "Search the same title again after", "number", 14, "days", 1, 365, 1),
        Param("max_queue", "Skip while an app has more than", "number", 20, "downloads", 1, 1000, 1),
        Param("upgrades", "Also look for better quality", "bool", False, help="Titles below their profile's cutoff."),
    ]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        out = []
        every = max(1, int(cfg["every_hours"]))
        slot = int(ctx.now.timestamp() // (every * 3600))
        for a in ctx.of("sonarr", "radarr"):
            queue = (await ctx.queues()).get(a.id)
            if queue is None or read_only(a):
                continue
            if len(queue) > int(cfg["max_queue"]):
                ctx.note(self.id, f"{a.name} already has {len(queue)} downloads, so nothing new is searched for", a, queue=len(queue))
                continue
            run_key = f"search-run:{a.id}"
            last, sweep = Memory.get(run_key), Memory.get(f"search-all:{a.id}")
            if last and (hours_since(last.last, ctx.now) or 0) < every * 0.98:
                continue
            if sweep and (hours_since(sweep.last, ctx.now) or 0) < SWEEP_REST_H:
                continue
            try:
                units = await ctx.call(a, lambda c: c.wanted_units(bool(cfg["upgrades"])), 40)
            except (ConnectorError, TimeoutError):
                ctx.note(self.id, f"{a.name} couldn't list what's missing", a)
                continue
            busy = {q.get("media_id") for q in queue}
            prefix = f"searched:{a.id}:"
            mine = Memory.like(prefix)
            cool = float(cfg["cooldown_days"]) * 24

            def ready(u: dict) -> bool:
                m = mine.get(prefix + u["key"])
                times = [h for h in (hours_since(m.last, ctx.now) if m else None, hours_since(u.get("last"), ctx.now)) if h is not None]
                return min(times, default=1e9) >= cool and (u.get("series_id") or u["ids"][0]) not in busy
            pick = sorted((u for u in units if ready(u)), key=lambda u: (u["what"] != "missing", u.get("last") or ""))[:int(cfg["batch"])]
            if not pick:
                continue
            out.append(self._proposal(ctx, a, pick, slot, prefix, run_key, len(units)))
        return out

    def _proposal(self, ctx: Context, a: Integration, pick: list[dict], slot: int, prefix: str, run_key: str, total: int) -> Proposal:
        async def run() -> None:
            async def go(c: Any) -> None:
                for u in pick:  # one after another: each starts a search across every indexer
                    await c.search_unit(u)
                    Memory.put(prefix + u["key"], {})
            Memory.put(run_key, {})
            await ctx.call(a, go, 60)
            poller.poke(a.id)
        names = [u["label"] for u in pick]
        title = names[0] if len(pick) == 1 else f"{_count(len(pick), 'title')} in {a.name}"
        return Proposal(self.id, f"search:{a.id}:{slot}", title, f"Search for {'it' if len(pick) == 1 else 'them'} now",
                        f"{_count(total, 'search', 'searches')} still open in {a.name}; these waited longest.", run, a.id, {"details": names, "app": a.name}, once=True)


# ---- 5. look for everything at once, now and then ---------------------------------------------------------------
SWEEP_REST_H = 24  # the app is still working through a full search: no small ones on top. After that it knows what was searched.


class SearchAll(Rule):
    id = "search_all"
    label = "Search all missing"
    summary = "Has Radarr and Sonarr search for every missing movie and episode at once, on a schedule. Sends a lot of requests to your indexers."
    needs = [("sonarr", "radarr")]
    default_mode = "off"
    params = [
        Param("every_days", "Every", "number", 7, "days", 1, 90, 1, "Some indexers limit how many searches you can do in a day."),
        Param("max_queue", "Skip while an app has more than", "number", 20, "downloads", 1, 1000, 1),
    ]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        out = []
        every = max(1, int(cfg["every_days"])) * 24
        for a in ctx.of("sonarr", "radarr"):
            queue = (await ctx.queues()).get(a.id)
            missing = (poller.summaries.get(a.id) or {}).get("missing")
            if queue is None or read_only(a) or not missing:
                continue
            key = f"search-all:{a.id}"
            last = Memory.get(key)
            if last and (hours_since(last.last, ctx.now) or 0) < every:
                continue
            if len(queue) > int(cfg["max_queue"]):
                ctx.note(self.id, f"{a.name} already has {len(queue)} downloads, so it isn't asked to search for everything", a, queue=len(queue))
                continue
            out.append(self._proposal(ctx, a, key, missing, last))
        return out

    def _proposal(self, ctx: Context, a: Integration, key: str, missing: int, last: Any) -> Proposal:
        async def run() -> None:
            await ctx.call(a, lambda c: c.run_action("search_missing"))
            Memory.put(key, {})
            poller.poke(a.id)
        # one suggestion a day at most: saying no today doesn't mean never
        return Proposal(self.id, f"search_all:{a.id}:{ctx.now:%Y%m%d}", f"{_count(missing, 'movie' if a.type == 'radarr' else 'episode')} missing in {a.name}", "Search for all of them now",
                        f"The last full search was {duration(hours_since(last.last, ctx.now))} ago." if last else "The Brain hasn't searched for everything here yet.", run, a.id, {"app": a.name})


# ---- 6. subtitles, then translation ---------------------------------------------------------------------------
class Subtitles(Rule):
    id = "subtitles"
    label = "Find subtitles, then translate"
    summary = "Has Bazarr look for missing subtitles. If a language still can't be found, Lingarr translates one you already have."
    needs = [("bazarr",)]
    params = [
        Param("retry_hours", "Look again every", "number", 24, "hours", 1, 720, 1),
        Param("translate", "Translate when nothing is found", "bool", True, help="Needs Lingarr with the language set as a target."),
        Param("translate_hours", "Translate after looking for", "number", 24, "hours", 0, 720, 1),
        Param("batch", "Titles each time", "number", 10, "", 1, 50, 1, "Keeps subtitle providers and paid translation services within limits."),
    ]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        out: list[Proposal] = []
        lingarr = next((r for r in ctx.of("lingarr") if _usable(r, "translate") and not read_only(r)), None) if cfg["translate"] else None
        targets: set[str] = set()
        if lingarr:
            try:
                targets = {str(x["code"]).lower() for x in (await ctx.call(lingarr, lambda c: c.languages()))["target"] or []}
            except (ConnectorError, TimeoutError):
                ctx.note(self.id, f"{lingarr.name} didn't answer, so nothing is translated", lingarr)
                lingarr = None
        for b in ctx.of("bazarr"):
            if read_only(b) or not _usable(b, "wanted"):
                continue
            async def load(c: Any) -> list[dict]:
                return [i for k in ("movies", "episodes") for i in (await c.wanted(k, 0, 200))["items"]]
            try:
                wanted = await ctx.call(b, load, 30)
            except (ConnectorError, TimeoutError):
                ctx.note(self.id, f"{b.name} couldn't list missing subtitles", b)
                continue
            prefix = f"subs:{b.id}:"
            known = Memory.like(prefix)
            seen, look, translate = set(), [], []
            for it in wanted:
                for lang in it["missing"]:
                    if lang.get("forced"):
                        continue
                    key = f"{prefix}{it['kind']}:{it['id']}:{lang['code']}"
                    seen.add(key)
                    mem = known.get(key) or Memory.put(key, {"searched": None, "translated": False})
                    age = hours_since(mem.first, ctx.now) or 0
                    entry = (it, lang, key, mem)
                    if lingarr and not mem.data.get("translated") and age >= float(cfg["translate_hours"]) and mem.data.get("searched") and lang["code"].lower() in targets:
                        translate.append(entry)
                    elif (hours_since(mem.data.get("searched"), ctx.now) or 1e9) >= float(cfg["retry_hours"]) and not mem.data.get("translated"):
                        look.append(entry)
            Memory.drop(*(k for k in known if k not in seen))
            n = int(cfg["batch"])
            if look:
                out.append(self._look(ctx, b, look[:n], len(look)))
            for e in translate[:n]:
                out.append(self._translate(ctx, b, lingarr, *e))
        return out

    @staticmethod
    def _name(it: dict) -> str:
        return f"{it['title']} {it.get('episode') or ''}".strip()

    def _look(self, ctx: Context, b: Integration, batch: list, total: int) -> Proposal:
        async def run() -> None:
            async def go(c: Any) -> None:
                for it, lang, key, mem in batch:
                    await c.search_subtitle(it["kind"], it["id"], lang["code"], bool(lang.get("forced")), bool(lang.get("hi")), it.get("series_id"))
                    Memory.put(key, {**mem.data, "searched": ctx.now.isoformat()})
            await ctx.call(b, go, 60)
            poller.poke(b.id)
        names = [f"{self._name(it)} ({lang['name']})" for it, lang, *_ in batch]
        slot = ctx.now.strftime("%Y%m%d%H")
        return Proposal(self.id, f"subs-look:{b.id}:{slot}" if len(batch) > 1 else f"subs-look:{b.id}:{batch[0][2]}:{slot[:8]}",
                        names[0] if len(batch) == 1 else f"{_count(len(batch), 'missing subtitle')}", "Look for subtitles in Bazarr",
                        f"{_count(total, 'subtitle')} missing.", run, b.id, {"details": names, "app": b.name})

    def _translate(self, ctx: Context, b: Integration, ling: Integration, it: dict, lang: dict, key: str, mem: Any) -> Proposal:
        async def run() -> None:
            async def go(c: Any) -> None:
                movie = it["kind"] == "movie"
                cov = await c.translation_coverage("movie" if movie else "series", it["id"] if movie else it["series_id"], it["title"])
                if movie:
                    if not cov["media_id"]:
                        raise ConnectorError("config", "Lingarr doesn't know this movie yet")
                    await c.translate("Movie", [cov["media_id"]], lang["code"].lower())
                else:
                    m = re.match(r"^(\d+)x(\d+)", it.get("episode") or "")
                    hit = cov["items"].get(f"{int(m[1])}:{int(m[2])}") if m else None
                    if not hit or not cov["media_id"]:
                        raise ConnectorError("config", "Lingarr doesn't know this episode yet")
                    res = await c.translate("Episode", [hit["lingarr_id"]], lang["code"].lower(), cov["media_id"], it["title"])
                    if not res["queued"]:
                        raise ConnectorError("config", "Lingarr skipped it: " + (", ".join(res["skipped"]) or "no reason given"))
            await ctx.call(ling, go, 60)
            Memory.put(key, {**mem.data, "translated": True})
            poller.poke(ling.id)
        return Proposal(self.id, f"translate:{key}", self._name(it), f"Translate to {lang['name']} with Lingarr",
                        f"Bazarr hasn't found {lang['name']} subtitles for {duration(hours_since(mem.first, ctx.now))}.", run, ling.id, {"app": ling.name}, once=True)


# ---- 7. tell the player about new files ---------------------------------------------------------------------------
class Scan(Rule):
    id = "scan"
    label = "Show new imports in your player"
    summary = "Asks Plex or Jellyfin to scan as soon as something is imported, so it shows up within minutes."
    needs = [("plex", "jellyfin"), ("sonarr", "radarr")]
    default_mode = "off"

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        ok, _ = await gather([r for r in ctx.of("sonarr", "radarr") if _usable(r, "activity")], lambda c: c.activity(25))
        imports = sorted((e for _, evs in ok for e in evs if e["kind"] == "imported" and e.get("ts")), key=lambda e: e["ts"], reverse=True)
        if not imports:
            return []
        newest = imports[0]["ts"]
        out = []
        for m in ctx.of("plex", "jellyfin"):
            if read_only(m) or not _usable(m, "library_scan"):
                continue
            key = f"scan:{m.id}"
            mem = Memory.get(key)
            if mem is None:  # first look: remember where we are instead of scanning for old imports
                Memory.put(key, {"ts": newest})
                continue
            fresh = [e for e in imports if e["ts"] > mem.data.get("ts", "")]
            if fresh:
                out.append(self._proposal(ctx, m, key, newest, fresh))
        return out

    def _proposal(self, ctx: Context, m: Integration, key: str, newest: str, fresh: list[dict]) -> Proposal:
        async def run() -> None:
            await ctx.call(m, lambda c: c.library_scan())
            Memory.put(key, {"ts": newest})
            poller.poke(m.id)
        names = list(dict.fromkeys(e["title"] for e in fresh))
        return Proposal(self.id, f"scan:{m.id}:{newest}", names[0] if len(names) == 1 else _count(len(names), "new import"), f"Scan the {m.name} library",
                        "Imported since the last scan.", run, m.id, {"details": names[:20], "app": m.name}, once=True)


# ---- 8. don't let the disk fill up ----------------------------------------------------------------------------------
class Storage(Rule):
    id = "storage"
    label = "Pause downloads when the disk is nearly full"
    summary = "Pauses running torrents when space runs low and resumes those same torrents once there's room again."
    needs = [("qbittorrent",)]
    params = [Param("min_free_gb", "Pause below", "number", 25, "GB free", 1, 10000, 1)]

    async def propose(self, ctx: Context, cfg: dict[str, Any]) -> list[Proposal]:
        out = []
        torrents = await ctx.torrents()
        limit = float(cfg["min_free_gb"]) * GB
        library = [(s.get("free"), r.name, s.get("path")) for r in ctx.of("sonarr", "radarr") for s in (poller.summaries.get(r.id) or {}).get("storage") or [] if s.get("free") is not None]
        for client in ctx.of("qbittorrent"):
            data = torrents.get(client.id)
            if data is None or read_only(client):
                continue
            try:
                free = await ctx.call(client, lambda c: c.free_space())
            except (ConnectorError, TimeoutError):
                continue
            spots = [*library, *([(free, client.name, "downloads")] if free is not None else [])]
            if not spots:
                continue
            low = min(spots, key=lambda s: s[0])
            key = f"paused:{client.id}"
            mem = Memory.get(key)
            running = [t["id"] for t in data["items"] if t["progress"] < 100 and t["group"] in ("downloading", "stalled", "queued")]
            if low[0] < limit and running:
                out.append(self._act(ctx, client, key, running, True, low, [*(mem.data.get("ids") or [] if mem else []), *running]))
            elif low[0] >= limit * 1.2 and mem:
                paused = [t["id"] for t in data["items"] if t["id"] in set(mem.data.get("ids") or []) and t["group"] == "paused"]
                if paused:
                    out.append(self._act(ctx, client, key, paused, False, low, []))
                else:
                    Memory.drop(key)
        return out

    def _act(self, ctx: Context, client: Integration, key: str, ids: list[str], pause: bool, low: tuple, remember: list[str]) -> Proposal:
        async def run() -> None:
            await ctx.call(client, lambda c: c.download_action("pause" if pause else "resume", ids))
            if pause:
                Memory.put(key, {"ids": sorted(set(remember))})
            else:
                Memory.drop(key)
            poller.poke(client.id)
        return Proposal(self.id, f"{'pause' if pause else 'resume'}:{client.id}:{ctx.now:%Y%m%d}", _count(len(ids), "download") + f" in {client.name}",
                        "Pause until there's room" if pause else "Resume", f"{low[0] / GB:.0f} GB free at {low[2]} ({low[1]}).", run, client.id, {"app": client.name})


RULES: dict[str, Rule] = {r.id: r for r in (Cleanup(), Stuck(), Imports(), SearchAll(), Search(), Subtitles(), Scan(), Storage())}
