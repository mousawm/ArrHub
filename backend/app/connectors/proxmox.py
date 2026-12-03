from typing import Any

from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, FieldSpec, event, pct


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

    async def fetch_summary(self) -> dict[str, Any]:
        nodes = await self.memoized("nodes", 300, lambda: self.get("/api2/json/nodes"))
        names = [n.get("node") for n in (nodes.get("data") or [])]
        node = str(self.creds.get("node") or "").strip() or (names[0] if names else None)
        if not node:
            raise ConnectorError("bad_response", "No Proxmox nodes visible to this token (check PVEAuditor on '/')")
        r = await self.soft(
            status=self.get(f"/api2/json/nodes/{node}/status"),
            guests=self.get("/api2/json/cluster/resources", params={"type": "vm"}),
            storage=self.get(f"/api2/json/nodes/{node}/storage"),
        )
        st = (r["status"] or {}).get("data") or {} if isinstance(r["status"], dict) else {}
        mem = st.get("memory") or {}
        guests = []
        for g in ((r["guests"] or {}).get("data") or []) if isinstance(r["guests"], dict) else []:
            if g.get("template"):
                continue
            guests.append({"vmid": g.get("vmid"), "name": g.get("name"), "type": g.get("type"), "node": g.get("node"),
                           "status": g.get("status"), "cpu": round(100 * (g.get("cpu") or 0), 1), "cpus": g.get("maxcpu"),
                           "mem": g.get("mem"), "maxmem": g.get("maxmem"), "mem_pct": pct(g.get("mem"), g.get("maxmem")),
                           "disk": g.get("disk"), "maxdisk": g.get("maxdisk"), "uptime": g.get("uptime")})
        running = [g for g in guests if g["status"] == "running"]
        storage = [{"id": s.get("storage"), "type": s.get("type"), "used": s.get("used"), "total": s.get("total"),
                    "used_pct": pct(s.get("used"), s.get("total"))}
                   for s in ((r["storage"] or {}).get("data") or []) if isinstance(r["storage"], dict) and s.get("active") and s.get("total")]
        return {
            "node": node, "cpu": round(100 * (st.get("cpu") or 0), 1) if st else None,
            "cpus": (st.get("cpuinfo") or {}).get("cpus"), "mem_used": mem.get("used"), "mem_total": mem.get("total"),
            "mem_pct": pct(mem.get("used"), mem.get("total")), "load": st.get("loadavg"), "uptime": st.get("uptime"),
            "storage": storage, "guests_running": len(running), "guests_stopped": len(guests) - len(running),
            "top": sorted(running, key=lambda g: g["cpu"], reverse=True)[:3],
            "guests": {str(g["vmid"]): g for g in guests},
        }

    # ---- activity: guest power/backup tasks ---------------------------------------------------
    TASK_KINDS = {"vzstart": "started", "qmstart": "started", "vzshutdown": "shut down", "qmshutdown": "shut down", "vzstop": "stopped",
                  "qmstop": "stopped", "vzreboot": "rebooted", "qmreboot": "rebooted", "vzdump": "backed up"}

    async def activity(self, limit: int = 20) -> list[dict[str, Any]]:
        r = await self.soft(tasks=self.get("/api2/json/cluster/tasks"), guests=self.memoized("guests-names", 300, lambda: self.get("/api2/json/cluster/resources", params={"type": "vm"})))
        names = {str(g.get("vmid")): (g.get("name"), g.get("type")) for g in ((r["guests"] or {}).get("data") or [])} if isinstance(r["guests"], dict) else {}
        out = []
        for t in ((r["tasks"] or {}).get("data") or []) if isinstance(r["tasks"], dict) else []:
            verb = self.TASK_KINDS.get(t.get("type") or "")
            if not verb:
                continue
            name, typ = names.get(str(t.get("id")), (None, "lxc" if (t.get("type") or "").startswith("vz") else "qemu"))
            ok = (t.get("status") or "OK") == "OK"
            label = f"{'LXC' if typ == 'lxc' else 'VM'} {t.get('id')}{f' ({name})' if name else ''} {verb}"
            out.append(event(t.get("endtime") or t.get("starttime"), ("backup" if t.get("type") == "vzdump" else "power") if ok else "failed", label,
                             f"by {t.get('user') or '?'}" + ("" if ok else f" · {t.get('status')}"), path="status"))
        return sorted(out, key=lambda e: e["ts"] or "", reverse=True)[:limit]
