from .arr import ServarrConnector
from .base import Capabilities, ConnectorMeta, api_key_field

WHERE = "In Radarr: Settings → General → Security → API Key."


class RadarrConnector(ServarrConnector):
    api_prefix = "/api/v3"
    meta = ConnectorMeta(
        type="radarr", name="Radarr", description="Movie collection manager and PVR.",
        section="media", default_port=7878, accent="#f59e0b", icon="clapperboard", auth_method="X-Api-Key header",
        api_version="v3", docs_url="https://radarr.video/docs/api/",
        fields=[api_key_field(WHERE)],
        capabilities=Capabilities(has_health=True, has_queue=True, has_library=True, has_settings=True,
                                  has_logs=True, has_manual_import=True),
    )
