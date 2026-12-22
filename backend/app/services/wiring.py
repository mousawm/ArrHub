"""Connections (D44): find apps on the network, learn about others from the apps already added, and check that they're
all connected to each other, with one-click fixes that go through the same settings code as the app pages."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from ..connectors import get_connector_class
from ..connectors.base import ConnectionConfig, ConnectorError
from ..crypto import decrypt_json
from ..db import Integration
from .crossapp import _run, app_ref, gather, web_base
from .poller import poller

ARR_NAMES = {"sonarr": "Sonarr", "radarr": "Radarr"}
CLIENT_IMPL = {"qbittorrent": "QBittorrent", "sabnzbd": "Sabnzbd"}
MAX_HOSTS = 256
# type → ports worth trying (the default first)
PORTS: dict[str, tuple[int, ...]] = {"sonarr": (8989,), "radarr": (7878,), "prowlarr": (9696,), "bazarr": (6767,), "seerr": (5055,), "qbittorrent": (8080, 8090), "sabnzbd": (8080, 8085),
                                     "plex": (32400,), "jellyfin": (8096,), "lingarr": (9876,), "proxmox": (8006,)}
# container names people usually give these apps; they resolve when ArrHub shares a Docker network with them
CONTAINERS = {"sonarr": "sonarr", "radarr": "radarr", "prowlarr": "prowlarr", "bazarr": "bazarr", "seerr": "seerr", "overseerr": "seerr", "jellyseerr": "seerr",
              "qbittorrent": "qbittorrent", "sabnzbd": "sabnzbd", "plex": "plex", "jellyfin": "jellyfin", "lingarr": "lingarr"}
TITLES = [("prowlarr", r"prowlarr"), ("sonarr", r"sonarr"), ("radarr", r"radarr"), ("bazarr", r"bazarr"), ("seerr", r"(over|jelly)?seerr"), ("qbittorrent", r"qbittorrent"),
          ("sabnzbd", r"sabnzbd"), ("jellyfin", r"jellyfin"), ("lingarr", r"lingarr"), ("plex", r"plex")]


class WiringError(Exception):
    pass


# ---- addresses ----------------------------------------------------------------------------
def split_url(url: str | None) -> tuple[str, int | None, bool, str]:
    """host, port, https, path"""
    u = urlparse(url if "://" in (url or "") else f"http://{url or ''}")
    try:
        port = u.port
    except ValueError:
        port = None
    return (u.hostname or "").lower(), port or (443 if u.scheme == "https" else 80), u.scheme == "https", u.path.rstrip("/")


def address(row: Integration) -> tuple[str, int, bool, str]:
    host, port, https, path = split_url(web_base(row))
    return host, port or row.port, https, path


def _loopback(host: str) -> bool:
    if host in ("localhost", "host.docker.internal"):
        return host == "localhost"
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def same_app(row: Integration, host: str | None, port: Any, siblings: int = 1) -> str | None:
    """Does this address belong to that app? "exact", "likely" (another name for it, same port), or None."""
    h, p, _, _ = address(row)
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if port != p:
        return None
    if (host or "").strip().lower() == h:
        return "exact"
    # Docker names, localhost and reverse-proxy names differ from the address ArrHub uses. With two apps of the same
    # kind on one port there's no telling which is meant.
    both_ips = _is_ip(host) and _is_ip(h) and not _loopback(str(host).lower())
    return "likely" if siblings == 1 and not both_ips else None


def _is_ip(host: Any) -> bool:
    try:
        ipaddress.ip_address(str(host))
        return True
    except ValueError:
        return False


# ---- wiring checks --------------------------------------------------------------------------
@dataclass
class Link:
    id: str
    kind: str
    source: Integration
    target: Integration | None
    state: str  # ok | missing | off | unknown
    title: str
    detail: str = ""
    fix_label: str | None = None
    fix: Callable[[], Awaitable[Any]] | None = field(default=None, repr=False)
    blocked: str | None = None  # why there's no fix

    def out(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "from": app_ref(self.source), "to": app_ref(self.target) if self.target else None, "state": self.state, "title": self.title,
                "detail": self.detail, "fix": self.fix_label if self.fix and not self.blocked else None, "blocked": self.blocked}


def _guard(link: Link, writer: Integration, shared: list[Integration]) -> Link:
    """No fix when the app is read-only, or when an address only works from ArrHub's own machine."""
    if (writer.options or {}).get("read_only"):
        link.blocked = f"{writer.name} is read-only in ArrHub"
    elif bad := next((r for r in shared if _loopback(address(r)[0])), None):
        link.blocked = f"ArrHub reaches {bad.name} at {address(bad)[0]}, which other apps can't use. Give it its network address in Settings first."
    return link


def _key(row: Integration) -> str:
    return decrypt_json(row.credentials).get("api_key") or ""


async def check(rows: list[Integration]) -> dict[str, Any]:
    links, errors = await _links([r for r in rows if r.enabled])
    order = {"missing": 0, "off": 1, "unknown": 2, "ok": 3}
    links.sort(key=lambda x: order[x.state])
    return {"links": [x.out() for x in links], "errors": errors}


async def _links(rows: list[Integration]) -> tuple[list[Link], list[dict]]:
    def of(*types: str) -> list[Integration]:
        return [r for r in rows if r.type in types and poller.snapshot(r).state != "offline"]
    arrs, clients = of("sonarr", "radarr"), of("qbittorrent", "sabnzbd")
    out: list[Link] = []
    errors: list[dict] = []

    async def load(sources: list[Integration], fn: Callable[[Any], Awaitable[Any]]) -> list[tuple[Integration, Any]]:
        ok, bad = await gather(sources, fn, 12)
        errors.extend(bad)
        return ok

    async def fresh_clients(c: Any) -> dict[str, Any]:
        c.memo.pop("downloadclients", None)
        return await c.soft(clients=c.download_clients(), media=c.get(f"{c.api_prefix}/config/mediamanagement"))
    prow, arr, seerr, baz, ling = await asyncio.gather(
        load(of("prowlarr") if arrs else [], lambda c: c.applications()),
        load(arrs, fresh_clients),
        load(of("seerr") if arrs else [], lambda c: c.soft(radarr=c._list_load("radarr"), sonarr=c._list_load("sonarr"))),
        load(of("bazarr") if arrs else [], lambda c: c._settings()),
        load(of("lingarr") if arrs else [], lambda c: c._form_load("integrations")),
    )
    n = {t: sum(1 for r in rows if r.type == t) for t in {r.type for r in rows}}

    for p, data in prow:
        for a in arrs:
            hits = [x for x in data["items"] if (x.get("implementation") or "").lower() == a.type]
            hit = next((x for x in hits if same_app(a, *split_url(x.get("base_url"))[:2], n[a.type])), None)
            link = Link(f"{p.id}>{a.id}:indexers", "indexers", p, a, "ok" if hit else "missing", f"{p.name} sends indexers to {a.name}")
            if hit and hit.get("sync_level") == "disabled":
                link.state, link.detail = "off", f"It's set up in {p.name}, but syncing is turned off"
            elif not hit:
                link.detail = f"{a.name} doesn't get its indexers from {p.name}"
                link.fix_label = f"Add {a.name} to {p.name}"
                link.fix = lambda p=p, a=a: _run(p, lambda c: c.settings_provider_save("applications", None, {
                    "template": ARR_NAMES[a.type], "name": a.name, "props": {"syncLevel": "fullSync"},
                    "fields": {"prowlarrUrl": web_base(p), "baseUrl": web_base(a), "apiKey": _key(a)}}), 40)
            out.append(_guard(link, p, [p, a]))

    for a, data in arr:
        found = data["clients"]
        if found is None:
            continue
        for d in clients:
            hits = [x for x in found if x["implementation"] == d.type]
            hit = next((x for x in hits if same_app(d, x["host"], x["port"], n[d.type])), None)
            link = Link(f"{a.id}>{d.id}:downloads", "downloads", a, d, "ok" if hit else "missing", f"{a.name} downloads with {d.name}")
            if hit and not hit["enabled"]:
                link.state, link.detail = "off", f"It's set up in {a.name}, but turned off"
            elif not hit:
                link.detail = f"{a.name} doesn't know {d.name}"
                link.fix_label = f"Add {d.name} to {a.name}"
                link.fix = lambda a=a, d=d: _run(a, lambda c: c.settings_provider_save("downloadclient", None, _client_body(d)), 40)
            out.append(_guard(link, a, [d]))
        media = data["media"]
        if isinstance(media, dict) and "copyUsingHardlinks" in media:
            on = bool(media["copyUsingHardlinks"])
            link = Link(f"{a.id}:hardlinks", "hardlinks", a, None, "ok" if on else "off", f"{a.name} imports with hardlinks",
                        "" if on else "Imports are copied, so everything that's still seeding takes up its space twice")
            if not on:
                link.fix_label = f"Turn on hardlinks in {a.name}"
                link.fix = lambda a=a: _run(a, lambda c: c.settings_config_save("mediamanagement", {"copyUsingHardlinks": True}), 20)
            out.append(_guard(link, a, []))

    for s, data in seerr:
        for a in arrs:
            servers = data[a.type]
            if servers is None:
                continue
            hit = next((x for x in servers if same_app(a, x.get("hostname"), x.get("port"), n[a.type])), None)
            link = Link(f"{s.id}>{a.id}:requests", "requests", s, a, "ok" if hit else "missing", f"{s.name} sends requests to {a.name}")
            if not hit:
                link.detail = f"Approved {'movies' if a.type == 'radarr' else 'shows'} don't reach {a.name}"
                link.fix_label = f"Add {a.name} to {s.name}"
                h, port, https, path = address(a)
                body = {"name": a.name, "hostname": h, "port": port, "useSsl": https, "apiKey": _key(a), "baseUrl": path, "isDefault": not servers, "syncEnabled": True}
                link.fix = lambda s=s, a=a, body=body: _run(s, lambda c: c.settings_resource_save(a.type, None, body), 40)
            out.append(_guard(link, s, [a]))

    for b, data in baz:
        for a in arrs:
            sec = data.get(a.type) or {}
            on = bool((data.get("general") or {}).get(f"use_{a.type}"))
            match = same_app(a, sec.get("ip"), sec.get("port"), n[a.type])
            if on and not match and n[a.type] > 1:
                continue  # Bazarr handles one of each; the other one is covered
            link = Link(f"{b.id}>{a.id}:subtitles", "subtitles", b, a, "ok" if on and match else "missing", f"{b.name} finds subtitles for {a.name}")
            if not on:
                link.detail = f"{b.name} doesn't look after {a.name}'s {'movies' if a.type == 'radarr' else 'episodes'}"
            elif not match:
                link.detail = f"{b.name} points to {sec.get('ip')}:{sec.get('port')} instead"
            if link.state != "ok":
                link.fix_label = f"Connect {b.name} to {a.name}"
                h, port, https, path = address(a)
                body = {f"general.use_{a.type}": True, f"{a.type}.ip": h, f"{a.type}.port": port, f"{a.type}.base_url": path or "/", f"{a.type}.ssl": https, f"{a.type}.apikey": _key(a)}
                link.fix = lambda b=b, a=a, body=body: _run(b, lambda c: c.settings_config_save(a.type, body), 40)
            out.append(_guard(link, b, [a]))

    for g, data in ling:
        for a in arrs:
            if f"{a.type}_url" not in data:
                continue
            host, port, _, _ = split_url(data.get(f"{a.type}_url"))
            match = bool(host) and same_app(a, host, port, n[a.type])
            if host and not match and n[a.type] > 1:
                continue
            link = Link(f"{g.id}>{a.id}:translation", "translation", g, a, "ok" if match else "missing", f"{g.name} translates for {a.name}")
            if not match:
                link.detail = f"{g.name} points to {host}:{port} instead" if host else f"{g.name} can't see {a.name}'s {'movies' if a.type == 'radarr' else 'episodes'}"
                link.fix_label = f"Connect {g.name} to {a.name}"
                body = {f"{a.type}_url": web_base(a), f"{a.type}_api_key": _key(a)}
                link.fix = lambda g=g, body=body: _run(g, lambda c: c.settings_config_save("integrations", body), 40)
            out.append(_guard(link, g, [a]))
    return out, errors


def _client_body(d: Integration) -> dict[str, Any]:
    """A new download client in Sonarr/Radarr. The category stays at the app's own suggestion (radarr / tv-sonarr)."""
    host, port, https, path = address(d)
    creds = decrypt_json(d.credentials)
    fields: dict[str, Any] = {"host": host, "port": port, "useSsl": https}
    if path:
        fields["urlBase"] = path
    keys = {"username": "username", "password": "password"} if d.type == "qbittorrent" else {"api_key": "apiKey"}
    fields |= {name: creds[k] for k, name in keys.items() if creds.get(k)}
    return {"template": CLIENT_IMPL[d.type], "name": d.name, "props": {"enable": True}, "fields": fields}


async def fix(rows: list[Integration], ids: list[str]) -> list[dict[str, Any]]:
    """Fix links one by one, checking each against live settings first."""
    out = []
    for lid in ids:
        links, _ = await _links([r for r in rows if r.enabled])  # again each time: a fix can change what the next one sees
        link = next((x for x in links if x.id == lid), None)
        if not link or not link.fix:
            out.append({"id": lid, "ok": link is not None and link.state == "ok", "title": link.title if link else "", "message": "Already connected" if link else "This connection no longer applies"})
            continue
        if link.blocked:
            out.append({"id": lid, "ok": False, "title": link.title, "message": link.blocked})
            continue
        try:
            await link.fix()
            out.append({"id": lid, "ok": True, "title": link.title, "message": link.fix_label})
        except ConnectorError as e:
            out.append({"id": lid, "ok": False, "title": link.title, "message": f"{link.source.name}: {e.message}"})
        except (asyncio.TimeoutError, TimeoutError):
            out.append({"id": lid, "ok": False, "title": link.title, "message": f"{link.source.name} took too long to answer. Check its settings."})
        poller.memo.pop(link.source.id, None)
        poller.poke(link.source.id)
    return out


# ---- learning about apps from the ones already added ------------------------------------------------
def _usable_key(v: Any) -> str:
    """Newer *arr versions return stored keys as asterisks."""
    return v if isinstance(v, str) and v and not set(v) <= {"*"} else ""


async def learn(rows: list[Integration]) -> list[dict[str, Any]]:
    """Apps that the connected apps know about. `key` stays on the server."""
    rows = [r for r in rows if r.enabled and poller.snapshot(r).state != "offline"]
    found: list[dict[str, Any]] = []

    def add(src: Integration, type_: str, host: Any, port: Any, https: bool, path: str = "", key: Any = "", user: str = "") -> None:
        if host and port:
            found.append({"type": type_, "host": str(host).lower(), "port": int(port), "https": https, "path": path.strip("/"), "source": src, "key": _usable_key(key), "username": user or ""})

    async def look(row: Integration) -> None:
        async def go(c: Any) -> None:
            if row.type == "prowlarr":
                for a in await c.get("/api/v1/applications") or []:
                    f = {x.get("name"): x.get("value") for x in a.get("fields") or []}
                    if (t := (a.get("implementation") or "").lower()) in ARR_NAMES:
                        add(row, t, *split_url(f.get("baseUrl")), f.get("apiKey"))
            elif row.type in ARR_NAMES:
                for d in await c.get(f"{c.api_prefix}/downloadclient") or []:
                    f = {x.get("name"): x.get("value") for x in d.get("fields") or []}
                    if (t := (d.get("implementation") or "").lower()) in CLIENT_IMPL:
                        add(row, t, f.get("host"), f.get("port"), bool(f.get("useSsl")), f.get("urlBase") or "", f.get("apiKey"), f.get("username") or "")
            elif row.type == "seerr":
                for t in ARR_NAMES:
                    for x in await c._list_load(t):
                        add(row, t, x.get("hostname"), x.get("port"), bool(x.get("useSsl")), x.get("baseUrl") or "", x.get("apiKey"))
            elif row.type == "bazarr":
                s = await c._settings()
                for t in ARR_NAMES:
                    x = s.get(t) or {}
                    if (s.get("general") or {}).get(f"use_{t}"):
                        add(row, t, x.get("ip"), x.get("port"), bool(x.get("ssl")), x.get("base_url") or "", x.get("apikey"))
            elif row.type == "lingarr":
                s = await c._form_load("integrations")
                for t in ARR_NAMES:
                    if s.get(f"{t}_url"):
                        add(row, t, *split_url(s[f"{t}_url"]), s.get(f"{t}_api_key"))
        try:
            await _run(row, go, 10)
        except (ConnectorError, asyncio.TimeoutError, TimeoutError, ValueError, TypeError):
            pass  # a bonus, never an error
    await asyncio.gather(*(look(r) for r in rows if r.type in ("prowlarr", "seerr", "bazarr", "lingarr", *ARR_NAMES)))
    return found


def unknown_only(found: list[dict[str, Any]], rows: list[Integration]) -> list[dict[str, Any]]:
    """Drop apps that are already in ArrHub, and merge what several apps say about the same one."""
    out: dict[tuple, dict[str, Any]] = {}
    for f in found:
        mine = [r for r in rows if r.type == f["type"]]
        if any(same_app(r, f["host"], f["port"], len(mine)) for r in mine):
            continue
        k = (f["type"], f["host"], f["port"])
        if k not in out or (f["key"] and not out[k]["key"]):
            out[k] = f
    return list(out.values())


def public(f: dict[str, Any]) -> dict[str, Any]:
    return {"type": f["type"], "name": get_connector_class(f["type"]).meta.name, "host": f["host"], "port": f["port"], "https": f["https"], "path": f["path"], "username": f["username"],
            "source": app_ref(f["source"]) if f.get("source") else None, "ready": bool(f["key"]), "sure": f.get("sure", True)}


# ---- looking around the network ------------------------------------------------------------------------
def expand(targets: list[str]) -> list[str]:
    """Hosts to try. Ranges must be private and small: this looks at your own network, nothing else."""
    out: list[str] = []
    for t in targets:
        t = t.strip().lower()
        if "://" in t:
            t = split_url(t)[0]
        if not t:
            continue
        if "/" in t:
            try:
                net = ipaddress.ip_network(t, strict=False)
            except ValueError as e:
                raise WiringError(f"“{t}” isn't a valid range. Use something like 192.168.1.0/24.") from e
            if not net.is_private or net.num_addresses > MAX_HOSTS:
                raise WiringError("Ranges must be private and no larger than /24, like 192.168.1.0/24")
            out += [str(h) for h in net.hosts()]
        elif re.fullmatch(r"[a-z0-9]([a-z0-9.\-]{0,251}[a-z0-9])?", t):
            if _is_ip(t) and not (ipaddress.ip_address(t).is_private or ipaddress.ip_address(t) in ipaddress.ip_network("100.64.0.0/10")):
                raise WiringError("Only addresses on your own network can be searched")
            out.append(t)
        else:
            raise WiringError(f"“{t}” isn't a valid address")
    out = list(dict.fromkeys(out))
    if len(out) > MAX_HOSTS * 2:
        raise WiringError("That's too many addresses at once")
    return out


async def _open(host: str, port: int, timeout: float) -> bool:
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError, TimeoutError, UnicodeError):
        return False
    w.close()
    return True


async def identify(host: str, port: int) -> str | None:
    """Which app answers here, from its public pages only. No credentials are ever sent."""
    base = f"http://{f'[{host}]' if ':' in host else host}:{port}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(4, connect=2), follow_redirects=True, trust_env=False) as c:
        async def fetch(path: str) -> str:
            try:
                async with c.stream("GET", base + path) as r:
                    buf = b""
                    async for chunk in r.aiter_bytes():
                        buf += chunk
                        if len(buf) > 65536:
                            break
                return buf.decode("utf-8", "replace") if r.status_code < 500 else ""
            except (httpx.HTTPError, ValueError):
                return ""
        if port == 32400 or not (page := await fetch("/")):
            return "plex" if "machineIdentifier" in await fetch("/identity") else None
        m = re.search(r"<title[^>]*>([^<]{0,200})</title>", page, re.I)
        title = (m[1] if m else "").lower()
        for t, rx in TITLES:
            if re.search(rf"\b{rx}\b", title):
                return t
        try:
            st = json.loads(await fetch("/api/v1/status") or "null")
            if isinstance(st, dict) and "commitTag" in st:
                return "seerr"
        except ValueError:
            pass
        return None


async def scan(targets: list[str]) -> list[dict[str, Any]]:
    hosts = expand(targets)
    ports = sorted({p for ps in PORTS.values() for p in ps})
    sem = asyncio.Semaphore(256)

    async def probe(host: str, port: int) -> tuple[str, int] | None:
        async with sem:
            return (host, port) if await _open(host, port, 0.8) else None
    jobs = [probe(h, p) for h in hosts for p in ports]
    jobs += [probe(name, p) for name, t in CONTAINERS.items() if name not in hosts for p in PORTS[t][:1]]
    opened = [x for x in await asyncio.gather(*jobs) if x]
    sem2 = asyncio.Semaphore(24)

    async def who(host: str, port: int) -> dict[str, Any] | None:
        if port == 8006:
            t: str | None = "proxmox"
            sure = False
        else:
            async with sem2:
                t = await identify(host, port)
            sure = t is not None
        return {"type": t, "host": host, "port": port, "https": t == "proxmox", "path": "", "source": None, "key": "", "username": "", "sure": sure} if t else None
    return [x for x in await asyncio.gather(*(who(h, p) for h, p in opened)) if x]


def suggest_targets(rows: list[Integration], request_host: str | None) -> list[str]:
    """Where to look by default: the /24 networks the added apps are on, or the one ArrHub was opened from."""
    hosts = [address(r)[0] for r in rows] or ([request_host] if request_host else [])
    out = []
    for h in hosts:
        if _is_ip(h) and not _loopback(h):
            ip = ipaddress.ip_address(h)
            if ip.version == 4 and ip.is_private:
                out.append(str(ipaddress.ip_network(f"{h}/24", strict=False)))
        elif h and not _loopback(h):
            out.append(h)
    return list(dict.fromkeys(out))[:4]


def config_for(f: dict[str, Any]) -> ConnectionConfig:
    return ConnectionConfig(host=f["host"], port=f["port"], url_base=f["path"], use_https=f["https"], credentials={"api_key": f["key"]})
