from .arr import ServarrConnector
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
