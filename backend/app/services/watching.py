"""Watch history (D46): who watched what, when and for how long. No media server plugin is needed.

Two sources end up in the `plays` table:
- `seen`: while something plays, every poll adds the time that passed. Exact, with device and how it was streamed,
  but only from when ArrHub started looking.
- `server`: what Jellyfin or Plex remembers by itself, read every hour. It covers the past. Jellyfin only knows when each
  person *last* played a title, so earlier plays of the same title are missing. How long is taken from the title's length.

A play that ArrHub timed itself is never counted a second time from what the server remembers.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..connectors import get_connector_class
from ..connectors.base import ConnectorError
from ..db import Integration, Play, SessionLocal, utcnow
from .integrations import connection_config
from .kv import kv_get, kv_put
from .poller import poller

log = logging.getLogger("arrhub.watching")

PLAYERS = ("jellyfin", "plex")
SINCE_KEY = "stats:recording"  # integration id -> when ArrHub started timing plays there
MIN_SECONDS = 60               # shorter than this is looking, not watching
SAME_SITTING = timedelta(minutes=30)  # stopped and started again within this is still one play
SLACK = timedelta(minutes=10)  # how far ArrHub's clock and the server's idea of when a play began can be apart
SHORT_GAP_S = 120
SYNC_EVERY_S = 3600
RETRY_AFTER_S = 300
SYNC_TIMEOUT_S = 120


def aware(dt: datetime | None) -> datetime | None:  # SQLite drops the time zone
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def when(v: Any) -> datetime | None:
    """A time from a media server: ISO text (Jellyfin, with up to seven decimals) or unix seconds (Plex)."""
    if v in (None, "", 0):
        return None
    try:
        if isinstance(v, (int, float)) or str(v).isdigit():
            return datetime.fromtimestamp(int(v), timezone.utc)
        text = str(v).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
    except (ValueError, OverflowError, OSError):
        return None
    dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc) if dt.year > 1970 else None


def norm(t: str | None) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in (t or "").lower()).split())


def unit_of(m: dict[str, Any]) -> str:
    """The movie or episode itself. The same one in two libraries, or in a new file, is still the same one."""
    if m["kind"] == "episode" and m.get("series") and m.get("episode") is not None:
        return f"episode:{norm(m['series'])}:{m.get('season') or 0}:{m['episode']}"[:400]
    if m["kind"] == "movie":
        return f"movie:{norm(m['name'])}:{m.get('year') or ''}"[:400]
    return f"{m['kind']}:{m['item_id']}"


def _about(m: dict[str, Any]) -> dict[str, Any]:
    """The columns that describe what was played."""
    ep = m["kind"] == "episode"
    label = ""
    if ep:
        nr = f"S{m['season'] or 0:02d}E{m['episode']:02d}" if isinstance(m.get("episode"), int) and isinstance(m.get("season") or 0, int) else ""
        label = " · ".join(x for x in (nr, m["name"]) if x)
    return {"item_id": m["item_id"], "title_id": (m.get("series_id") if ep else None) or m["item_id"], "unit": unit_of(m), "kind": m["kind"],
            "title": ((m.get("series") if ep else None) or m["name"])[:255], "episode": label[:255], "year": m.get("year"),
            "image": m.get("image"), "runtime": m.get("runtime"), "tmdb": m.get("tmdb"), "tvdb": m.get("tvdb"), "imdb": m.get("imdb")}


@dataclass
class _Track:
    at: datetime
    position: float | None
    seconds: float = 0
    row: int | None = None
    started: datetime | None = None


class Watching:
    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self.tracks: dict[int, dict[tuple, _Track]] = {}
        self.sampled: dict[int, datetime | None] = {}
        self.viewers: dict[int, list[dict]] = {}       # integration -> people with an account there
        self.titles: dict[int, dict[str, dict]] = {}   # integration -> its movies and shows, with their ids
        self.synced: dict[int, datetime] = {}
        self.errors: dict[int, str] = {}
        self._tried: dict[int, float] = {}
        self._syncing: dict[int, asyncio.Task] = {}

    def forget(self, iid: int) -> None:
        """The app is gone. Its history goes too: the next app that is added can get the same id."""
        task = self._syncing.pop(iid, None)
        if task:
            task.cancel()
        for d in (self.tracks, self.sampled, self.viewers, self.titles, self.synced, self.errors, self._tried):
            d.pop(iid, None)
        with SessionLocal() as db:
            db.query(Play).filter(Play.integration_id == iid).delete()
            since = kv_get(db, SINCE_KEY)
            if since.pop(str(iid), None):
                kv_put(db, SINCE_KEY, since)
            db.commit()

    async def stop(self) -> None:
        for t in self._syncing.values():
            t.cancel()
        await asyncio.gather(*self._syncing.values(), return_exceptions=True)
        self._syncing.clear()

    async def on_cycle(self) -> None:
        """After every round of the poller: time what's playing, and read the servers' own history when it's due."""
        with SessionLocal() as db:
            rows = db.query(Integration).filter(Integration.enabled.is_(True), Integration.type.in_(PLAYERS)).all()
        for r in rows:
            snap, summary = poller.cache.get(r.id), poller.summaries.get(r.id)
            if not snap or snap.state != "online" or not summary or "streams" not in summary:
                continue
            if snap.checked_at and self.sampled.get(r.id) != snap.checked_at:
                self.sampled[r.id] = snap.checked_at
                self.observe(r.id, summary["streams"], snap.checked_at)
            self.start_sync(r)

    # ---- timing what plays now --------------------------------------------------------------------
    def observe(self, iid: int, streams: list[dict[str, Any]], now: datetime) -> None:
        before, tracks = self.tracks.get(iid) or {}, {}
        with SessionLocal() as db:
            since = kv_get(db, SINCE_KEY)
            if str(iid) not in since:
                kv_put(db, SINCE_KEY, {**since, str(iid): now.isoformat()})
            for s in streams:
                m = s.get("media")
                if not m or not m.get("user_id") or not m.get("item_id"):
                    continue
                key = (s.get("id"), m["user_id"], m["item_id"])
                pos = s["position_ms"] / 1000 if s.get("position_ms") is not None else None
                t = before.get(key)
                if t is None:
                    t = _Track(at=now, position=pos, started=now)
                    unit = unit_of(m)
                    last = db.query(Play).filter(Play.integration_id == iid, Play.source == "seen", Play.user_id == m["user_id"], Play.unit == unit) \
                        .order_by(Play.ended.desc()).first()
                    if last and last.ended and now - aware(last.ended) <= SAME_SITTING:
                        t.row, t.seconds, t.started = last.id, last.seconds or 0, aware(last.started)
                else:
                    t.seconds += self._watched(t, pos, now, bool(s.get("paused")))
                    t.at, t.position = now, pos
                tracks[key] = t
                if t.row is None and t.seconds < MIN_SECONDS:
                    continue
                row = db.get(Play, t.row) if t.row else None
                if row is None:
                    row = Play(integration_id=iid, source="seen", user_id=m["user_id"], started=t.started, **_about(m))
                    db.add(row)
                row.user_name, row.seconds, row.ended = (s.get("user") or "Someone")[:128], round(t.seconds), now
                row.device, row.client = (s.get("device") or "")[:128], (s.get("client") or "")[:128]
                if row.method != "transcode":  # a play that had to be converted at some point counts as converted
                    row.method = s.get("method")
                db.flush()
                t.row = row.id
            db.commit()
        self.tracks[iid] = tracks

    @staticmethod
    def _watched(t: _Track, pos: float | None, now: datetime, paused: bool) -> float:
        """Time watched since the last look. How far it got leaves out pauses, and the clock leaves out skipping ahead."""
        gone = max(0.0, (now - t.at).total_seconds())
        if pos is not None and t.position is not None and pos >= t.position:
            return min(gone, pos - t.position)
        return gone if not paused and gone <= SHORT_GAP_S else 0.0  # went back, or says nothing about where it is

    # ---- what the server remembers ----------------------------------------------------------------
    def start_sync(self, row: Integration, force: bool = False) -> asyncio.Task | None:
        running = self._syncing.get(row.id)
        if running and not running.done():
            return running
        wait = RETRY_AFTER_S if row.id in self.errors else SYNC_EVERY_S
        if not force and row.id in self._tried and time.monotonic() - self._tried[row.id] < wait:
            return None
        self._tried[row.id] = time.monotonic()
        task = asyncio.create_task(self._sync(row), name=f"watch-history-{row.id}")
        self._syncing[row.id] = task
        return task

    async def ensure(self, rows: list[Integration], timeout: float) -> None:
        """For a page that is opened before the first round is done: wait for it, but not forever."""
        for r in rows:
            self.start_sync(r)
        first = [t for r in rows if r.id not in self.synced and (t := self._syncing.get(r.id)) and not t.done()]
        if first:
            await asyncio.wait(first, timeout=timeout)

    def syncing(self, iid: int) -> bool:
        t = self._syncing.get(iid)
        return bool(t and not t.done())

    async def _sync(self, row: Integration) -> None:
        c = get_connector_class(row.type)(connection_config(row), memo=poller.memo.setdefault(row.id, {}))
        try:
            async with asyncio.timeout(SYNC_TIMEOUT_S):
                viewers = await c.viewers()
                titles = await c.title_ids()
                history = await c.watch_history()
                gone = self._not_remembered(row.id, history, {str(v["id"]) for v in viewers}) if c.HISTORY_KEEPS == "last" else {}
                present = await c.still_there(sorted(set(gone.values()))) if gone else set()
            self.store(row.id, history, titles, c.HISTORY_KEEPS, {pid for pid, item in gone.items() if item in present})
            self.viewers[row.id], self.titles[row.id] = viewers, titles
            self.synced[row.id] = utcnow()
            self.errors.pop(row.id, None)
        except ConnectorError as e:
            self.errors[row.id] = e.message
        except TimeoutError:
            self.errors[row.id] = "Timed out"
        except Exception:  # noqa: BLE001
            log.exception("reading the watch history of %s failed", row.name)
            self.errors[row.id] = "Unexpected error"
        finally:
            await c.aclose()

    @staticmethod
    def _not_remembered(iid: int, history: list[dict[str, Any]], people: set[str]) -> dict[int, str]:
        """Plays the server once told of and doesn't any more, with their item: marked as not watched, or deleted from the library."""
        told = {(str(h["media"]["user_id"]), unit_of(h["media"])) for h in history}
        with SessionLocal() as db:
            return {p.id: p.item_id for p in db.query(Play).filter(Play.integration_id == iid, Play.source == "server").all()
                    if p.user_id in people and (p.user_id, p.unit) not in told}

    def store(self, iid: int, history: list[dict[str, Any]], titles: dict[str, dict[str, Any]], keeps: str, unmarked: set[int] | None = None) -> int:
        """Add the plays ArrHub doesn't have yet, and drop those that were marked as not watched since. Returns how many were added."""
        added = 0
        with SessionLocal() as db:
            if unmarked:
                db.query(Play).filter(Play.id.in_(unmarked)).delete()
            have: dict[tuple[str, str], list[Play]] = defaultdict(list)
            for p in db.query(Play).filter(Play.integration_id == iid).all():
                have[(p.user_id, p.unit)].append(p)
            for h in sorted(history, key=lambda h: (str(h.get("at") or ""), -(h["media"].get("runtime") or 0))):
                m = h["media"]
                about, at = _about(m), when(h.get("at"))
                key = (str(m["user_id"]), about["unit"])
                there = have[key]
                if self._known(there, at, keeps):
                    continue
                length = timedelta(seconds=m.get("runtime") or 0)
                started = at - length if at and keeps == "all" else at
                for p in [p for p in there if p.started is None and at]:  # now it says when
                    db.delete(p)
                    there.remove(p)
                row = Play(integration_id=iid, source="server", user_id=key[0], user_name=(h.get("user") or "Someone")[:128], started=started,
                           ended=started + length if started else None, seconds=m.get("runtime"), **about)
                db.add(row)
                there.append(row)
                added += 1
            self._name_titles([p for ps in have.values() for p in ps], titles)
            db.commit()
        return added

    @staticmethod
    def _known(there: list[Play], at: datetime | None, keeps: str) -> bool:
        if at is None:
            return bool(there)
        for p in there:
            start, end = aware(p.started), aware(p.ended)
            if start is None:
                continue
            if keeps == "last":
                if start >= at - SLACK or (end and start <= at <= end):  # `at` is the newest play there is
                    return True
            elif end and start - SLACK <= at <= end + SLACK:
                return True
        return False

    @staticmethod
    def _name_titles(plays: list[Play], titles: dict[str, dict]) -> None:
        """Episodes and streams don't say which show they belong to in other apps' ids. The library does."""
        for p in plays:
            t = titles.get(p.title_id)
            if t:
                for k in ("tmdb", "tvdb", "imdb"):
                    if t.get(k) and getattr(p, k) != str(t[k])[:32]:
                        setattr(p, k, str(t[k])[:32])
                if t.get("year") and not p.year:
                    p.year = t["year"]


watching = Watching()
