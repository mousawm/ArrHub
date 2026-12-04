
import httpx
import respx

from app.db import AuditLog, SessionLocal

B = "https://10.0.0.2:8006/api2/json"
PVE = {"type": "proxmox", "name": "PVE", "host": "10.0.0.2", "port": 8006, "use_https": True, "verify_tls": False,
       "credentials": {"token_id": "arrhub@pve!arrhub", "token_secret": "s"}}
GUESTS = {"data": [{"vmid": 105, "name": "sonarr", "type": "lxc", "node": "pve", "status": "running", "cpu": 0.05, "maxcpu": 2, "mem": 512, "maxmem": 1024,
                    "netin": 10, "netout": 20, "tags": "media;arr"},
                   {"vmid": 200, "name": "win", "type": "qemu", "node": "pve2", "status": "stopped", "maxmem": 4096},
                   {"vmid": 900, "name": "tpl", "type": "lxc", "node": "pve", "status": "stopped", "template": 1}]}
UPID = "UPID:pve:000F4240:0A1B2C3D:65A1B2C3:vzreboot:105:arrhub@pve!arrhub:"


def add(c, **kw):
    r = c.post("/api/integrations", json=PVE | kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def mock_base():
    respx.get(f"{B}/nodes").mock(return_value=httpx.Response(200, json={"data": [{"node": "pve", "status": "online"}]}))
    respx.get(f"{B}/cluster/resources").mock(return_value=httpx.Response(200, json=GUESTS))


@respx.mock
def test_power_off_by_default_and_read_only(authed):
    iid = add(authed)
    r = authed.post(f"/api/apps/{iid}/guests/105/power", json={"action": "reboot"})
    assert r.status_code == 403 and "turned off" in r.json()["detail"]
    ro = add(authed, name="PVE RO", options={"allow_power_actions": True, "read_only": True})
    assert authed.post(f"/api/apps/{ro}/guests/105/power", json={"action": "reboot"}).status_code == 403
    assert authed.post(f"/api/apps/{iid}/guests/105/power", json={"action": "stop"}).status_code == 422  # D22: no hard stop


@respx.mock
def test_power_reboot_audited_and_routed_to_guest_node(authed):
    iid = add(authed, options={"allow_power_actions": True})
    mock_base()
    route = respx.post(f"{B}/nodes/pve/lxc/105/status/reboot").mock(return_value=httpx.Response(200, json={"data": UPID}))
    r = authed.post(f"/api/apps/{iid}/guests/105/power", json={"action": "reboot"})
    assert r.status_code == 200 and r.json()["upid"] == UPID and route.called
    with SessionLocal() as db:
        a = db.query(AuditLog).filter(AuditLog.action == "power.reboot").one()
        assert a.details["vmid"] == 105 and a.details["guest"] == "sonarr"
    # state guards
    assert authed.post(f"/api/apps/{iid}/guests/105/power", json={"action": "start"}).status_code == 400
    assert authed.post(f"/api/apps/{iid}/guests/900/power", json={"action": "start"}).status_code == 400
    assert authed.post(f"/api/apps/{iid}/guests/999/power", json={"action": "start"}).status_code == 502
    q = respx.post(f"{B}/nodes/pve2/qemu/200/status/start").mock(return_value=httpx.Response(200, json={"data": UPID}))
    assert authed.post(f"/api/apps/{iid}/guests/200/power", json={"action": "start"}).status_code == 200 and q.called


@respx.mock
def test_power_permission_hint(authed):
    iid = add(authed, options={"allow_power_actions": True})
    mock_base()
    respx.post(f"{B}/nodes/pve/lxc/105/status/shutdown").mock(return_value=httpx.Response(403, text="Permission check failed"))
    r = authed.post(f"/api/apps/{iid}/guests/105/power", json={"action": "shutdown"})
    assert r.status_code == 502 and "VM.PowerMgmt" in r.json()["detail"]["message"]


@respx.mock
def test_read_permission_hint(authed):
    iid = add(authed)
    mock_base()
    respx.get(f"{B}/nodes/pve/rrddata").mock(return_value=httpx.Response(
        403, json={"data": None}, extensions={"reason_phrase": b"Permission check failed (/nodes/pve, Sys.Audit)"}))
    r = authed.get(f"/api/apps/{iid}/rrd", params={"timeframe": "hour"})
    msg = r.json()["detail"]["message"]
    assert "credentials rejected" not in msg and "Sys.Audit on /nodes/pve" in msg and "Privilege Separation" in msg


@respx.mock
def test_guests_map_apps_and_arrhub_guest(authed):
    iid = add(authed)
    authed.post("/api/integrations", json={"type": "sonarr", "name": "Sonarr", "host": "10.0.0.5", "port": 8989, "credentials": {"api_key": "k"}, "proxmox_vmid": "105"})
    assert authed.put("/api/settings/arrhub-guest", json={"vmid": "200"}).status_code == 422
    assert authed.put("/api/settings/arrhub-guest", json={"integration_id": iid, "vmid": "200"}).status_code == 200
    mock_base()
    d = authed.get(f"/api/apps/{iid}/guests").json()
    g = {x["vmid"]: x for x in d["items"]}
    assert g[105]["apps"][0]["name"] == "Sonarr" and g[105]["tags"] == ["media", "arr"] and g[105]["cpu"] == 5.0
    assert g[200]["is_arrhub"] and not g[105]["is_arrhub"] and d["arrhub_vmid"] == "200" and d["power_enabled"] is False
    authed.delete(f"/api/integrations/{iid}")
    assert authed.get("/api/settings/arrhub-guest").json()["vmid"] is None


@respx.mock
def test_rrd_and_tasks(authed):
    iid = add(authed)
    mock_base()
    rr = respx.get(f"{B}/nodes/pve/rrddata").mock(return_value=httpx.Response(200, json={"data": [{"time": 1700000000, "cpu": 0.125, "memused": 5, "memtotal": 10}, {"cpu": 1}]}))
    d = authed.get(f"/api/apps/{iid}/rrd", params={"timeframe": "day"}).json()
    assert d["points"] == [{"t": 1700000000, "cpu": 12.5, "mem": 5, "maxmem": 10, "netin": None, "netout": None, "load": None, "iowait": None}]
    assert rr.calls[0].request.url.params["timeframe"] == "day"
    assert authed.get(f"/api/apps/{iid}/rrd", params={"timeframe": "decade"}).status_code == 422
    respx.get(f"{B}/nodes/pve2/qemu/200/rrddata").mock(return_value=httpx.Response(200, json={"data": [{"time": 1, "cpu": 0.5, "mem": 1}]}))
    assert authed.get(f"/api/apps/{iid}/guests/200/rrd").json()["points"][0]["cpu"] == 50.0
    respx.get(f"{B}/cluster/tasks").mock(return_value=httpx.Response(200, json={"data": [
        {"upid": UPID, "type": "vzreboot", "id": "105", "user": "root@pam", "status": "OK", "starttime": 1700000000, "endtime": 1700000009},
        {"upid": "x", "type": "vzdump", "id": "", "status": "WARNINGS: 1", "starttime": 1700000100, "endtime": 1700000200},
        {"upid": "y", "type": "aptupdate", "starttime": 1700000300}]}))
    t = authed.get(f"/api/apps/{iid}/tasks").json()
    assert [(x["label"], x["state"]) for x in t] == [("Update package lists", "running"), ("Backup", "warning"), ("Reboot", "ok")]
    assert t[2]["guest"] == "sonarr"
    respx.get(f"{B}/nodes/pve/tasks/{UPID}/status").mock(return_value=httpx.Response(200, json={"data": {"status": "stopped", "exitstatus": "OK"}}))
    assert authed.get(f"/api/apps/{iid}/power-task", params={"upid": UPID}).json()["ok"] is True
    assert authed.get(f"/api/apps/{iid}/power-task", params={"upid": "../../etc"}).status_code == 400
