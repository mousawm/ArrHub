import re
from datetime import datetime, timezone
from typing import Any

from ..reasons import explain, explain_all, reason
from ..redact import mask_secrets
from .sabnzbd_settings import SABnzbdSettingsMixin
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, api_key_field, event, how_far

WHERE = "In SABnzbd: Config (gear) → General → Security → API Key (not the NZB key)."
NZO_RE = re.compile(r"^[A-Za-z0-9_\-]{4,100}$")
MIB = 1024 * 1024

GROUPS = {"Downloading": "downloading", "Queued": "queued", "Grabbing": "queued", "Fetching": "queued", "Propagating": "queued",
          "Paused": "paused", "Checking": "processing", "QuickCheck": "processing", "Verifying": "processing", "Repairing": "processing",
          "Extracting": "processing", "Moving": "processing", "Running": "processing", "Completed": "completed", "Failed": "error"}


def _num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class SABnzbdConnector(SABnzbdSettingsMixin, BaseConnector):
    meta = ConnectorMeta(
        type="sabnzbd", name="SABnzbd", description="Usenet binary newsreader / download client.",
        section="indexers", default_port=8080, accent="#facc15", icon="newspaper", auth_method="apikey query parameter",
        api_version="4.x", docs_url="https://sabnzbd.org/wiki/configuration/4.3/api",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_downloads=True, has_queue=True, has_history=True, has_settings=True),
    )

    async def api(self, mode: str, *, write: bool = False, **params: Any) -> Any:
        """SABnzbd's API is GET-only. Writes are never retried so they can't be applied twice."""
        data = await self.request("GET", "/api", retry=not write,
                                  params={"mode": mode, "output": "json", "apikey": self.creds.get("api_key", ""), **params})
        if isinstance(data, dict) and data.get("status") is False:
            err = str(data.get("error", ""))
            kind = "auth" if "key" in err.lower() else "bad_response"
            raise ConnectorError(kind, f"SABnzbd: {err}")
        return data

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        ver = await self.api("version")
        if not isinstance(ver, dict) or "version" not in ver:
            raise ConnectorError("bad_response", "Response does not look like SABnzbd")
        queue = await self.api("queue", limit=1)  # validates the key
        q = queue.get("queue", {}) if isinstance(queue, dict) else {}
        return ver["version"], {"paused": q.get("paused"), "speed": q.get("speed")}

    async def fetch_summary(self) -> dict[str, Any]:
        q = (await self.api("queue", limit=50)).get("queue", {})
        slots = q.get("slots") or []
        speed = (_num(q.get("kbpersec")) or 0) * 1024
        items, active = int(q.get("noofslots") or len(slots)), sum(1 for s in slots if s.get("status") == "Downloading")
        return {
            "dl_speed": speed, "paused": bool(q.get("paused")), "status": q.get("status"),
            "items": items, "downloading": active, "waiting": max(items - active, 0),  # the slots stop at 50, the total doesn't
            "queued": sum(1 for s in slots if s.get("status") in ("Queued", "Paused")), "time_left": q.get("timeleft"),
            "speed_limit": q.get("speedlimit"), "size_left": q.get("sizeleft"),
            "top": [{"name": s.get("filename"), "progress": float(s.get("percentage") or 0), "eta": s.get("timeleft"),
                     "state": s.get("status"), "category": s.get("cat")} for s in slots[:3]],
        }

    @staticmethod
    def _held_up(slot: dict) -> list[dict]:
        """SABnzbd pauses what it doesn't trust and only says so with a label ("ENCRYPTED", "DUPLICATE")."""
        if slot.get("status") not in ("Paused", "Queued"):
            return []
        known = (explain(x, "SABnzbd") for x in slot.get("labels") or [] if isinstance(x, str))
        return [reason(r["why"], r["fix"]) for r in known if r["why"]]

    @staticmethod
    def _in_line(status: str, ahead: int, paused: bool) -> list[dict]:
        if status != "Queued":
            return []
        if paused:
            return [reason("SABnzbd is paused, so nothing downloads.", "Resume SABnzbd.")]
        if not ahead:
            return []
        return [reason(f"SABnzbd downloads one at a time, and {ahead} {'is' if ahead == 1 else 'are'} ahead of this one.",
                       "It starts by itself. To get it sooner, move it to the top in SABnzbd.")]

    # ---- generic app API -------------------------------------------------------
    async def downloads(self) -> dict[str, Any]:
        r = await self.soft(queue=self.api("queue", limit=500), cats=self.memoized("cats", 600, lambda: self.api("get_cats")))
        if r["queue"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't read the SABnzbd queue")
        q = r["queue"].get("queue", {})
        items = []
        ahead = 0
        for s in q.get("slots") or []:
            status = s.get("status") or ""
            mb, left = _num(s.get("mb")), _num(s.get("mbleft"))
            items.append({
                "id": s.get("nzo_id"), "name": s.get("filename"), "state": status, "group": GROUPS.get(status, "other"), "label": status,
                "progress": how_far(_num(s.get("percentage")) or 0.0, left), "size": mb * MIB if mb is not None else None,
                "size_left": left * MIB if left is not None else None, "time_left": s.get("timeleft"),
                "category": s.get("cat") if s.get("cat") not in (None, "*") else "", "priority": s.get("priority"),
                "reasons": self._held_up(s), "in_line": self._in_line(status, ahead, bool(q.get("paused"))), "age": s.get("avg_age"), "dl_speed": None, "ul_speed": None, "tags": [],
            })
            ahead += status != "Paused"  # a paused one is skipped, so it isn't in the way
        cats = (r["cats"] or {}).get("categories") or [] if isinstance(r["cats"], dict) else []
        limit_pct = _num(q.get("speedlimit"))
        return {
            "client": "sabnzbd",
            "speed": {"dl": (_num(q.get("kbpersec")) or 0) * 1024, "ul": None, "dl_limit": _num(q.get("speedlimit_abs")) or 0, "ul_limit": None},
            "paused": bool(q.get("paused")), "alt_speed": None,
            "speed_limit_pct": int(limit_pct) if limit_pct is not None and 0 < limit_pct < 100 else None,
            "time_left": q.get("timeleft"), "size_left": q.get("sizeleft"), "disk_free": q.get("diskspace1"),
            "categories": [c for c in cats if c != "*"], "items": items, "_partial": self.partial_errors or None,
        }

    async def history(self) -> dict[str, Any]:
        h = (await self.api("history", limit=200)).get("history", {})
        items = []
        for s in h.get("slots") or []:
            completed = s.get("completed")
            items.append({
                "id": s.get("nzo_id"), "name": s.get("name"), "status": s.get("status"), "fail_message": mask_secrets(s.get("fail_message") or ""),
                "reasons": self._failed(s),
                "category": s.get("category") if s.get("category") not in (None, "*") else "", "size": s.get("bytes"),
                "completed": datetime.fromtimestamp(completed, timezone.utc).isoformat() if completed else None,
                "download_time": s.get("download_time"), "storage": s.get("storage"), "action": mask_secrets(s.get("action_line") or ""),
            })
        return {"items": items, "day_size": h.get("day_size"), "week_size": h.get("week_size"), "total_size": h.get("total_size")}

    @staticmethod
    def _failed(slot: dict) -> list[dict]:
        if slot.get("status") != "Failed":
            return []
        return explain_all([slot.get("fail_message")], "SABnzbd") or [reason("SABnzbd marked it as failed without saying why.", "Retry it, or search for another release.")]

    ACTIONS = {"pause", "resume", "delete", "retry", "history_delete"}

    async def download_action(self, action: str, ids: list[str], delete_files: bool = False) -> None:
        if action not in self.ACTIONS:
            raise ConnectorError("config", f"Unsupported action '{action}'")
        if not ids or not all(NZO_RE.match(i or "") for i in ids):
            raise ConnectorError("config", "Invalid SABnzbd job id")
        joined = ",".join(ids)
        if action in ("pause", "resume"):
            await self.api("queue", write=True, name=action, value=joined)
        elif action == "delete":
            await self.api("queue", write=True, name="delete", value=joined, del_files=1 if delete_files else 0)
        elif action == "history_delete":
            await self.api("history", write=True, name="delete", value=joined, del_files=1 if delete_files else 0)
        else:  # retry failed jobs one by one
            for i in ids:
                await self.api("retry", write=True, value=i)

    async def client_action(self, action: str, value: Any = None) -> dict[str, Any]:
        if action == "pause_all":
            await self.api("pause", write=True)
        elif action == "resume_all":
            await self.api("resume", write=True)
        elif action == "set_speed_limit":
            try:
                pct = int(value)
            except (TypeError, ValueError) as e:
                raise ConnectorError("config", "Speed limit must be a percentage 1–100") from e
            if not 1 <= pct <= 100:
                raise ConnectorError("config", "Speed limit must be a percentage 1–100")
            await self.api("config", write=True, name="speedlimit", value=pct)
        else:
            raise ConnectorError("config", f"Unsupported client action '{action}'")
        return {"ok": True}

    # ---- cross-app (timeline / search / activity) -----------------------------------------
    async def everything(self) -> list[dict[str, Any]]:
        """Every job, in the queue or in the history."""
        return [*({"id": i["id"], "name": i["name"], "label": i["label"], "progress": i["progress"], "size": i["size"], "history": False, "path": None} for i in (await self.downloads())["items"] if i["id"]),
                *({"id": i["id"], "name": i["name"], "label": i["status"], "progress": 100.0, "size": None, "history": True, "path": None} for i in (await self.history())["items"] if i["id"])]

    async def find_download(self, download_id: str) -> dict[str, Any] | None:
        d = await self.downloads()
        hit = next((i for i in d["items"] if i["id"] == download_id), None)
        if hit:
            return hit
        h = await self.history()
        done = next((i for i in h["items"] if i["id"] == download_id), None)
        if done:
            return {"id": done["id"], "name": done["name"], "group": "completed" if done["status"] == "Completed" else "error",
                    "label": done["status"], "progress": 100.0 if done["status"] == "Completed" else 0.0, "completed": done["completed"], "category": done["category"],
                    "reasons": done["reasons"]}
        return None

    async def search(self, q: str) -> list[dict[str, Any]]:
        needle = q.strip().lower()
        d = await self.downloads()
        return [{"title": i["name"], "subtitle": f"{i['label']} · {i['progress']:.0f}%", "path": f"queue?id={i['id']}"}
                for i in d["items"] if needle in (i["name"] or "").lower()][:8]

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        h = await self.history()
        return [event(i["completed"], "finished" if i["status"] == "Completed" else "failed", i["name"],
                      i.get("fail_message") or i.get("category") or "", path="history") for i in h["items"][:limit] if i.get("completed")]
