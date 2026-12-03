"""Connector registry. The single source of truth for supported integration types."""
from __future__ import annotations

from .base import BaseConnector, ConnectionConfig, ConnectorMeta, TestResult
from .bazarr import BazarrConnector
from .jellyfin import JellyfinConnector
from .lingarr import LingarrConnector
from .plex import PlexConnector
from .prowlarr import ProwlarrConnector
from .proxmox import ProxmoxConnector
from .qbittorrent import QBittorrentConnector
from .radarr import RadarrConnector
from .recyclarr import RecyclarrConnector
from .sabnzbd import SABnzbdConnector
from .seerr import SeerrConnector
from .sonarr import SonarrConnector

REGISTRY: dict[str, type[BaseConnector]] = {
    c.meta.type: c
    for c in (SonarrConnector, RadarrConnector, BazarrConnector, LingarrConnector,
              ProwlarrConnector, QBittorrentConnector, SABnzbdConnector,
              SeerrConnector, JellyfinConnector, PlexConnector, ProxmoxConnector, RecyclarrConnector)
}

SECTIONS = [
    {"id": "media", "label": "Media Management"},
    {"id": "indexers", "label": "Indexers & Downloads"},
    {"id": "requests", "label": "Requests & Playback"},
    {"id": "infrastructure", "label": "Infrastructure"},
]


def get_connector_class(type_: str) -> type[BaseConnector]:
    try:
        return REGISTRY[type_]
    except KeyError as e:
        raise KeyError(f"Unknown integration type: {type_}") from e


def catalog() -> list[ConnectorMeta]:
    return [c.meta for c in REGISTRY.values()]


__all__ = ["REGISTRY", "SECTIONS", "BaseConnector", "ConnectionConfig", "ConnectorMeta", "TestResult",
           "catalog", "get_connector_class"]
