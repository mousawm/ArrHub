import re
from typing import Any

from ..reasons import explain_all
from .base import BaseConnector, Capabilities, ConnectorError, ConnectorMeta, FeatureToggle, FieldSpec, event, iso_ts, pct


NODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,62}$")
UPID_RE = re.compile(r"^UPID:[A-Za-z0-9.-]+:[0-9A-Fa-f]{8}:[0-9A-Fa-f]{8}:[0-9A-Fa-f]{8}:[a-z]+:[^:/]*:[^:/]+:$")
TIMEFRAMES = {"hour", "day", "week", "month", "year"}
POWER_ACTIONS = {"start", "shutdown", "reboot"}  # D22: graceful only, no hard stop, never node power
PERM_RE = re.compile(r"Permission check failed \(([^,()]+),\s*([^()]+)\)")


def _data(x: Any) -> Any:
    return x.get("data") if isinstance(x, dict) else None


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
        capabilities=Capabilities(has_power_actions=True, has_tasks=True),
        feature_toggles=[FeatureToggle(key="allow_power_actions", label="Allow LXC/VM power actions",
                                       help="Start / shutdown / reboot. Requires VM.PowerMgmt on the token.", danger=True)],
        notes="Proxmox uses a self-signed certificate by default, so 'Verify TLS' starts off.",
    )

    def default_headers(self) -> dict[str, str]:
        tid, sec = str(self.creds.get("token_id", "")).strip(), str(self.creds.get("token_secret", "")).strip()
        return {**super().default_headers(), "Authorization": f"PVEAPIToken={tid}={sec}"}

    def _handle(self, resp: Any, expect_json: bool) -> Any:
        # Proxmox answers 403 when the token is valid but lacks a privilege (most often because the token was
        # created with Privilege Separation and has no roles of its own). Say that, not "credentials rejected".
        if resp.status_code == 403:
            m = PERM_RE.search(f"{resp.reason_phrase} {resp.text[:500]}")
            need = f" ({m.group(2).strip()} on {m.group(1).strip()})" if m else ""
            raise ConnectorError(
                "auth",
                f"HTTP 403: the API token is valid but lacks permission{need}. In Proxmox, untick Privilege Separation "
                "on the token, or grant it the PVEAuditor role on '/' (Datacenter → Permissions).", 403)
        return super()._handle(resp, expect_json)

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

    async def _node(self) -> str:
        nodes = await self.memoized("nodes", 300, lambda: self.get("/api2/json/nodes"))
        names = [n.get("node") for n in (nodes.get("data") or [])] if isinstance(nodes, dict) else []
        node = str(self.creds.get("node") or "").strip() or (names[0] if names else None)
        if not node:
            raise ConnectorError("bad_response", "No Proxmox nodes visible to this token (check PVEAuditor on '/')")
        if not NODE_RE.match(node):
            raise ConnectorError("config", "Invalid node name")
        return node

    async def fetch_summary(self) -> dict[str, Any]:
        node = await self._node()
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

    # ---- Stage 9: node, guests, charts, tasks, power ---------------------------------------
    async def app_status(self) -> dict[str, Any]:
        node = await self._node()
        r = await self.soft(status=self.get(f"/api2/json/nodes/{node}/status"), version=self.get("/api2/json/version"),
                            storage=self.get(f"/api2/json/nodes/{node}/storage"), nodes=self.get("/api2/json/nodes"))
        st = _data(r["status"]) or {}
        cpu = st.get("cpuinfo") or {}
        mem, swap, root = st.get("memory") or {}, st.get("swap") or {}, st.get("rootfs") or {}
        return {
            "node": node, "nodes": [{"node": n.get("node"), "status": n.get("status")} for n in _data(r["nodes"]) or []],
            "version": (_data(r["version"]) or {}).get("version"), "pve": st.get("pveversion"), "kernel": (st.get("current-kernel") or {}).get("release") or st.get("kversion"),
            "cpu_model": cpu.get("model"), "cpus": cpu.get("cpus"), "sockets": cpu.get("sockets"),
            "cpu": round(100 * (st.get("cpu") or 0), 1) if st else None, "load": st.get("loadavg"), "uptime": st.get("uptime"),
            "mem": {"used": mem.get("used"), "total": mem.get("total"), "pct": pct(mem.get("used"), mem.get("total"))},
            "swap": {"used": swap.get("used"), "total": swap.get("total"), "pct": pct(swap.get("used"), swap.get("total"))},
            "rootfs": {"used": root.get("used"), "total": root.get("total"), "pct": pct(root.get("used"), root.get("total"))},
            "storage": [{"id": x.get("storage"), "type": x.get("type"), "content": x.get("content"), "shared": bool(x.get("shared")),
                         "active": bool(x.get("active")), "used": x.get("used"), "total": x.get("total"), "pct": pct(x.get("used"), x.get("total"))}
                        for x in _data(r["storage"]) or []],
            "_partial": self.partial_errors or None,
        }

    async def guests(self) -> list[dict[str, Any]]:
        data = _data(await self.get("/api2/json/cluster/resources", params={"type": "vm"})) or []
        return sorted(({"vmid": g.get("vmid"), "name": g.get("name"), "type": g.get("type"), "node": g.get("node"), "status": g.get("status"),
                        "template": bool(g.get("template")), "lock": g.get("lock"), "tags": [t for t in (g.get("tags") or "").split(";") if t],
                        "cpu": round(100 * (g.get("cpu") or 0), 1), "cpus": g.get("maxcpu"), "mem": g.get("mem"), "maxmem": g.get("maxmem"),
                        "mem_pct": pct(g.get("mem"), g.get("maxmem")), "disk": g.get("disk"), "maxdisk": g.get("maxdisk"),
                        "disk_pct": pct(g.get("disk"), g.get("maxdisk")), "netin": g.get("netin"), "netout": g.get("netout"), "uptime": g.get("uptime")}
                       for g in data), key=lambda g: g["vmid"] or 0)

    async def _guest(self, vmid: int) -> dict[str, Any]:
        g = next((x for x in await self.guests() if x["vmid"] == vmid), None)
        if not g:
            raise ConnectorError("not_found", f"No LXC or VM with ID {vmid}")
        if g["type"] not in ("lxc", "qemu") or not NODE_RE.match(str(g["node"] or "")):
            raise ConnectorError("bad_response", "Unexpected guest type or node")
        return g

    @staticmethod
    def _rrd(rows: Any, keys: dict[str, str]) -> list[dict[str, Any]]:
        out = []
        for x in rows or []:
            if not isinstance(x, dict) or x.get("time") is None:
                continue
            p = {"t": int(x["time"])}
            for k, src in keys.items():
                v = x.get(src)
                p[k] = round(100 * v, 2) if k == "cpu" and isinstance(v, (int, float)) else v
            out.append(p)
        return out

    async def node_rrd(self, timeframe: str = "hour") -> dict[str, Any]:
        if timeframe not in TIMEFRAMES:
            raise ConnectorError("config", "Unknown timeframe")
        node = await self._node()
        rows = _data(await self.get(f"/api2/json/nodes/{node}/rrddata", params={"timeframe": timeframe, "cf": "AVERAGE"}))
        return {"timeframe": timeframe, "points": self._rrd(rows, {"cpu": "cpu", "mem": "memused", "maxmem": "memtotal", "netin": "netin",
                                                                     "netout": "netout", "load": "loadavg", "iowait": "iowait"})}

    async def guest_rrd(self, vmid: int, timeframe: str = "hour") -> dict[str, Any]:
        if timeframe not in TIMEFRAMES:
            raise ConnectorError("config", "Unknown timeframe")
        g = await self._guest(vmid)
        rows = _data(await self.get(f"/api2/json/nodes/{g['node']}/{g['type']}/{vmid}/rrddata", params={"timeframe": timeframe, "cf": "AVERAGE"}))
        return {"timeframe": timeframe, "vmid": vmid, "points": self._rrd(rows, {"cpu": "cpu", "mem": "mem", "maxmem": "maxmem", "netin": "netin",
                                                                                 "netout": "netout", "diskread": "diskread", "diskwrite": "diskwrite"})}

    async def tasks(self) -> list[dict[str, Any]]:
        r = await self.soft(tasks=self.get("/api2/json/cluster/tasks"), guests=self.memoized("guests-names", 300, lambda: self.get("/api2/json/cluster/resources", params={"type": "vm"})))
        names = {str(g.get("vmid")): g.get("name") for g in _data(r["guests"]) or []}
        if r["tasks"] is None:
            raise ConnectorError("bad_response", "; ".join(self.partial_errors) or "Couldn't list tasks")
        out = []
        for t in _data(r["tasks"]) or []:
            st = t.get("status")
            out.append({"upid": t.get("upid"), "node": t.get("node"), "type": t.get("type"), "label": TASK_LABELS.get(t.get("type") or "", t.get("type")),
                        "id": t.get("id") or None, "guest": names.get(str(t.get("id"))), "user": t.get("user"),
                        "start": iso_ts(t.get("starttime")), "end": iso_ts(t.get("endtime")),
                        "state": "running" if not t.get("endtime") else ("ok" if st == "OK" else ("warning" if (st or "").startswith("WARNINGS") else "error")),
                        "status": st, "reasons": explain_all([st], "Proxmox") if t.get("endtime") and st != "OK" else []})
        return sorted(out, key=lambda t: t["start"] or "", reverse=True)[:100]

    async def guest_power(self, vmid: int, action: str) -> dict[str, Any]:
        if action not in POWER_ACTIONS:
            raise ConnectorError("config", f"Unsupported power action '{action}'")
        g = await self._guest(vmid)
        if g["template"]:
            raise ConnectorError("config", f"{g['name'] or vmid} is a template")
        if action == "start" and g["status"] == "running":
            raise ConnectorError("config", f"{g['name'] or vmid} is already running")
        if action in ("shutdown", "reboot") and g["status"] != "running":
            raise ConnectorError("config", f"{g['name'] or vmid} isn't running")
        try:
            res = await self.request("POST", f"/api2/json/nodes/{g['node']}/{g['type']}/{vmid}/status/{action}", retry=False)
        except ConnectorError as e:
            if e.status_code == 403 or e.kind == "auth":
                raise ConnectorError("auth", "The API token lacks VM.PowerMgmt on this guest (Datacenter → Permissions)", e.status_code) from e
            raise
        self.memo.pop("guests-names", None)
        return {"upid": _data(res), "vmid": vmid, "name": g["name"], "type": g["type"], "node": g["node"], "action": action}

    async def task_status(self, upid: str) -> dict[str, Any]:
        if not UPID_RE.match(upid or ""):
            raise ConnectorError("config", "Invalid task id")
        node = upid.split(":")[1]
        d = _data(await self.get(f"/api2/json/nodes/{node}/tasks/{upid}/status")) or {}
        done = d.get("status") == "stopped"
        return {"upid": upid, "done": done, "ok": done and d.get("exitstatus") == "OK", "exitstatus": d.get("exitstatus")}


TASK_LABELS = {"vzstart": "Start", "qmstart": "Start", "vzshutdown": "Shutdown", "qmshutdown": "Shutdown", "vzstop": "Stop", "qmstop": "Stop",
               "vzreboot": "Reboot", "qmreboot": "Reboot", "vzdump": "Backup", "vzcreate": "Create", "qmcreate": "Create", "vzdestroy": "Destroy",
               "qmdestroy": "Destroy", "aptupdate": "Update package lists", "imgcopy": "Copy image", "vncproxy": "Console", "vncshell": "Shell",
               "termproxy": "Console", "qmigrate": "Migrate", "vzmigrate": "Migrate", "startall": "Start all", "stopall": "Stop all",
               "srvreload": "Reload service", "srvrestart": "Restart service", "download": "Download", "zfscreate": "Create ZFS", "qmclone": "Clone",
               "vzclone": "Clone", "qmsnapshot": "Snapshot", "vzsnapshot": "Snapshot"}
