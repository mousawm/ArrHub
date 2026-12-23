from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from ..connectors import get_connector_class
from ..connectors.base import ConnectorError
from ..db import Alert, Integration, User, get_db
from ..security import get_current_user
from ..services.attention import attention
from ..services.integrations import connection_config
from ..services.poller import poller

router = APIRouter(prefix="/api", tags=["home"], dependencies=[Depends(get_current_user)])

DOWNLOADERS = {"qbittorrent", "sabnzbd"}
PLAYERS = {"jellyfin", "plex"}
STORAGE_LOW_PCT_FREE = 15.0

# Only these image paths may be proxied, per app type (prevents using ArrHub as an open proxy).
IMAGE_PATHS = {
    "jellyfin": re.compile(r"^/Items/[A-Za-z0-9-]+/Images/Primary$"),
    "plex": re.compile(r"^/library/metadata/\d+/(thumb|art)(/\d+)?$"),
    "sonarr": re.compile(r"^/MediaCover/\d+/poster(-250|-500)?\.jpg$"),
    "radarr": re.compile(r"^/MediaCover/\d+/poster(-250|-500)?\.jpg$"),
    # Seerr: TMDB poster paths, fetched server-side from settings.tmdb_image_base
    "seerr": re.compile(r"^/t/p/w(92|154|185|300|342|500)/[A-Za-z0-9_\-]+\.(jpg|png)$"),
}


def bell_count(db: Session) -> int:
    now = datetime.now(timezone.utc)
    rows = db.query(Alert).filter(Alert.resolved_at.is_(None), Alert.acknowledged_at.is_(None),
                                  Alert.severity.in_(("warning", "error"))).all()
    return sum(1 for a in rows if not a.snoozed_until or _aware(a.snoozed_until) <= now)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def lxc_for(vmid: str | None) -> dict | None:
    if not vmid:
        return None
    for iid, s in poller.summaries.items():
        g = (s.get("guests") or {}).get(str(vmid)) if isinstance(s, dict) else None
        if g:
            return {k: g.get(k) for k in ("vmid", "name", "type", "status", "cpu", "mem", "maxmem", "mem_pct")} | {"proxmox_id": iid}
    return None


def build_strip(rows: list[Integration], warnings: int, rules_off: int = 0) -> dict:
    snaps = {r.id: poller.snapshot(r) for r in rows}
    online = [r for r in rows if snaps[r.id].state == "online"]
    strip: dict = {"health": {"online": len(online), "total": len(rows), "warnings": warnings, "rules_off": rules_off,
                               "checking": sum(1 for s in snaps.values() if s.state == "pending")}}
    sums = {r.id: poller.summaries.get(r.id) or {} for r in online}

    dl = [r for r in rows if r.type in DOWNLOADERS]
    if dl:
        live = [sums[r.id] for r in dl if r.id in sums]
        strip["downloads"] = {
            "dl_speed": sum(s.get("dl_speed") or 0 for s in live) if live else None,
            "active": sum(s.get("downloading") or 0 for s in live) if live else None,
            "waiting": sum(s.get("waiting") or 0 for s in live) if live else None,
            "clients_online": len(live), "clients": len(dl),
        }
    pl = [r for r in rows if r.type in PLAYERS]
    if pl:
        live = [sums[r.id] for r in pl if r.id in sums]
        strip["playing"] = {"streams": sum(s.get("stream_count") or 0 for s in live) if live else None,
                            "transcode": sum(s.get("transcode") or 0 for s in live) if live else None}
    rq = [r for r in rows if r.type == "seerr"]
    if rq:
        live = [sums[r.id] for r in rq if r.id in sums]
        strip["requests"] = {"pending": sum(s.get("pending") or 0 for s in live) if live else None}

    pools = []
    for r in online:
        s = sums[r.id]
        for st in s.get("storage") or []:
            total, free = st.get("total"), st.get("free")
            if free is None and st.get("used") is not None and total:  # Proxmox pools report used/total
                free = total - st["used"]
            if total:
                pools.append({"label": st.get("path") or st.get("id"), "app": r.name, "integration_id": r.id,
                              "free": free, "total": total, "pct_free": round(100 * (free or 0) / total, 1)})
    if pools:
        lowest = min(pools, key=lambda p: p["pct_free"])
        strip["storage"] = lowest | {"low": lowest["pct_free"] < STORAGE_LOW_PCT_FREE, "pools": len(pools)}
    return strip


@router.get("/home")
def home(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(Integration).filter(Integration.enabled.is_(True)).order_by(Integration.sort_order, Integration.id).all()
    widgets = {}
    for r in rows:
        widgets[r.id] = {
            "summary": poller.summaries.get(r.id),
            "summary_error": poller.summary_errors.get(r.id),
            "history": list(poller.history.get(r.id, [])),
            "lxc": lxc_for(r.proxmox_vmid),
        }
    now = attention(db, rows, user.id)
    return {"strip": build_strip(rows, len(now["items"]), now["rules_off"]), "attention": now["items"], "widgets": widgets,
            "generated_at": datetime.now(timezone.utc)}


@router.post("/home/refresh")
async def refresh():
    await poller.refresh_all()
    return {"ok": True}


@router.get("/integrations/{iid}/image")
async def image(iid: int, path: str = Query(max_length=300), db: Session = Depends(get_db)):
    row = db.get(Integration, iid)
    rule = IMAGE_PATHS.get(row.type) if row else None
    if not row or not rule or not rule.match(path):
        raise HTTPException(404, "Image not available")
    if row.type == "seerr":
        return await fetch_public_image("tmdb", path)
    connector = get_connector_class(row.type)(connection_config(row))
    try:
        if row.type == "plex":
            resp = await connector.request("GET", "/photo/:/transcode", expect_json=False,
                                           params={"width": 240, "height": 360, "minSize": 1, "upscale": 1, "url": path},
                                           headers={"Accept": "image/*"})
        elif row.type == "jellyfin":
            resp = await connector.request("GET", path, expect_json=False, params={"maxHeight": 360, "quality": 85},
                                           headers={"Accept": "image/*"})
        elif row.type in ("sonarr", "radarr"):
            # /MediaCover/... only accepts a browser login (with Forms auth it redirects to /login);
            # the API's own mediacover route serves the same files and accepts the API key.
            api_path = f"{connector.api_prefix}/mediacover/{path.removeprefix('/MediaCover/')}"
            resp = await connector.request("GET", api_path, expect_json=False, headers={"Accept": "image/*"})
        else:
            resp = await connector.request("GET", path, expect_json=False, headers={"Accept": "image/*"})
    except ConnectorError as e:
        raise HTTPException(502, e.message) from e
    finally:
        await connector.aclose()
    ctype = resp.headers.get("content-type", "image/jpeg")
    if not ctype.startswith("image/"):
        raise HTTPException(502, "Upstream did not return an image")
    return Response(resp.content, media_type=ctype, headers={"Cache-Control": "private, max-age=86400"})


async def fetch_public_image(source: str, path: str) -> Response:
    """A poster from TMDB or TheTVDB, fetched server-side. Callers check `path` against an allow-list first."""
    import httpx

    from ..config import get_settings
    s = get_settings()
    base = (s.tmdb_image_base if source == "tmdb" else s.tvdb_image_base).rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
            resp = await c.get(base + path)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Poster unavailable: {e.__class__.__name__}") from e
    if resp.status_code != 200 or not resp.headers.get("content-type", "").startswith("image/"):
        raise HTTPException(502, "Poster unavailable")
    return Response(resp.content, media_type=resp.headers["content-type"], headers={"Cache-Control": "private, max-age=604800"})


PLAYER_TYPES = ("jellyfin", "plex")


@router.get("/now-playing")
async def now_playing(db: Session = Depends(get_db)):
    """Live sessions from every enabled Jellyfin/Plex, merged. One failing server never hides the others."""
    import asyncio
    rows = db.query(Integration).filter(Integration.enabled.is_(True), Integration.type.in_(PLAYER_TYPES)) \
        .order_by(Integration.sort_order, Integration.id).all()

    async def one(row: Integration) -> dict:
        conn = get_connector_class(row.type)(connection_config(row), memo=poller.memo.setdefault(row.id, {}))
        server = {"integration_id": row.id, "name": row.name, "type": row.type, "accent": row.accent_color,
                  "can_stop": bool((row.options or {}).get(getattr(conn, "SESSION_ACTION_TOGGLE", ""))) and not (row.options or {}).get("read_only")}
        try:
            return server | {"streams": await conn.sessions(), "error": None}
        except ConnectorError as e:
            return server | {"streams": [], "error": e.message}
        finally:
            await conn.aclose()
    servers = list(await asyncio.gather(*(one(r) for r in rows)))
    streams = [s | {"server": {k: srv[k] for k in ("integration_id", "name", "type", "accent", "can_stop")}} for srv in servers for s in srv["streams"]]
    return {"servers": [{k: v for k, v in s.items() if k != "streams"} | {"count": len(s["streams"])} for s in servers], "streams": streams}
