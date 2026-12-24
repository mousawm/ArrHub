"""Choose a release: a search over every indexer of one Sonarr/Radarr, and what it found, until one of them is picked.

Such a search can take minutes, longer than a proxy in front of ArrHub lets a request run. So it runs here on its own and the
page asks how it's going. What's found is kept here too: the browser only gets a number for each release, so only something
from a real search can be sent on, and links with the user's indexer keys in them never leave ArrHub.

Sonarr/Radarr remember what they found for half an hour. After that a release can't be picked any more and it takes a new search.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from ..connectors.arr_releases import GRAB_TIMEOUT_S, SEARCH_TIMEOUT_S
from ..connectors.base import ConnectorError
from ..db import Integration
from ..reasons import explain_all
from .crossapp import _run

log = logging.getLogger("arrhub.releases")

VALID_S = 29 * 60  # a minute less than the app keeps them, so the page says it before the app does
KEEP_S = 2 * 3600  # an old search is still there to say that it's old


class Expired(Exception):
    """The app doesn't have what this search found any more."""


@dataclass
class Search:
    app: int
    item_id: int
    episode_id: int | None
    season: int | None
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    state: str = "searching"  # searching | done | failed | expired
    started: float = field(default_factory=time.monotonic)
    ended: float | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    outdated: bool = False  # a file changed since: what the app says about each release may not be true any more
    task: asyncio.Task | None = None

    @property
    def target(self) -> tuple[int, int, int | None, int | None]:
        return (self.app, self.item_id, self.episode_id, self.season)

    def refresh(self) -> Search:
        if self.state == "done" and time.monotonic() - (self.ended or 0) > VALID_S:
            self.state = "expired"
        return self


_searches: dict[str, Search] = {}


def _tidy() -> None:
    for s in [s for s in _searches.values() if s.ended is not None and time.monotonic() - s.ended > KEEP_S]:
        _searches.pop(s.id, None)


async def _go(s: Search, row: Integration) -> None:
    try:
        found = await _run(row, lambda c: c.find_releases(s.item_id, s.episode_id, s.season), SEARCH_TIMEOUT_S + 10)
        s.items = [f | {"id": n, "sent": False} for n, f in enumerate(found)]
        s.state = "done"
    except ConnectorError as e:
        s.state, s.error = "failed", e.said or e.message
    except (asyncio.TimeoutError, TimeoutError):
        s.state, s.error = "failed", "The search took too long"
    except Exception:  # noqa: BLE001 - it runs on its own, so it has to say itself that it went wrong
        log.exception("Release search failed")
        s.state, s.error = "failed", "Unexpected error"
    finally:
        s.ended = time.monotonic()


def view(s: Search, row: Integration) -> dict[str, Any]:
    s.refresh()
    return {"id": s.id, "state": s.state, "seconds": int((s.ended or time.monotonic()) - s.started),
            "age": int(time.monotonic() - s.ended) if s.ended is not None else None,
            "error": s.error, "reasons": explain_all([s.error], row.name) if s.error else [],
            "items": [{k: v for k, v in i.items() if not k.startswith("_")} for i in s.items] if s.state == "done" else []}


def start(row: Integration, item_id: int, episode_id: int | None, season: int | None, again: bool = False) -> Search:
    """The search for this, new or the one there is: opening the window twice doesn't ask every indexer twice."""
    _tidy()
    s = Search(row.id, item_id, episode_id, season)
    for old in [x.refresh() for x in _searches.values() if x.target == s.target and not x.outdated]:
        if old.state == "searching" or (old.state == "done" and not again):
            return old
        _searches.pop(old.id, None)
    _searches[s.id] = s
    s.task = asyncio.create_task(_go(s, row))
    return s


def outdate(app: int, item_id: int) -> None:
    """A file of this title is gone, so the next one who asks gets a new search. A window that's open now keeps what it shows."""
    for s in _searches.values():
        if s.app == app and s.item_id == item_id:
            s.outdated = True


def find(row: Integration, item_id: int, search_id: str) -> Search | None:
    s = _searches.get(search_id)
    return s.refresh() if s and s.app == row.id and s.item_id == item_id else None


async def grab(row: Integration, item_id: int, search_id: str, release: int) -> dict[str, Any]:
    """Send one of the releases a search found to the download client. Returns it."""
    s = find(row, item_id, search_id)
    if not s or s.state != "done":
        raise Expired
    r = next((i for i in s.items if i["id"] == release), None)
    if not r:
        raise Expired
    try:
        await _run(row, lambda c: c.grab_release(item_id, r["_guid"], r["_indexer_id"], s.episode_id, s.season), GRAB_TIMEOUT_S + 10)
    except ConnectorError as e:
        if e.status_code == 404 and "cache" in (e.said or "").lower():  # it restarted, or cleared them early
            s.state = "expired"
            raise Expired from e
        if e.kind == "timeout":
            raise ConnectorError("timeout", f"{row.name} didn't answer in time. It may still be sending it, so look at its queue before you try again.") from e
        raise ConnectorError(e.kind, e.said or e.message, e.status_code, e.said) from e
    r["sent"] = True
    return r
