import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from ..reasons import Reason, explain, reason
from ..redact import mask_secrets
from .arr import ServarrConnector, iso, summarize_health
from .arr_settings import ArrSettingsMixin
from .base import Capabilities, ConnectorError, ConnectorMeta, api_key_field

WHERE = "In Prowlarr: Settings → General → Security → API Key."


class ProwlarrConnector(ArrSettingsMixin, ServarrConnector):
    api_prefix = "/api/v1"
    SETTINGS_CONFIG = ("host", "ui")
    SETTINGS_PROVIDERS = ("indexer", "indexerproxy", "applications", "downloadclient", "notification")
    SETTINGS_RESOURCES = ("appprofile", "tag")
    STATUS_STORAGE = False
    COMMANDS = {"sync_apps": ("ApplicationIndexerSync", None), "check_health": ("CheckHealth", None)}
    meta = ConnectorMeta(
        type="prowlarr", name="Prowlarr", description="Indexer manager that feeds Sonarr and Radarr.",
        section="indexers", default_port=9696, accent="#f97316", icon="radar", auth_method="X-Api-Key header",
        api_version="v1", docs_url="https://prowlarr.com/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_indexers=True, has_stats=True, has_linked_apps=True, has_logs=True, has_settings=True),
    )

    async def fetch_summary(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        r = await self.soft(
            indexers=self.get("/api/v1/indexer"),
            status=self.get("/api/v1/indexerstatus"),
            stats=self.get("/api/v1/indexerstats", params={"startDate": iso(start), "endDate": iso(now)}),
            health=self.get("/api/v1/health"),
        )
        indexers = r["indexers"] if isinstance(r["indexers"], list) else []
        names = {i.get("id"): i.get("name") for i in indexers}
        failing = []
        for s in r["status"] if isinstance(r["status"], list) else []:
            until = s.get("disabledTill")
            try:
                active = until and datetime.fromisoformat(until.replace("Z", "+00:00")) > now
            except ValueError:
                active = False
            if active:
                failing.append({"id": s.get("indexerId"), "name": names.get(s.get("indexerId"), f"#{s.get('indexerId')}"), "disabled_till": until,
                                "since": s.get("initialFailure") or s.get("mostRecentFailure")})
        why = await self._why_failing([f["name"] for f in failing])
        for f in failing:
            f["reasons"] = why[f["name"]]
        rows = (r["stats"] or {}).get("indexers") or [] if isinstance(r["stats"], dict) else []
        queries = sum(x.get("numberOfQueries") or 0 for x in rows)
        resp = [x.get("averageResponseTime") for x in rows if x.get("averageResponseTime")]
        return {
            "indexers_total": len(indexers) if r["indexers"] is not None else None,
            "indexers_enabled": sum(1 for i in indexers if i.get("enable")) if r["indexers"] is not None else None,
            "failing": failing,
            "queries_today": queries if r["stats"] is not None else None,
            "grabs_today": sum(x.get("numberOfGrabs") or 0 for x in rows) if r["stats"] is not None else None,
            "failed_today": sum((x.get("numberOfFailedQueries") or 0) + (x.get("numberOfFailedGrabs") or 0) for x in rows) if r["stats"] is not None else None,
            "avg_response_ms": round(sum(resp) / len(resp)) if resp else None,
            "health": summarize_health(r["health"]),
        }

    async def _why_failing(self, names: list[str]) -> dict[str, list[Reason]]:
        """Prowlarr says that an indexer is paused, but the cause is only in its log: the newest warning that names it."""
        rows: list[dict] = []
        if names:
            async def load() -> list[dict]:
                return [x for x in await self.logs(200) if x["level"] in ("warn", "error", "fatal")]
            try:
                rows = await self.memoized("problem-logs", 120, load)
            except ConnectorError:
                pass
        out: dict[str, list[Reason]] = {}
        for name in names:
            rx = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.I)
            hit = next((x for x in rows if rx.search(x["message"] or "")), None)
            if not hit:
                out[name] = [reason("Prowlarr can't use it right now and its log doesn't say why.", "Test it to see the error.")]
                continue
            said = rx.sub("", hit["message"], count=1).strip(" :-")[:300]
            known = explain((hit["exception"] or "").split("\n", 1)[0], "Prowlarr")  # the message can be vague ("check the log"), this isn't
            if not known["why"]:
                known = explain(said, "Prowlarr")
            out[name] = [reason(known["why"], known["fix"], said or hit["message"])]
        return out

    # ---- generic app API -------------------------------------------------------
    @staticmethod
    def _active_failure(s: dict, now: datetime) -> bool:
        until = s.get("disabledTill")
        try:
            return bool(until) and datetime.fromisoformat(until.replace("Z", "+00:00")) > now
        except ValueError:
            return False

    async def _stats(self, start: datetime, end: datetime) -> dict:
        return await self.get("/api/v1/indexerstats", params={"startDate": iso(start), "endDate": iso(end)})

    async def indexers(self) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        r = await self.soft(indexers=self.get("/api/v1/indexer"), status=self.get("/api/v1/indexerstatus"), stats=self._stats(day, now))
        if r["indexers"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't list indexers")
        status = {s.get("indexerId"): s for s in r["status"] or []}
        stats = {x.get("indexerId"): x for x in (r["stats"] or {}).get("indexers") or []} if isinstance(r["stats"], dict) else {}
        items = []
        for i in r["indexers"]:
            st, sx = status.get(i.get("id")) or {}, stats.get(i.get("id")) or {}
            failing = self._active_failure(st, now)
            items.append({
                "id": i.get("id"), "name": i.get("name"), "enabled": bool(i.get("enable")), "protocol": i.get("protocol"),
                "privacy": i.get("privacy"), "priority": i.get("priority"), "definition": i.get("definitionName") or i.get("implementationName"),
                "tags": i.get("tags") or [], "added": i.get("added"),
                "state": "disabled" if not i.get("enable") else ("failing" if failing else "ok"),
                "disabled_till": st.get("disabledTill") if failing else None,
                "most_recent_failure": st.get("mostRecentFailure"), "initial_failure": st.get("initialFailure"),
                "today": {"queries": sx.get("numberOfQueries") or 0, "grabs": sx.get("numberOfGrabs") or 0,
                          "failed": (sx.get("numberOfFailedQueries") or 0) + (sx.get("numberOfFailedGrabs") or 0),
                          "avg_response_ms": sx.get("averageResponseTime")},
            })
        why = await self._why_failing([i["name"] for i in items if i["state"] == "failing"])
        for i in items:
            i["reasons"] = why[i["name"]] if i["state"] == "failing" else []
        return {"items": items, "_partial": self.partial_errors or None}

    # Tests make Prowlarr contact the indexers (or apps) themselves: testall runs every indexer, and paused or
    # slow ones can take tens of seconds each, so the normal per-request timeout is far too short.
    TEST_TIMEOUT = 60.0
    TEST_ALL_TIMEOUT = 300.0

    async def _post_validation(self, path: str, body: Any, read_timeout: float | None = None) -> httpx.Response:
        """POST that returns 400 validation responses instead of raising (Prowlarr test endpoints)."""
        read = read_timeout or self.TEST_TIMEOUT
        try:
            resp = await self.client().post(path, json=body, timeout=httpx.Timeout(read, connect=min(5.0, self.cfg.timeout)))
        except httpx.ConnectTimeout as e:
            raise ConnectorError("timeout", "Couldn't connect to Prowlarr (connection timed out)") from e
        except httpx.ReadTimeout as e:
            raise ConnectorError("timeout", f"Prowlarr didn't finish the test within {round(read)} seconds. "
                                            "Some indexers may be very slow; try testing them individually.") from e
        except httpx.HTTPError as e:
            raise ConnectorError("unreachable", f"{e.__class__.__name__}: {e or 'no details'}") from e
        if resp.status_code in (200, 201, 202, 204, 400):
            return resp
        self._handle(resp, expect_json=False)
        return resp

    @staticmethod
    def _failures(payload: Any) -> list[str]:
        """Prowlarr validation failures come as a list of {errorMessage}, an object with validationFailures,
        or (proxies, older versions) plain text. Never raise on an unexpected shape."""
        if isinstance(payload, dict):
            payload = payload.get("validationFailures") or payload.get("message") or payload.get("errorMessage") or []
        if isinstance(payload, list):
            msgs = [str(f.get("errorMessage") or f.get("message") or "") if isinstance(f, dict) else str(f) for f in payload]
            return [mask_secrets(m) for m in msgs if m]
        text = mask_secrets(str(payload or "").strip())
        return [text[:500]] if text else []

    async def indexer_test(self, ids: list[int] | None) -> list[dict[str, Any]]:
        if not ids:
            resp = await self._post_validation("/api/v1/indexer/testall", {}, self.TEST_ALL_TIMEOUT)
            data = resp.json() if resp.content else []
            return [{"id": x.get("id"), "ok": bool(x.get("isValid")), "errors": self._failures(x.get("validationFailures") or [])} for x in data]

        async def one(iid: int) -> dict[str, Any]:
            res = await self.get(f"/api/v1/indexer/{iid}")
            resp = await self._post_validation("/api/v1/indexer/test", res)
            if resp.status_code == 400:
                try:
                    payload = resp.json()
                except ValueError:
                    payload = resp.text
                return {"id": iid, "ok": False, "errors": self._failures(payload) or ["Test failed"]}
            return {"id": iid, "ok": True, "errors": []}
        return list(await asyncio.gather(*(one(i) for i in ids)))

    async def set_indexer_enabled(self, ids: list[int], enabled: bool) -> None:
        async def one(iid: int) -> None:
            res = await self.get(f"/api/v1/indexer/{iid}")
            if bool(res.get("enable")) == enabled:
                return
            res["enable"] = enabled
            await self.request("PUT", f"/api/v1/indexer/{iid}", json=res)
        await asyncio.gather(*(one(i) for i in ids))

    async def indexer_stats(self, days: int = 7) -> dict[str, Any]:
        days = max(1, min(int(days), 30))
        now = datetime.now(timezone.utc)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        windows = [(today - timedelta(days=d), min(today - timedelta(days=d - 1), now)) for d in range(days - 1, -1, -1)]

        async def load() -> dict[str, Any]:
            per_day, total = await asyncio.gather(asyncio.gather(*(self._stats(a, b) for a, b in windows)),
                                                  self._stats(windows[0][0], now))
            series = []
            for (a, _), d in zip(windows, per_day):
                rows = (d or {}).get("indexers") or []
                resp = [x.get("averageResponseTime") for x in rows if x.get("averageResponseTime")]
                series.append({
                    "date": a.date().isoformat(), "queries": sum(x.get("numberOfQueries") or 0 for x in rows),
                    "grabs": sum(x.get("numberOfGrabs") or 0 for x in rows),
                    "failed": sum((x.get("numberOfFailedQueries") or 0) + (x.get("numberOfFailedGrabs") or 0) for x in rows),
                    "rss": sum(x.get("numberOfRssQueries") or 0 for x in rows),
                    "avg_response_ms": round(sum(resp) / len(resp)) if resp else None,
                })
            indexers = sorted(({
                "id": x.get("indexerId"), "name": x.get("indexerName"), "queries": x.get("numberOfQueries") or 0,
                "grabs": x.get("numberOfGrabs") or 0, "failed": (x.get("numberOfFailedQueries") or 0) + (x.get("numberOfFailedGrabs") or 0),
                "rss": x.get("numberOfRssQueries") or 0, "avg_response_ms": x.get("averageResponseTime"),
            } for x in (total or {}).get("indexers") or []), key=lambda x: -x["queries"])
            agents = sorted(({"name": x.get("userAgent") or "Unknown", "queries": x.get("numberOfQueries") or 0, "grabs": x.get("numberOfGrabs") or 0}
                             for x in (total or {}).get("userAgents") or []), key=lambda x: -x["queries"])
            return {"days": days, "series": series, "indexers": indexers, "user_agents": agents}
        return await self.memoized(f"stats:{days}", 300, load)

    async def applications(self) -> dict[str, Any]:
        r = await self.soft(apps=self.get("/api/v1/applications"), health=self.get("/api/v1/health"),
                            commands=self.get("/api/v1/command"))
        if r["apps"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't list applications")
        complaints = [h.get("message") or "" for h in r["health"] or []
                      if (h.get("source") or "").startswith("Application") and h.get("type") in ("warning", "error")]
        failing = {a.get("name"): any(re.search(rf"\b{re.escape(a['name'])}\b", m) for m in complaints) for a in r["apps"] if a.get("name")}
        why = await self._why_failing([n for n, bad in failing.items() if bad])
        apps = []
        for a in r["apps"]:
            fields = {f.get("name"): f.get("value") for f in a.get("fields") or []}
            name = a.get("name") or ""
            apps.append({
                "id": a.get("id"), "name": name, "implementation": a.get("implementation") or a.get("implementationName"),
                "sync_level": a.get("syncLevel"), "base_url": fields.get("baseUrl"), "prowlarr_url": fields.get("prowlarrUrl"),
                "tags": a.get("tags") or [], "failing": failing.get(name, False),
                "reasons": why.get(name, []),
            })
        syncs = [c for c in r["commands"] or [] if c.get("name") == "ApplicationIndexerSync"]
        last = max(syncs, key=lambda c: c.get("queued") or "", default=None)
        return {"items": apps, "last_sync": self._command(last) if last else None,
                "health": [{"type": h.get("type"), "source": h.get("source"), "message": mask_secrets(h.get("message"))} for h in r["health"] or []
                           if (h.get("source") or "").startswith("Application")]}

    async def application_test(self, app_id: int) -> dict[str, Any]:
        res = await self.get(f"/api/v1/applications/{app_id}")
        resp = await self._post_validation("/api/v1/applications/test", res)
        if resp.status_code == 400:
            try:
                payload = resp.json()
            except ValueError:
                payload = resp.text
            return {"id": app_id, "ok": False, "errors": self._failures(payload) or ["Test failed"]}
        return {"id": app_id, "ok": True, "errors": []}
