"""ArrHub's own version. Release images bake it in (Dockerfile ARG ARRHUB_VERSION); source builds say "dev"."""
from __future__ import annotations

import os
import re

VERSION = (os.environ.get("ARRHUB_VERSION") or "dev").strip().lstrip("v") or "dev"
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")


def parse(v: str | None) -> tuple[int, int, int, int, str] | None:
    """(major, minor, patch, is_final, prerelease). A final release sorts above its prereleases."""
    m = _SEMVER.match((v or "").strip().lstrip("vV"))
    if not m:
        return None
    pre = m.group(4) or ""
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre


def is_newer(latest: str | None, current: str | None) -> bool:
    a, b = parse(latest), parse(current)
    return bool(a and b and a > b)


def is_dev(v: str | None = None) -> bool:
    return parse(v or VERSION) is None
