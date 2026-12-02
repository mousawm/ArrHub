from typing import Any

import httpx

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec

WHERE = ("Generate an API key in Lingarr's settings (authentication section). Leave empty if you "
         "turned authentication off during Lingarr's onboarding.")


def _pick(d: Any, *keys: str) -> Any:
    if not isinstance(d, dict):
        return None
    lower = {k.lower(): v for k, v in d.items()}
    for k in keys:
        if k.lower() in lower and lower[k.lower()] not in (None, ""):
            return lower[k.lower()]
    return None


class LingarrConnector(BaseConnector):
    """Lingarr (github.com/lingarr-translate/lingarr), ASP.NET API under /api.

    Auth: optional X-Api-Key header (only enforced when Lingarr's user auth is enabled).
    GET /api/Version is anonymous; GET /api/Statistics requires auth, so it validates the key.
    """

    meta = ConnectorMeta(
        type="lingarr", name="Lingarr", description="Translates subtitles automatically using MT/LLM services.",
        section="media", default_port=9876, accent="#8b5cf6", icon="languages", auth_method="X-Api-Key header (optional)",
        api_version="api", docs_url="https://github.com/lingarr-translate/lingarr",
        fields=[FieldSpec(key="api_key", label="API key", type="password", secret=True, required=False,
                          placeholder="Only if authentication is enabled in Lingarr", where_to_find=WHERE)],
        capabilities=Capabilities(has_translations=True, has_logs=True),
    )

    def default_headers(self) -> dict[str, str]:
        h = super().default_headers()
        if self.creds.get("api_key"):
            h["X-Api-Key"] = str(self.creds["api_key"])
        return h

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        info = await self.get("/api/Version")
        if not isinstance(info, dict):
            raise ConnectorError("bad_response", "Response does not look like Lingarr")
        version = _pick(info, "currentVersion", "version")
        # Authenticated probe: distinguishes 'onboarding not finished' (403) from a bad key (401).
        try:
            resp = await self.client().get("/api/Statistics")
        except httpx.HTTPError as e:
            raise ConnectorError("unreachable", f"Statistics request failed: {e}") from e
        if resp.status_code == 403 and "onboarding" in resp.text.lower():
            raise ConnectorError("config", "Lingarr hasn't finished onboarding. Open Lingarr once to complete setup.")
        if resp.status_code == 401:
            raise ConnectorError("auth", "Lingarr requires authentication: add a valid API key")
        stats = self._handle(resp, expect_json=True)
        return (str(version) if version else None), {
            "latest_version": _pick(info, "latestVersion"),
            "update_available": _pick(info, "newVersion", "updateAvailable"),
            "total_translations": _pick(stats, "totalLinesTranslated", "totalFilesTranslated", "totalTranslations"),
        }

    async def fetch_summary(self) -> dict[str, Any]:
        """Only fields confirmed in Lingarr's controllers; DTO property names are read defensively."""
        r = await self.soft(
            active=self.get("/api/TranslationRequest/active"),
            recent=self.get("/api/TranslationRequest/requests", params={"pageSize": 10, "pageNumber": 1}),
            stats=self.get("/api/Statistics"),
        )
        active = r["active"] if isinstance(r["active"], list) else []
        def status(x: Any) -> str:
            return str(_pick(x, "status") or "").lower()
        items = _pick(r["recent"], "items", "data", "results") if isinstance(r["recent"], dict) else r["recent"]
        items = items if isinstance(items, list) else []
        done = next((x for x in items if status(x) == "completed"), None)
        def title(x: Any) -> str | None:
            return _pick(x, "title", "mediaTitle", "subtitleToTranslate")
        return {
            "active": len(active) if r["active"] is not None else None,
            "in_progress": sum(1 for x in active if status(x) in ("inprogress", "in_progress", "1")),
            "queued": sum(1 for x in active if status(x) in ("pending", "0")),
            "last_completed": {"title": title(done), "completed_at": _pick(done, "completedAt", "updatedAt"),
                               "target": _pick(done, "targetLanguage")} if done else None,
            "total_files": _pick(r["stats"], "totalFilesTranslated"),
            "total_lines": _pick(r["stats"], "totalLinesTranslated"),
        }
