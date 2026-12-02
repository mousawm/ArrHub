from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, FieldSpec


class ProxmoxConnector(BaseConnector):
    meta = ConnectorMeta(
        type="proxmox", name="Proxmox VE", description="Hypervisor host: node, LXC and VM health and power.",
        section="infrastructure", default_port=8006, default_https=True, default_verify_tls=False,
        accent="#f05a28", icon="server", auth_method="API token (PVEAPIToken)", api_version="api2/json",
        docs_url="https://pve.proxmox.com/pve-docs/api-viewer/",
        fields=[
            FieldSpec(key="token_id", label="Token ID", placeholder="arrhub@pve!arrhub",
                      help="Format: user@realm!tokenid",
                      where_to_find="Datacenter → Permissions → API Tokens → Add. Grant the PVEAuditor role on '/' for read-only; add VM.PowerMgmt only if you enable power actions."),
            FieldSpec(key="token_secret", label="Token secret", type="password", secret=True,
                      placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                      where_to_find="Shown once when the token is created. If lost, delete and recreate the token."),
            FieldSpec(key="node", label="Node name", required=False, placeholder="pve",
                      help="Optional. Defaults to the first node in the cluster."),
        ],
        capabilities=Capabilities(has_power_actions=True, has_logs=True),
        feature_toggles=[FeatureToggle(key="allow_power_actions", label="Allow LXC/VM power actions",
                                       help="Start / shutdown / reboot. Requires VM.PowerMgmt on the token.", danger=True)],
        notes="Proxmox uses a self-signed certificate by default, so 'Verify TLS' starts off.",
    )

    def default_headers(self) -> dict[str, str]:
        tid, sec = str(self.creds.get("token_id", "")).strip(), str(self.creds.get("token_secret", "")).strip()
        return {**super().default_headers(), "Authorization": f"PVEAPIToken={tid}={sec}"}

    async def fetch_version(self) -> tuple[str | None, dict[str, Any]]:
        if "!" not in str(self.creds.get("token_id", "")):
            raise ConnectorError("config", "Token ID must look like user@realm!tokenid")
        ver = await self.get("/api2/json/version")
        data = ver.get("data") if isinstance(ver, dict) else None
        if not isinstance(data, dict):
            raise ConnectorError("bad_response", "Response does not look like Proxmox VE")
        nodes = await self.get("/api2/json/nodes")
        names = [n.get("node") for n in (nodes.get("data") or [])] if isinstance(nodes, dict) else []
        return data.get("version"), {"release": data.get("release"), "nodes": names}
