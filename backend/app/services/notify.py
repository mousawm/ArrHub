"""Alert notifications through Apprise (Stage 12, D37).

Two ways to deliver, chosen per target:
- **apprise**: the Apprise library inside ArrHub, with Apprise URLs (tgram://, discord://, ntfy://, mailto://, ...).
- **apprise_api**: an external Apprise API server (its own LXC): stateless URLs or a stored config key.

Targets filter by minimum severity and category. A flapping alert is sent at most once per
COOLDOWN per target. URLs and keys are secrets: encrypted at rest, never logged or returned.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from ..crypto import decrypt_json
from ..db import KeyValue, NotificationTarget, SessionLocal

log = logging.getLogger("arrhub.notify")

RANK = {"error": 0, "warning": 1, "info": 2}
COOLDOWN = timedelta(minutes=15)
LOG_KEY = "notify:log"
SETTINGS_KEY = "notify:settings"
LOG_SIZE = 50
URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://\S+", re.I)
_last_sent: dict[tuple[int, str], datetime] = {}


class NotifyError(Exception):
    pass


def scheme_of(url: str) -> str:
    m = re.match(r"^([a-z][a-z0-9+.-]*)://", url.strip(), re.I)
    return f"{m.group(1).lower()}://" if m else "?"


def scrub(text: str) -> str:
    """Error text without anything URL-shaped (Apprise URLs carry tokens)."""
    return URL_RE.sub(lambda m: scheme_of(m.group(0)) + "…", text or "")[:300]


def validate_urls(urls: list[str]) -> list[str]:
    import apprise
    bad = []
    for u in urls:
        a = apprise.Apprise()
        if not a.add(u.strip()):
            bad.append(scheme_of(u))
    return bad


def app_settings() -> dict:
    with SessionLocal() as db:
        row = db.get(KeyValue, SETTINGS_KEY)
        return {"base_url": "", **((row.value if row else {}) or {})}


def _apprise_type(severity: str, event: str) -> str:
    if event == "resolved":
        return "success"
    return {"error": "failure", "warning": "warning"}.get(severity, "info")


def compose(ev: dict, base_url: str = "") -> tuple[str, str]:
    prefix = "Resolved: " if ev["event"] == "resolved" else ""
    title = f"ArrHub · {prefix}{ev['title']}"[:250]
    body = (ev.get("message") or "").strip()
    if base_url and ev.get("link"):
        body = f"{body}\n{base_url.rstrip('/')}{ev['link']}".strip()
    return title, body or ev["title"]


async def send(kind: str, secret: dict, title: str, body: str, ntype: str) -> None:
    """Deliver one message. Raises NotifyError with a scrubbed reason."""
    if kind == "apprise":
        urls = [u for u in secret.get("urls") or [] if u.strip()]
        if not urls:
            raise NotifyError("No Apprise URLs set")
        import apprise

        def _go() -> tuple[bool, str]:
            a = apprise.Apprise()
            for u in urls:
                a.add(u)
            with apprise.LogCapture(level=logging.WARNING) as cap:
                ok = a.notify(title=title, body=body, notify_type=ntype)
                return bool(ok), cap.getvalue()
        ok, logs = await asyncio.to_thread(_go)
        if not ok:
            first = next((x for x in logs.splitlines() if x.strip()), "")
            raise NotifyError(scrub(first) or "Apprise couldn't deliver the message. Check the URL.")
        return
    if kind == "apprise_api":
        api = (secret.get("api_url") or "").rstrip("/")
        if not api:
            raise NotifyError("No Apprise API address set")
        payload: dict[str, Any] = {"title": title, "body": body, "type": ntype}
        if secret.get("tag"):
            payload["tag"] = secret["tag"]
        if secret.get("key"):
            path = f"/notify/{secret['key']}"
        else:
            urls = [u for u in secret.get("urls") or [] if u.strip()]
            if not urls:
                raise NotifyError("Set a config key or at least one Apprise URL")
            payload["urls"] = ",".join(urls)
            path = "/notify/"
        try:
            async with httpx.AsyncClient(timeout=20, trust_env=False) as c:
                r = await c.post(api + path, json=payload)
        except httpx.HTTPError as e:
            raise NotifyError(f"Couldn't reach the Apprise API: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            detail = ""
            try:
                detail = (r.json() or {}).get("error") or ""
            except ValueError:
                detail = r.text[:120]
            hint = {404: " (unknown config key?)", 424: " (no notification was sent: check the URLs or tag)"}.get(r.status_code, "")
            raise NotifyError(scrub(f"Apprise API returned HTTP {r.status_code}{hint} {detail}".strip()))
        return
    raise NotifyError(f"Unknown target type '{kind}'")


def _record(entry: dict) -> None:
    with SessionLocal() as db:
        row = db.get(KeyValue, LOG_KEY)
        items = list((row.value or {}).get("items", [])) if row else []
        items.insert(0, entry)
        if row:
            row.value = {"items": items[:LOG_SIZE]}
        else:
            db.add(KeyValue(key=LOG_KEY, value={"items": items[:LOG_SIZE]}))
        db.commit()


def wants(t: NotificationTarget, ev: dict) -> bool:
    if not t.enabled:
        return False
    if ev["event"] == "resolved" and not t.on_resolved:
        return False
    # ArrHub update notices are rare and informational: every target gets them unless its categories exclude them.
    if ev["category"] != "update" and RANK.get(ev["severity"], 2) > RANK.get(t.min_severity, 1):
        return False
    return not t.categories or ev["category"] in t.categories


async def dispatch(events: list[dict], now: datetime | None = None) -> int:
    """Send alert events to every matching target. Never raises; returns messages sent."""
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        targets = db.query(NotificationTarget).filter(NotificationTarget.enabled.is_(True)).all()
        prepared = [(t.id, t.name, t.kind, decrypt_json(t.secret), t) for t in targets]
    if not prepared:
        return 0
    base = app_settings().get("base_url") or ""
    sent = 0
    for ev in events:
        for tid, name, kind, secret, t in prepared:
            if not wants(t, ev):
                continue
            key = (tid, f"{ev['event']}:{ev['fingerprint']}")
            last = _last_sent.get(key)
            if last and now - last < COOLDOWN:
                continue
            _last_sent[key] = now
            title, body = compose(ev, base)
            entry = {"ts": now.isoformat(), "target": name, "target_id": tid, "title": title, "event": ev["event"], "ok": True}
            try:
                await send(kind, secret, title, body, _apprise_type(ev["severity"], ev["event"]))
                sent += 1
            except NotifyError as e:
                entry.update(ok=False, error=str(e))
                log.warning("Notification to %s failed: %s", name, e)
            except Exception as e:  # noqa: BLE001 - a broken target must not stop alerting
                entry.update(ok=False, error=f"Unexpected error ({e.__class__.__name__})")
                log.warning("Notification to %s failed: %s", name, e.__class__.__name__)
            _record(entry)
    return sent
