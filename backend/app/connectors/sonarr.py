from .arr import ServarrConnector
from .base import Capabilities, ConnectorMeta, api_key_field

WHERE = "In Sonarr: Settings → General → Security → API Key."


class SonarrConnector(ServarrConnector):
    api_prefix = "/api/v3"
    meta = ConnectorMeta(
        type="sonarr", name="Sonarr", description="TV series collection manager and PVR.",
        section="media", default_port=8989, accent="#0ea5e9", icon="tv", auth_method="X-Api-Key header",
        api_version="v3", docs_url="https://sonarr.tv/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_queue=True, has_library=True, has_settings=True,
                                  has_logs=True, has_manual_import=True),
    )
