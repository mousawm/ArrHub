"""ArrHub self-update: release check, notification and the optional Watchtower trigger.

- Once a day (and on demand) ArrHub asks GitHub for the latest release of its own repository
  (read-only, no credentials; the same GitHub API base as the TRaSH Guides download).
- A newer release raises an "ArrHub update available" alert, which goes to the notification
  targets like any other alert (the "arrhub_update" rule can switch it off).
- "Update now" is opt-in: it needs a Watchtower sidecar with its HTTP API enabled (token in .env)
  AND the in-app switch. ArrHub asks Watchtower to update; Watchtower pulls the new image and
  recreates the ArrHub container. ArrHub never gets the Docker socket itself.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import get_settings
from ..db import KeyValue, SessionLocal
from ..version import VERSION, is_dev, is_newer

log = logging.getLogger("arrhub.updates")

STATUS_KEY = "update:status"      # last check result
SETTINGS_KEY = "update:settings"  # {auto_check, allow_apply}
PENDING_KEY = "update:pending"    # an update ArrHub asked Watchtower for
LAST_KEY = "update:last"          # outcome of the last update
CHECK_EVERY = timedelta(hours=24)
PENDING_TIMEOUT = timedelta(minutes=10)  # the page and the call to Watchtower stop waiting then too
NOTES_MAX = 20_000
DEFAULTS = {"auto_check": True, "allow_apply": False}


def now() -> datetime:
    return datetime.now(timezone.utc)


STARTED = now()  # when this ArrHub started


def _kv(db, key: str) -> dict:
    row = db.get(KeyValue, key)
    return dict(row.value or {}) if row else {}


def _put(db, key: str, value: dict | None) -> None:
    row = db.get(KeyValue, key)
    if value is None:
        if row:
            db.delete(row)
    elif row:
        row.value = value
    else:
        db.add(KeyValue(key=key, value=value))
    db.commit()


def settings(db) -> dict:
    return {**DEFAULTS, **{k: v for k, v in _kv(db, SETTINGS_KEY).items() if k in DEFAULTS}}


def watchtower() -> dict[str, str]:
    """From .env: WATCHTOWER_HTTP_API_TOKEN (shared with the Watchtower container) and an optional URL."""
    token = os.environ.get("ARRHUB_WATCHTOWER_TOKEN") or os.environ.get("WATCHTOWER_HTTP_API_TOKEN") or ""
    url = (os.environ.get("ARRHUB_WATCHTOWER_URL") or ("http://watchtower:8080" if token else "")).rstrip("/")
    return {"url": url, "token": token.strip()}


def repo() -> str:
    return os.environ.get("ARRHUB_UPDATE_REPO") or "mousawm/arrhub"


async def check(db=None) -> dict:
    """Ask GitHub for the latest release. Never raises; the result (or error) is stored."""
    s = get_settings()
    out: dict[str, Any] = {"checked_at": now().isoformat(timespec="seconds"), "error": None, "release": None}
    try:
        async with httpx.AsyncClient(timeout=15, headers={"Accept": "application/vnd.github+json", "User-Agent": "ArrHub"}) as c:
            r = await c.get(f"{s.github_api.rstrip('/')}/repos/{repo()}/releases/latest")
        if r.status_code == 404:
            out["error"] = "No releases have been published yet."
        elif r.status_code in (403, 429):
            out["error"] = "GitHub rate limit reached. ArrHub will try again later."
        elif r.status_code >= 400:
            out["error"] = f"GitHub answered {r.status_code}."
        else:
            j = r.json()
            tag = str(j.get("tag_name") or "")
            out["release"] = {"version": tag.lstrip("vV"), "tag": tag, "name": j.get("name") or tag, "url": j.get("html_url"),
                              "published_at": j.get("published_at"), "notes": (j.get("body") or "")[:NOTES_MAX]}
    except httpx.HTTPError as e:
        out["error"] = f"Couldn't reach GitHub ({type(e).__name__}). Check the LXC's internet access."
    except ValueError:
        out["error"] = "GitHub sent an unexpected answer."
    own = db is None
    db = db or SessionLocal()
    try:
        prev = _kv(db, STATUS_KEY)
        if out["release"] is None and prev.get("release") and out["error"] and "No releases" not in out["error"]:
            out["release"] = prev["release"]  # keep the last known release on a transient failure
        _put(db, STATUS_KEY, out)
    finally:
        if own:
            db.close()
    return out


def status(db) -> dict:
    _expire_pending(db)
    st = _kv(db, STATUS_KEY)
    rel = st.get("release")
    latest = rel["version"] if rel else None
    wt = watchtower()
    cfg = settings(db)
    pending = _kv(db, PENDING_KEY) or None
    return {
        "current": VERSION, "dev": is_dev(VERSION), "latest": latest, "release": rel,
        "update_available": bool(latest and not is_dev(VERSION) and is_newer(latest, VERSION)),
        "checked_at": st.get("checked_at"), "error": st.get("error"), "repo": repo(), **cfg,
        "watchtower": {"configured": bool(wt["token"] and wt["url"]), "host": urlparse(wt["url"]).netloc if wt["url"] else None},
        "pending": pending, "last": _last(db),
    }


def candidates() -> list:
    """Alert for a newer release (rule "arrhub_update")."""
    from .alerts import Candidate
    with SessionLocal() as db:
        st = status(db)
    if not st["update_available"]:
        return []
    return [Candidate(f"update:{st['latest']}", "info", "update", f"ArrHub {st['latest']} is available",
                      f"You're running {st['current']}. See what's new and update in Settings → Updates.", "/settings/updates", None)]


async def test_watchtower() -> dict:
    """Is Watchtower's HTTP API reachable? An unauthenticated request must be refused (401), so this changes nothing."""
    wt = watchtower()
    if not wt["token"]:
        return {"ok": False, "message": "Watchtower isn't set up: WATCHTOWER_HTTP_API_TOKEN is missing from .env."}
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{wt['url']}/v1/update")
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"Can't reach Watchtower at {urlparse(wt['url']).netloc} ({type(e).__name__}). Is the updater profile running?"}
    if r.status_code in (401, 403, 405):
        return {"ok": True, "message": f"Watchtower is reachable at {urlparse(wt['url']).netloc} and its update API is on."}
    if r.status_code == 404:
        return {"ok": False, "message": "Watchtower answered, but its update endpoint is off. Start it with --http-api-endpoints update."}
    return {"ok": False, "message": f"Unexpected answer from Watchtower ({r.status_code})."}


class UpdateError(Exception):
    pass


async def _call_watchtower(url: str, token: str) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"}
    # Watchtower answers when its update run is over, which can take minutes (image pull), and the run
    # usually ends by stopping this container. So the request is allowed to take long.
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5)) as c:
        r = await c.post(f"{url}/v1/update", headers=headers)
        if r.status_code == 405:
            r = await c.get(f"{url}/v1/update", headers=headers)
        return r


_inflight: set[asyncio.Task] = set()


async def trigger(target: str | None, wait: float = 4.0) -> str:
    """Ask Watchtower to update ArrHub. Returns "started" or "no_change"; raises UpdateError on a quick failure.

    Quick answers (wrong token, unreachable, nothing newer to pull) arrive within `wait` seconds.
    Otherwise Watchtower is busy pulling and will restart us: report "started" and let the call run on.
    """
    wt = watchtower()
    if not wt["token"]:
        raise UpdateError("Watchtower isn't set up (no WATCHTOWER_HTTP_API_TOKEN in .env).")
    task = asyncio.create_task(_call_watchtower(wt["url"], wt["token"]))
    _inflight.add(task)
    task.add_done_callback(_inflight.discard)
    done, _ = await asyncio.wait({task}, timeout=wait)
    if not done:
        return "started"
    try:
        r = task.result()
    except (httpx.RemoteProtocolError, httpx.ReadError, httpx.ReadTimeout):
        return "started"  # Watchtower already stopped this container
    except httpx.HTTPError as e:
        raise UpdateError(f"Can't reach Watchtower at {urlparse(wt['url']).netloc} ({type(e).__name__}).") from e
    if r.status_code in (401, 403):
        raise UpdateError("Watchtower refused the token. WATCHTOWER_HTTP_API_TOKEN must be the same for both containers.")
    if r.status_code == 429:
        return "started"  # an update is already running
    if r.status_code >= 400:
        raise UpdateError(f"Watchtower answered {r.status_code}.")
    # Watchtower finished quickly without replacing us: no newer image was found (yet).
    return "no_change"


def begin(db, target: str | None, username: str) -> None:
    _put(db, PENDING_KEY, {"from": VERSION, "to": target, "started_at": now().isoformat(timespec="seconds"), "by": username})


def clear_pending(db) -> None:
    _put(db, PENDING_KEY, None)


def finish_pending() -> None:
    """At startup: did the update we asked for happen?"""
    from ..audit import audit
    with SessionLocal() as db:
        p = _kv(db, PENDING_KEY)
        if not p:
            return
        if VERSION != p.get("from") or (p.get("to") and VERSION == p["to"]):
            _put(db, LAST_KEY, {"from": p.get("from"), "to": VERSION, "ok": True, "at": now().isoformat(timespec="seconds")})
            _put(db, PENDING_KEY, None)
            audit(db, None, None, "update.done", "ArrHub", {"from": p.get("from"), "to": VERSION, "by": p.get("by")})
        else:
            _expire_pending(db)


def _expire_pending(db) -> None:
    """Give up on an update that didn't arrive in time, so that another one can be started."""
    from ..audit import audit
    p = _kv(db, PENDING_KEY)
    if not p:
        return
    started = datetime.fromisoformat(p["started_at"])
    if now() - started <= PENDING_TIMEOUT:
        return
    what = "ArrHub restarted on the same version." if STARTED > started else f"The new version didn't arrive within {PENDING_TIMEOUT.seconds // 60} minutes."
    _put(db, LAST_KEY, {"from": p.get("from"), "to": p.get("to"), "ok": False, "at": now().isoformat(timespec="seconds"),
                        "error": f"{what} Check Watchtower's log."})
    _put(db, PENDING_KEY, None)
    audit(db, None, None, "update.failed", "ArrHub", {"from": p.get("from"), "to": p.get("to")})


def _last(db) -> dict | None:
    """How the last update went. A failed one is old news once ArrHub got to that version another way, such as by hand."""
    last = _kv(db, LAST_KEY) or None
    if last and not last.get("ok") and last.get("to") and not is_dev(VERSION) and not is_newer(last["to"], VERSION):
        return None
    return last


class Scheduler:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if not self._task:
            self._task = asyncio.create_task(self._loop(), name="arrhub-update-check")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def _loop(self) -> None:
        await asyncio.sleep(30)
        while True:
            try:
                with SessionLocal() as db:
                    cfg, st = settings(db), _kv(db, STATUS_KEY)
                last = datetime.fromisoformat(st["checked_at"]) if st.get("checked_at") else None
                if cfg["auto_check"] and (not last or now() - last >= CHECK_EVERY):
                    await check()
                    from .alerts import run_alerts
                    await run_alerts()
                    log.info("Checked for ArrHub updates")
            except Exception:  # noqa: BLE001 - never let the loop die
                log.exception("Update check failed")
            await asyncio.sleep(3600)


scheduler = Scheduler()
