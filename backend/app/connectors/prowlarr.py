from datetime import datetime, timezone
from typing import Any

from .arr import ServarrConnector, iso, summarize_health
from .base import Capabilities, ConnectorMeta, api_key_field

WHERE = "In Prowlarr: Settings → General → Security → API Key."


class ProwlarrConnector(ServarrConnector):
    api_prefix = "/api/v1"
    meta = ConnectorMeta(
        type="prowlarr", name="Prowlarr", description="Indexer manager that feeds Sonarr and Radarr.",
        section="indexers", default_port=9696, accent="#f97316", icon="radar", auth_method="X-Api-Key header",
        api_version="v1", docs_url="https://prowlarr.com/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_indexers=True, has_logs=True, has_settings=True),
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
                failing.append({"name": names.get(s.get("indexerId"), f"#{s.get('indexerId')}"), "disabled_till": until,
                                "since": s.get("initialFailure") or s.get("mostRecentFailure")})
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
