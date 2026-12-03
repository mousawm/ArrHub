"""Shared stream model for media servers (Jellyfin, Plex).

Every server's sessions are normalized to the same dict so the Home widget, the per-server
Now Playing tab and the merged Now Playing page share one renderer:

  id, user, device, client, title, subtitle, kind, image, progress, position_ms, duration_ms,
  state (playing|paused|buffering), paused, method (direct_play|direct_stream|transcode), transcode,
  video {source, target, decision}, audio {source, target, decision}, reasons [str], hw (bool),
  quality, bitrate_kbps, local (bool), address
"""
from __future__ import annotations

import ipaddress
from typing import Any


# Explicit private networks (Python's is_private also flags documentation/reserved ranges).
LAN_NETS = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16",
    "100.64.0.0/10",  # CGNAT / Tailscale: private overlay, treated as LAN
    "::1/128", "fc00::/7", "fe80::/10")]


def is_lan(address: str | None) -> bool | None:
    if not address:
        return None
    host = address.rsplit(":", 1)[0].strip("[]") if address.count(":") == 1 else address.strip("[]")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip in n for n in LAN_NETS if n.version == ip.version)


def quality_label(height: int | None = None, resolution: str | None = None) -> str | None:
    if resolution:
        r = str(resolution).lower()
        return "4K" if r in ("4k", "2160") else (f"{r}p" if r.isdigit() else r.upper())
    if not height:
        return None
    for h, label in ((2000, "4K"), (1400, "1440p"), (1000, "1080p"), (700, "720p"), (560, "576p"), (470, "480p")):
        if height >= h:
            return label
    return f"{height}p"


def stream_totals(streams: list[dict[str, Any]]) -> dict[str, Any]:
    local = sum(s.get("bitrate_kbps") or 0 for s in streams if s.get("local") is not False)
    remote = sum(s.get("bitrate_kbps") or 0 for s in streams if s.get("local") is False)
    return {"stream_count": len(streams), "transcode": sum(1 for s in streams if s["transcode"]),
            "direct": sum(1 for s in streams if not s["transcode"]),
            "bandwidth": {"local_kbps": local, "remote_kbps": remote}}
