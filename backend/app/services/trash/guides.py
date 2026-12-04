"""TRaSH Guides data store (D32).

Only ``docs/json`` is used. A refresh lists that folder with the GitHub API (three small calls),
downloads only files whose git blob hash changed from raw.githubusercontent.com, verifies each
against its hash and swaps the cache in atomically. The last good copy is kept in
``/config/trash-guides`` so syncing keeps working when GitHub can't be reached.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from ...config import get_settings

log = logging.getLogger("arrhub.trash.guides")

SERVICES = ("radarr", "sonarr")
FOLDERS = ("cf", "cf-groups", "quality-profiles", "quality-size", "naming", "quality-profile-groups")


class GuideError(Exception):
    pass


def _wanted(path: str) -> bool:
    parts = path.split("/")
    if not path.endswith(".json") or parts[0] not in SERVICES:
        return False
    return (len(parts) == 2 and parts[1] == "conflicts.json") or (len(parts) == 3 and parts[1] in FOLDERS)


def git_blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 (git object id, not security)


@dataclass
class ServiceGuide:
    service: str
    cfs: dict[str, dict] = field(default_factory=dict)          # trash_id -> CF
    groups: list[dict] = field(default_factory=list)            # CF groups
    profiles: dict[str, dict] = field(default_factory=dict)     # trash_id -> quality profile
    profile_groups: list[dict] = field(default_factory=list)    # [{name, profiles: {slug: trash_id}}]
    sizes: dict[str, dict] = field(default_factory=dict)        # type -> {trash_id, type, qualities}
    sizes_by_id: dict[str, dict] = field(default_factory=dict)
    naming: dict[str, Any] = field(default_factory=dict)
    conflicts: list[dict[str, str]] = field(default_factory=list)  # [{trash_id: name}] mutually exclusive sets

    def score(self, cf_id: str, score_set: str | None) -> int:
        scores = (self.cfs.get(cf_id) or {}).get("trash_scores") or {}
        if score_set and score_set in scores:
            return int(scores[score_set])
        return int(scores.get("default", 0))


@dataclass
class Guide:
    commit: str | None
    commit_date: str | None
    services: dict[str, ServiceGuide]

    def svc(self, service: str) -> ServiceGuide:
        return self.services[service]


class GuideStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (get_settings().config_dir / "trash-guides")
        self._guide: Guide | None = None
        self._refreshing = False

    # ---- metadata -------------------------------------------------------------
    @property
    def meta_path(self) -> Path:
        return self.root / "meta.json"

    def meta(self) -> dict:
        try:
            return json.loads(self.meta_path.read_text())
        except (OSError, ValueError):
            return {}

    def _save_meta(self, meta: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta))
        tmp.replace(self.meta_path)

    def status(self) -> dict:
        m = self.meta()
        g = self._loaded_or_none()
        return {
            "available": bool(m.get("commit")) and (self.root / "json").is_dir(),
            "commit": m.get("commit"), "commit_date": m.get("commit_date"),
            "fetched_at": m.get("fetched_at"), "checked_at": m.get("checked_at"),
            "last_error": m.get("last_error"), "last_error_at": m.get("last_error_at"),
            "files": len(m.get("files") or {}),
            "counts": {s: {"custom_formats": len(g.svc(s).cfs), "profiles": len(g.svc(s).profiles)} for s in SERVICES} if g else None,
            "source": f"github.com/{get_settings().trash_repo}",
        }

    # ---- refresh --------------------------------------------------------------
    async def refresh(self, force: bool = False) -> dict:
        """Bring the cache up to date. Raises GuideError (cache untouched) on failure."""
        if self._refreshing:
            raise GuideError("A guide refresh is already running")
        self._refreshing = True
        try:
            meta = self.meta()
            now = datetime.now(timezone.utc).isoformat()
            try:
                result = await self._refresh(meta, force)
            except GuideError as e:
                meta.update(last_error=str(e), last_error_at=now, checked_at=now)
                self._save_meta(meta)
                raise
            meta.update(result, checked_at=now, last_error=None, last_error_at=None)
            self._save_meta(meta)
            self._guide = None
            return self.status()
        finally:
            self._refreshing = False

    async def _refresh(self, meta: dict, force: bool) -> dict:
        s = get_settings()
        api, raw, repo, branch = s.github_api.rstrip("/"), s.github_raw.rstrip("/"), s.trash_repo, s.trash_branch
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "ArrHub"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), headers=headers, follow_redirects=True) as c:
                commit = await self._json(c, f"{api}/repos/{repo}/commits/{branch}")
                sha = commit["sha"]
                date = ((commit.get("commit") or {}).get("committer") or {}).get("date")
                if not force and sha == meta.get("commit") and (self.root / "json").is_dir():
                    return {}
                docs = await self._json(c, f"{api}/repos/{repo}/git/trees/{commit['commit']['tree']['sha']}")
                docs_sha = _child(docs, "docs")
                json_tree = _child(await self._json(c, f"{api}/repos/{repo}/git/trees/{docs_sha}"), "json")
                tree = await self._json(c, f"{api}/repos/{repo}/git/trees/{json_tree}?recursive=1")
                if tree.get("truncated"):
                    raise GuideError("GitHub truncated the guide file list")
                files = {e["path"]: e["sha"] for e in tree.get("tree", []) if e.get("type") == "blob" and _wanted(e["path"])}
                if not files:
                    raise GuideError("No TRaSH JSON files found in the repository")
                old = meta.get("files") or {}
                current = self.root / "json"
                todo = [p for p, h in files.items() if force or old.get(p) != h or not (current / p).is_file()]
                staging = self.root / "json.new"
                shutil.rmtree(staging, ignore_errors=True)
                staging.mkdir(parents=True)
                for p in files:
                    if p not in todo:
                        (staging / p).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(current / p, staging / p)
                sem = asyncio.Semaphore(8)

                async def fetch(p: str) -> None:
                    async with sem:
                        r = await c.get(f"{raw}/{repo}/{sha}/docs/json/{p}")
                    if r.status_code != 200:
                        raise GuideError(f"Downloading {p} failed (HTTP {r.status_code})")
                    if git_blob_sha(r.content) != files[p]:
                        raise GuideError(f"{p} didn't match its git hash; download corrupted")
                    (staging / p).parent.mkdir(parents=True, exist_ok=True)
                    (staging / p).write_bytes(r.content)

                await asyncio.gather(*(fetch(p) for p in todo))
        except httpx.HTTPError as e:
            raise GuideError(f"Couldn't reach GitHub: {e.__class__.__name__}: {e}") from e
        _parse(staging)  # refuse to swap in data we can't read
        backup = self.root / "json.old"
        shutil.rmtree(backup, ignore_errors=True)
        if current.exists():
            current.replace(backup)
        staging.replace(current)
        shutil.rmtree(backup, ignore_errors=True)
        log.info("TRaSH Guides updated to %s (%d files, %d downloaded)", sha[:8], len(files), len(todo))
        return {"commit": sha, "commit_date": date, "fetched_at": datetime.now(timezone.utc).isoformat(),
                "files": files, "downloaded": len(todo)}

    @staticmethod
    async def _json(c: httpx.AsyncClient, url: str) -> Any:
        r = await c.get(url)
        if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
            raise GuideError("GitHub API rate limit reached; try again later")
        if r.status_code != 200:
            raise GuideError(f"GitHub returned HTTP {r.status_code} for {url.split('/repos/')[-1]}")
        return r.json()

    # ---- loading --------------------------------------------------------------
    def _loaded_or_none(self) -> Guide | None:
        try:
            return self.load()
        except GuideError:
            return None

    def load(self) -> Guide:
        if self._guide is None:
            d = self.root / "json"
            if not d.is_dir():
                raise GuideError("TRaSH Guides haven't been downloaded yet")
            m = self.meta()
            self._guide = Guide(m.get("commit"), m.get("commit_date"), _parse(d))
        return self._guide


def _child(tree: dict, name: str) -> str:
    for e in tree.get("tree", []):
        if e.get("path") == name and e.get("type") == "tree":
            return e["sha"]
    raise GuideError(f"'{name}' folder not found in the TRaSH repository")


def _read(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise GuideError(f"Can't read {p.name}: {e}") from e


def _parse(root: Path) -> dict[str, ServiceGuide]:
    out: dict[str, ServiceGuide] = {}
    for svc in SERVICES:
        g = ServiceGuide(svc)
        base = root / svc
        for f in sorted((base / "cf").glob("*.json")):
            cf = _read(f)
            if cf.get("trash_id") and cf.get("name"):
                g.cfs[cf["trash_id"]] = cf
        for f in sorted((base / "cf-groups").glob("*.json")):
            grp = _read(f)
            if grp.get("trash_id"):
                g.groups.append(grp)
        for f in sorted((base / "quality-profiles").glob("*.json")):
            p = _read(f)
            if p.get("trash_id") and p.get("name"):
                p["_slug"] = f.stem
                g.profiles[p["trash_id"]] = p
        for f in sorted((base / "quality-size").glob("*.json")):
            q = _read(f)
            if q.get("type"):
                g.sizes[q["type"]] = q
                if q.get("trash_id"):
                    g.sizes_by_id[q["trash_id"]] = q
        nf = base / "naming" / f"{svc}-naming.json"
        if nf.is_file():
            g.naming = _read(nf)
        pg = base / "quality-profile-groups" / "groups.json"
        if pg.is_file():
            g.profile_groups = _read(pg)
        cf_ = base / "conflicts.json"
        if cf_.is_file():
            g.conflicts = [{k: (v or {}).get("name", k) for k, v in s.items()} for s in (_read(cf_).get("custom_formats") or [])]
        if not g.cfs:
            raise GuideError(f"No {svc} custom formats in the guide data")
        out[svc] = g
    return out


store = GuideStore()
