from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FieldSpec


class LingarrConnector(BaseConnector):
    """Lingarr – AI/MT subtitle translation.

    Stage 1 performs a reachability check only. Lingarr's API surface will be
    verified against its source before anything beyond this is implemented (Stage 10);
    nothing is faked in the meantime.
    """

    meta = ConnectorMeta(
        type="lingarr", name="Lingarr", description="Translates subtitles automatically using MT/LLM services.",
        section="media", default_port=9876, accent="#8b5cf6", icon="languages", auth_method="Optional API key",
        api_version="unverified", docs_url="https://github.com/lingarr-team/lingarr",
        fields=[FieldSpec(key="api_key", label="API key", type="password", secret=True, required=False,
                          placeholder="Only if API authentication is enabled",
                          where_to_find="Only needed if you enabled authentication in Lingarr's settings.")],
        capabilities=Capabilities(has_translations=True),
        notes="Connectivity check only for now. Job/queue features arrive once Lingarr's API is verified.",
    )

    def default_headers(self) -> dict[str, str]:
        h = super().default_headers()
        if self.creds.get("api_key"):
            h["X-Api-Key"] = str(self.creds["api_key"])
        h["Accept"] = "text/html,application/json"
        return h

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        resp = await self.get("/", expect_json=False)
        body = resp.text[:4000].lower()
        if "lingarr" not in body:
            raise ConnectorError("bad_response", "Something answered on this port, but it does not look like Lingarr")
        return None, {"check": "reachability"}
