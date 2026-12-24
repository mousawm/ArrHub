"""Connector framework.

Every integration type is a subclass of ``BaseConnector`` with a ``meta`` describing
it (catalog card, connection form fields, capabilities, sidebar section). The UI is
generated entirely from this metadata, so adding an app type = one connector file
(+ its tab / widget components on the frontend).
"""
from __future__ import annotations

import asyncio
import logging
import ssl
import time
from dataclasses import dataclass, field
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar, Literal

import httpx
from pydantic import BaseModel

from ..redact import mask_secrets

log = logging.getLogger("arrhub.connectors")

Section = Literal["media", "indexers", "requests", "infrastructure"]
ErrorKind = Literal["unreachable", "timeout", "tls", "auth", "not_found", "bad_response", "config", "validation", "unknown"]

ERROR_HINTS: dict[str, str] = {
    "unreachable": "Could not connect. Check the IP/port, that the app is running, and firewall rules between the LXCs.",
    "timeout": "The app did not respond in time. It may be overloaded or the address is wrong.",
    "tls": "TLS/SSL handshake failed. If the app uses a self-signed certificate, turn off 'Verify TLS'; if it is plain HTTP, turn off 'HTTPS'.",
    "auth": "The app rejected the credentials. Double-check the API key / token.",
    "not_found": "The app answered but the API path was not found. Check the URL base (e.g. /sonarr) and that this is the right app.",
    "bad_response": "The app answered with something unexpected. Is this the right app on this port?",
    "config": "The connection settings are incomplete.",
    "validation": "The app didn't accept the values it was given.",
    "unknown": "Unexpected error.",
}


class FieldSpec(BaseModel):
    key: str
    label: str
    type: Literal["text", "password", "number", "select"] = "text"
    required: bool = True
    secret: bool = False
    placeholder: str = ""
    help: str = ""
    where_to_find: str = ""  # "Where do I find this?" tooltip
    options: list[str] = []


class Capabilities(BaseModel):
    has_status: bool = True
    has_health: bool = False
    has_queue: bool = False
    has_library: bool = False
    has_settings: bool = False
    has_logs: bool = False
    has_sessions: bool = False
    has_power_actions: bool = False
    has_manual_import: bool = False
    has_requests: bool = False
    has_indexers: bool = False
    has_subtitles: bool = False
    has_translations: bool = False
    has_downloads: bool = False
    has_history: bool = False
    has_stats: bool = False
    has_linked_apps: bool = False
    has_users: bool = False
    has_tasks: bool = False
    has_templates: bool = False
    has_custom_formats: bool = False
    home_widget: bool = True


class FeatureToggle(BaseModel):
    key: str
    label: str
    help: str = ""
    default: bool = False
    danger: bool = False


class ConnectorMeta(BaseModel):
    type: str
    name: str
    description: str
    section: Section
    nav: Literal["section", "tools"] = "section"  # "tools": shown under Tools in the sidebar, not in its section
    has_web_ui: bool = True  # False: no 'Open native UI' button (API-only apps)
    default_port: int
    default_url_base: str = ""
    default_https: bool = False
    default_verify_tls: bool = True
    accent: str  # tailwind-ish hex
    icon: str  # lucide icon name used for the monogram tile
    auth_method: str
    api_version: str
    docs_url: str = ""
    fields: list[FieldSpec] = []
    capabilities: Capabilities = Capabilities()
    feature_toggles: list[FeatureToggle] = []
    notes: str = ""  # shown in the form (e.g. limitations)


@dataclass
class ConnectionConfig:
    host: str
    port: int
    url_base: str = ""
    use_https: bool = False
    verify_tls: bool = True
    credentials: dict[str, Any] = field(default_factory=dict)
    timeout: float = 8.0

    @property
    def base_url(self) -> str:
        host = self.host.strip().rstrip("/")
        for prefix in ("http://", "https://"):
            if host.lower().startswith(prefix):
                host = host[len(prefix):]
        if ":" in host and not host.startswith("["):
            if host.count(":") > 1:  # bare IPv6
                host = f"[{host}]"
        base = "/" + self.url_base.strip("/") if self.url_base.strip("/") else ""
        return f"{'https' if self.use_https else 'http'}://{host}:{self.port}{base}"


class TestResult(BaseModel):
    ok: bool
    version: str | None = None
    latency_ms: int | None = None
    error_kind: ErrorKind | None = None
    message: str = ""
    hint: str = ""
    details: dict[str, Any] = {}


class ConnectorError(Exception):
    """The message often quotes the app, so credentials are masked here, for everything that shows, stores or logs it.
    `said` is only the app's own sentence, when it gave one."""

    def __init__(self, kind: ErrorKind, message: str, status_code: int | None = None, said: str | None = None) -> None:
        message = mask_secrets(message)
        super().__init__(message)
        self.kind, self.message, self.status_code, self.said = kind, message, status_code, mask_secrets(said)


def _said(resp: httpx.Response) -> str | None:
    """The sentence in a Servarr-style error: {"message": "…", "description": "…"}."""
    try:
        body = resp.json()
    except ValueError:
        return None
    said = body.get("message") if isinstance(body, dict) else None
    return said.strip()[:300] or None if isinstance(said, str) else None


def _validation_message(resp: httpx.Response) -> str | None:
    """Servarr-style validation failures: [{propertyName, errorMessage, severity}] → readable text."""
    try:
        body = resp.json()
    except ValueError:
        return None
    items = body if isinstance(body, list) else (body.get("errors") if isinstance(body, dict) else None)
    if not isinstance(items, list):
        return None
    msgs = []
    for v in items[:10]:
        if isinstance(v, dict) and v.get("errorMessage"):
            prop = v.get("propertyName") or ""
            msgs.append(f"{prop}: {v['errorMessage']}" if prop and prop not in v["errorMessage"] else v["errorMessage"])
    return "; ".join(msgs) or None


class BaseConnector:
    meta: ClassVar[ConnectorMeta]
    retries: ClassVar[int] = 1

    def __init__(self, cfg: ConnectionConfig, memo: dict[str, tuple[float, Any]] | None = None) -> None:
        self.cfg = cfg
        self.creds = cfg.credentials or {}
        self._client: httpx.AsyncClient | None = None
        # Per-integration cache that survives across polls (owned by the poller) for heavy calls.
        self.memo: dict[str, tuple[float, Any]] = memo if memo is not None else {}
        self.partial_errors: list[str] = []

    # ---- HTTP plumbing -------------------------------------------------
    def default_headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": "ArrHub/1.0"}

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.cfg.base_url, headers=self.default_headers(),
                verify=self.cfg.verify_tls if self.cfg.use_https else True,
                timeout=httpx.Timeout(self.cfg.timeout, connect=min(5.0, self.cfg.timeout)),
                follow_redirects=False, trust_env=False,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()

    async def request(self, method: str, path: str, *, expect_json: bool = True, retry: bool = True, **kw: Any) -> Any:
        """retry=False for GET requests that change state (e.g. SABnzbd's API) so they are never sent twice."""
        attempts = self.retries + 1 if method.upper() == "GET" and retry else 1
        last: ConnectorError | None = None
        for i in range(attempts):
            try:
                resp = await self.client().request(method, path, **kw)
            except httpx.ConnectTimeout as e:
                last = ConnectorError("timeout", f"Connection timed out ({e.__class__.__name__})")
            except httpx.ReadTimeout:
                last = ConnectorError("timeout", "The app took too long to respond")
            except httpx.ConnectError as e:
                if _is_tls_error(e):
                    raise ConnectorError("tls", f"TLS error: {_root_msg(e)}") from e
                last = ConnectorError("unreachable", f"Connection failed: {_root_msg(e)}")
            except (httpx.RemoteProtocolError, httpx.ReadError) as e:
                hint = " (is the app serving HTTPS while 'HTTPS' is off?)" if not self.cfg.use_https else ""
                raise ConnectorError("bad_response", f"Protocol error: {_root_msg(e)}{hint}") from e
            except httpx.HTTPError as e:
                last = ConnectorError("unknown", f"{e.__class__.__name__}: {_root_msg(e)}")
            else:
                return self._handle(resp, expect_json)
            if i + 1 < attempts:
                await asyncio.sleep(0.4 * (i + 1))
        assert last is not None
        raise last

    def _handle(self, resp: httpx.Response, expect_json: bool) -> Any:
        if resp.status_code in (401, 403):
            raise ConnectorError("auth", f"HTTP {resp.status_code}: credentials rejected", resp.status_code)
        if resp.status_code == 404:
            raise ConnectorError("not_found", f"HTTP 404 for {resp.request.url.path}", 404, _said(resp))
        if 300 <= resp.status_code < 400:
            loc = resp.headers.get("location", "")
            if "login" in loc.lower():
                raise ConnectorError("auth", "Redirected to a login page: credentials missing or rejected", resp.status_code)
            raise ConnectorError("bad_response", f"Unexpected redirect to {loc or '?'} (check HTTPS and URL base)", resp.status_code)
        if resp.status_code == 400:
            msg = _validation_message(resp)
            if msg:
                raise ConnectorError("validation", msg, 400)
        if resp.status_code >= 400:
            raise ConnectorError("bad_response", f"HTTP {resp.status_code}: {mask_secrets(resp.text)[:200]}", resp.status_code, _said(resp))
        if not expect_json:
            return resp
        try:
            return resp.json()
        except ValueError as e:
            raise ConnectorError("bad_response", "Expected JSON but got something else. Wrong app or URL base?") from e

    async def get(self, path: str, **kw: Any) -> Any:
        return await self.request("GET", path, **kw)

    # ---- Connector API -------------------------------------------------
    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        """Validate the connection and credentials. Return (version, extra details)."""
        raise NotImplementedError

    async def fetch_summary(self) -> dict[str, Any]:
        """Read-only stats for the Home widget / summary strip / alerts. Override per app."""
        return {}

    async def memoized(self, key: str, ttl: float, factory: Callable[[], Awaitable[Any]]) -> Any:
        """Cache an expensive call (e.g. full library lists) across polls."""
        now = time.monotonic()
        hit = self.memo.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
        value = await factory()
        self.memo[key] = (now, value)
        return value

    async def soft(self, **calls: Awaitable[Any]) -> dict[str, Any]:
        """Run calls concurrently. A failing call yields None and is recorded in partial_errors,
        so one broken endpoint never blanks the whole widget."""
        keys = list(calls)
        results = await asyncio.gather(*calls.values(), return_exceptions=True)
        out: dict[str, Any] = {}
        for k, r in zip(keys, results):
            if isinstance(r, BaseException):
                msg = r.message if isinstance(r, ConnectorError) else mask_secrets(f"{r.__class__.__name__}: {r}")
                self.partial_errors.append(f"{k}: {msg}")
                log.debug("%s partial failure %s: %s", self.meta.type, k, msg)
                out[k] = None
            else:
                out[k] = r
        return out

    async def poll(self) -> tuple["TestResult", dict[str, Any] | None, str | None]:
        """Status check + summary in one HTTP session (used by the background poller)."""
        res = await self.test_connection(close=False)
        summary: dict[str, Any] | None = None
        error: str | None = None
        try:
            if res.ok:
                summary = await self.fetch_summary()
                if self.partial_errors:
                    summary["_partial"] = self.partial_errors
        except ConnectorError as e:
            error = e.message
        except Exception as e:  # noqa: BLE001
            log.exception("Connector %s summary failed", self.meta.type)
            error = mask_secrets(f"{e.__class__.__name__}: {e}")
        finally:
            await self.aclose()
        return res, summary, error

    async def test_connection(self, close: bool = True) -> TestResult:
        missing = [f.label for f in self.meta.fields if f.required and not str(self.creds.get(f.key) or "").strip()]
        if missing or not self.cfg.host.strip():
            return TestResult(ok=False, error_kind="config", message="Missing: " + ", ".join(missing or ["Host"]),
                              hint=ERROR_HINTS["config"])
        start = time.perf_counter()
        try:
            version, details = await self.fetch_version()
            return TestResult(ok=True, version=version, latency_ms=_ms(start), message="Connected", details=details)
        except ConnectorError as e:
            return TestResult(ok=False, latency_ms=_ms(start), error_kind=e.kind, message=e.message, hint=ERROR_HINTS[e.kind])
        except Exception as e:  # noqa: BLE001 - never let a connector crash the caller
            log.exception("Connector %s test failed", self.meta.type)
            return TestResult(ok=False, latency_ms=_ms(start), error_kind="unknown", message=mask_secrets(str(e)) or e.__class__.__name__,
                              hint=ERROR_HINTS["unknown"])
        finally:
            if close:
                await self.aclose()


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _root_msg(e: BaseException) -> str:
    while e.__cause__ or e.__context__:
        e = e.__cause__ or e.__context__  # type: ignore[assignment]
    return str(e) or e.__class__.__name__


def _is_tls_error(e: BaseException) -> bool:
    cur: BaseException | None = e
    while cur is not None:
        if isinstance(cur, ssl.SSLError) or "SSL" in str(cur) or "CERTIFICATE" in str(cur).upper():
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def api_key_field(where: str, key: str = "api_key", label: str = "API key") -> FieldSpec:
    return FieldSpec(key=key, label=label, type="password", secret=True, placeholder="32-character key",
                     where_to_find=where)


def how_far(pct: float, left: float | None = None) -> float:
    """How far a download is, 0-100. Only a finished one is at 100: one that misses its last bytes isn't rounded up to it."""
    done = pct >= 100 and not (left or 0) > 0
    return 100.0 if done else min(99.9, round(max(0.0, pct), 1))


def how_far_text(pct: float | None) -> str:
    """The same in words: "42%", but "99.9%" rather than "100%" for what isn't finished."""
    p = pct or 0
    return f"{p:.0f}%" if p >= 100 or round(p) < 100 else f"{int(p * 10 + 1e-6) / 10:.1f}%"


def pct(used: float | None, total: float | None) -> float | None:
    if not total or used is None:
        return None
    return round(100.0 * float(used) / float(total), 1)


def info_section(title: str, rows: list[tuple[str, Any]] | list[tuple[str, Any, str]]) -> dict[str, Any]:
    """Generic status card: rows are (label, value[, tone]); empty values are dropped."""
    out = []
    for r in rows:
        label, value = r[0], r[1]
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            value = "Yes" if value else "No"
        out.append({"label": label, "value": str(value), "tone": r[2] if len(r) > 2 else None})
    return {"title": title, "rows": out}


def ref(type_: str, title: str | None, tmdb: Any = None, tvdb: Any = None, imdb: Any = None, year: Any = None) -> dict[str, Any] | None:
    """Cross-app identity of a movie/series, used by the Media Timeline. None when nothing identifies it."""
    def num(v: Any) -> int | None:
        try:
            return int(v) if v not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            return None
    out = {"type": "series" if type_ in ("tv", "series", "show", "episode") else "movie", "title": title,
           "tmdb": num(tmdb), "tvdb": num(tvdb), "imdb": str(imdb) if imdb else None, "year": num(year)}
    return out if (out["tmdb"] or out["tvdb"] or out["imdb"] or title) else None


def same_title(want: dict[str, Any], have: dict[str, Any], kind: str) -> bool:
    """Whether two sets of ids name the same title. The first id both have decides, and without one it's a no: a name is
    not enough to delete something. TVDB goes first for series, as their TMDB ids are mapped by hand and can differ."""
    for k in ("tvdb", "tmdb", "imdb") if kind == "series" else ("tmdb", "imdb"):
        if want.get(k) and have.get(k):
            return str(want[k]) == str(have[k])
    return False


def event(ts: Any, kind: str, title: str, detail: str = "", path: str | None = None, timeline: dict | None = None,
          external: str | None = None) -> dict[str, Any]:
    """Activity/timeline event. `path` is relative to the integration's ArrHub tab (e.g. 'queue?id=…');
    `external` is relative to the app's own web UI. The routers turn both into full links."""
    return {"ts": iso_ts(ts), "kind": kind, "title": title, "detail": detail, "path": path, "timeline": timeline, "external": external}


def iso_ts(v: Any) -> str | None:
    """Accept ISO strings or unix seconds; return ISO-8601 UTC."""
    from datetime import datetime, timezone
    if v in (None, "", 0):
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        return datetime.fromtimestamp(int(v), timezone.utc).isoformat()
    return str(v)
