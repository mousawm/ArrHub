"""Sonarr/Radarr operations behind "Choose a release" and "Replace a bad file": search every indexer and show what's found,
send one of those to the download client, find the release a file came from, and block it.

A search answers with links that can hold the user's key for an indexer. Those stay in ArrHub: see services/releases.py.
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx

from ..redact import mask_secrets
from .base import ConnectorError

# The app asks every indexer and only answers when the slowest is done. It can't be told to stop: giving up sooner doesn't end
# its search, it only makes room for a second one on top of it.
SEARCH_TIMEOUT_S = 900
GRAB_TIMEOUT_S = 90  # it fetches the torrent or NZB from the indexer first


def _slow(seconds: float) -> httpx.Timeout:
    return httpx.Timeout(seconds, connect=5.0)


def _data(h: dict) -> dict[str, Any]:
    return {str(k).lower(): v for k, v in (h.get("data") or {}).items()}


def came_from(f: dict, history: list[dict]) -> dict[str, Any] | None:
    """The release a file was downloaded as. The app's history names the file where it was imported, and what it was
    downloaded as where it was grabbed; the download's id ties the two together. None when either of them is missing: then the
    file was put there by hand, or its history is gone, and a guess could block the wrong release."""
    imports = [h for h in history if h.get("eventType") == "downloadFolderImported"]
    mine = [h for h in imports if str(_data(h).get("fileid") or "") == str(f["id"])] or \
           [h for h in imports if f.get("path") and _data(h).get("importedpath") == f["path"] and str(_data(h).get("size") or "") == str(f.get("size"))]
    did = str(max(mine, key=lambda h: h.get("date") or "").get("downloadId") or "").lower() if mine else ""
    grabs = [h for h in history if did and h.get("eventType") == "grabbed" and (h.get("downloadId") or "").lower() == did and h.get("sourceTitle")]
    if not grabs:
        return None
    parts = {w["id"] for w in f["parts"]}
    grab = max(grabs, key=lambda h: (h.get("episodeId") in parts, h.get("date") or ""))
    return {"id": grab["id"], "name": grab["sourceTitle"], "indexer": _data(grab).get("indexer") or None,
            "others": len({h["episodeId"] for h in grabs if h.get("episodeId")} - parts)}


class ArrReleasesMixin:
    """Mixed into the Sonarr and Radarr connectors."""

    # ---- choosing a release ----------------------------------------------------------------
    def _release_target(self: Any, item_id: int, episode_id: int | None, season: int | None) -> dict[str, int]:
        """What to search for, the way both the search and the grab want it."""
        raise NotImplementedError

    async def one_by_one(self: Any, item_id: int, season: int) -> list[dict[str, Any]]:
        """The episodes of a season that's too much for one search, to search for one of them instead. Empty when it isn't."""
        return []

    async def find_releases(self: Any, item_id: int, episode_id: int | None = None, season: int | None = None) -> list[dict[str, Any]]:
        """Everything the indexers have for it, in the app's own order. What starts with an underscore isn't for the browser."""
        rows = await self.request("GET", f"{self.api_prefix}/release", params=self._release_target(item_id, episode_id, season),
                                  retry=False, timeout=_slow(SEARCH_TIMEOUT_S))
        return [self._release(x) | {"other_title": bool(x.get(self.mapped_key)) and x[self.mapped_key] != item_id} for x in rows or [] if x.get("guid")]

    def _release(self: Any, x: dict) -> dict[str, Any]:
        reasons = [r if isinstance(r, str) else (r or {}).get("reason") for r in x.get("rejections") or []]
        hours = x.get("ageHours")
        return {
            "_guid": x["guid"], "_indexer_id": x.get("indexerId"),
            "title": x.get("title") or "Release", "quality": ((x.get("quality") or {}).get("quality") or {}).get("name"), "size": x.get("size") or None,
            "age_hours": round(hours, 1) if isinstance(hours, (int, float)) else (x.get("age") or 0) * 24, "indexer": x.get("indexer"),
            "protocol": x.get("protocol"), "seeders": x.get("seeders"), "leechers": x.get("leechers"),
            "languages": [lang["name"] for lang in x.get("languages") or [] if lang.get("name")],
            "score": x.get("customFormatScore") or 0, "formats": [f["name"] for f in x.get("customFormats") or [] if f.get("name")],
            "rejected": bool(x.get("rejected") or reasons), "rejections": [mask_secrets(r) for r in reasons if r],
            **self._release_covers(x),
        }

    def _release_covers(self: Any, x: dict) -> dict[str, Any]:
        """Which season and episodes it holds. A movie has none."""
        return {"season": None, "episodes": [], "whole_season": False}

    async def grab_release(self: Any, item_id: int, guid: str, indexer_id: int, episode_id: int | None = None, season: int | None = None) -> None:
        """Send a release from the last search to the download client, also when the app itself would have passed on it.
        What it was found for goes along: the app needs that for a release whose name it can't read."""
        await self.request("POST", f"{self.api_prefix}/release", expect_json=False, timeout=_slow(GRAB_TIMEOUT_S),
                           json={"guid": guid, "indexerId": indexer_id, **self._release_target(item_id, episode_id, season)})

    # ---- replacing a bad file (services/removal.py) -----------------------------------------
    async def block_release(self: Any, item_id: int, grab_id: int, name: str) -> None:
        """Mark a grab as failed, which puts its release on the app's blocklist. The app may start a search by itself
        when that's set. It gives the same answer when blocking went wrong, so the blocklist is what counts."""
        error: ConnectorError | None = None
        try:
            await self.request("POST", f"{self.api_prefix}/history/failed/{int(grab_id)}", expect_json=False, timeout=_slow(60))
        except ConnectorError as e:
            error = e
        for wait in (0, 1):
            await asyncio.sleep(wait)
            if await self._blocked(item_id, name):
                return
        raise error or ConnectorError("bad_response", f"{self.meta.name} didn't put it on its blocklist")

    async def _blocked(self: Any, item_id: int, name: str) -> bool:
        data = await self.get(f"{self.api_prefix}/blocklist", params={"page": 1, "pageSize": 100, "sortKey": "date", "sortDirection": "descending", self.editor_ids_key: item_id})
        return any(b.get(self.media_key) == item_id and b.get("sourceTitle") == name for b in (data or {}).get("records") or [])

    async def command_ids(self: Any) -> set[int]:
        return {c["id"] for c in await self.get(f"{self.api_prefix}/command") or [] if c.get("id") is not None}

    async def started_search(self: Any, item_id: int, parts: list[dict], known: set[int], listens: bool) -> dict[str, Any] | None:
        """The search the app started by itself since `known`, if it covers all of these. `listens` says whether the app
        minds this title at all: without it a search of its own can pass over it."""
        for c in await self.get(f"{self.api_prefix}/command") or []:
            if c.get("id") not in known and str(c.get("status") or "").lower() in ("queued", "started", "completed") and self._search_covers(c, item_id, parts, listens):
                return self._command(c)
        return None

    def _search_covers(self: Any, c: dict, item_id: int, parts: list[dict], listens: bool) -> bool:
        raise NotImplementedError

    async def search_parts(self: Any, ids: list[int]) -> dict[str, Any]:
        """Search now for these episodes (Sonarr) or movies (Radarr), whether they're monitored or not."""
        raise NotImplementedError
