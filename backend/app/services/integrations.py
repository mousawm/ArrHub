from __future__ import annotations

from ..connectors import BaseConnector, ConnectionConfig, get_connector_class
from ..crypto import decrypt_json
from ..db import Integration


def connection_config(row: Integration, credentials: dict | None = None) -> ConnectionConfig:
    return ConnectionConfig(
        host=row.host, port=row.port, url_base=row.url_base or "", use_https=row.use_https,
        verify_tls=row.verify_tls,
        credentials=credentials if credentials is not None else decrypt_json(row.credentials),
    )


def build_connector(row: Integration) -> BaseConnector:
    return get_connector_class(row.type)(connection_config(row))
