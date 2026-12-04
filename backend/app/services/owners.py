"""Which Sonarr/Radarr instance owns a download? Resolved from each *arr app's own download-client
settings (implementation + host/port + category fields), with a name-based fallback."""
from __future__ import annotations

import logging

from ..connectors import get_connector_class
from ..db import Integration, SessionLocal
from .integrations import connection_config
from .poller import poller

log = logging.getLogger("arrhub.owners")


async def category_owners(client: Integration) -> dict[str, dict]:
    with SessionLocal() as db:
        arrs = db.query(Integration).filter(Integration.enabled.is_(True), Integration.type.in_(("sonarr", "radarr"))).all()
    exact: dict[str, dict] = {}
    loose: dict[str, dict] = {}
    for a in arrs:
        conn = get_connector_class(a.type)(connection_config(a), memo=poller.memo.setdefault(a.id, {}))
        try:
            clients = await conn.download_clients()
        except Exception as e:  # noqa: BLE001 – owner hints are best effort
            log.debug("download clients for %s unavailable: %s", a.name, e)
            continue
        finally:
            await conn.aclose()
        owner = {"integration_id": a.id, "name": a.name, "type": a.type}
        for c in clients:
            if c["implementation"] != client.type or not c["enabled"]:
                continue
            same_host = str(c.get("host") or "").lower().removeprefix("http://").removeprefix("https://") == client.host.lower() \
                and int(c.get("port") or 0) == client.port
            for cat in c["categories"]:
                (exact if same_host else loose).setdefault(cat.lower(), owner)
    return {**loose, **exact}


def guess_owner(category: str, arrs: list[Integration]) -> dict | None:
    cat = category.lower()
    for typ, words in (("sonarr", ("sonarr", "tv", "series", "show")), ("radarr", ("radarr", "movie", "film"))):
        match = [a for a in arrs if a.type == typ]
        if len(match) == 1 and any(w in cat for w in words):
            return {"integration_id": match[0].id, "name": match[0].name, "type": typ, "guessed": True}
    return None


async def attach_owners(client: Integration, data: dict) -> dict:
    mapping = await category_owners(client)
    with SessionLocal() as db:
        arrs = db.query(Integration).filter(Integration.enabled.is_(True), Integration.type.in_(("sonarr", "radarr"))).all()
    for it in data.get("items", []):
        cat = (it.get("category") or "").lower()
        it["owner"] = mapping.get(cat) or (guess_owner(cat, arrs) if cat else None)
    return data
