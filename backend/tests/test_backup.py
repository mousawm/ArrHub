"""Stage 12: encrypted settings export → import with a diff."""
import json

PW = "correct-horse-battery"
PP = "a long backup passphrase"


def add(c, **kw):
    body = {"host": "10.0.0.5", "port": 1, "credentials": {"api_key": "k"}} | kw
    r = c.post("/api/integrations", json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def export(c, pp=PP, pw=PW):
    return c.post("/api/backup/export", json={"password": pw, "passphrase": pp})


def test_export_import_roundtrip_with_diff(authed):
    c = authed
    son = add(c, type="sonarr", name="Sonarr", credentials={"api_key": "sonarr-secret-key"})
    rad = add(c, type="radarr", name="Radarr", port=7878)
    c.put("/api/notifications/rules", json={"rules": {"disk_full": {"threshold": 80}}})
    c.post("/api/notifications/targets", json={"name": "Apprise LXC", "kind": "apprise_api", "api_url": "http://10.0.0.40:8000", "key": "arrhub-key"})
    c.put("/api/prefs/sidebar", json={"value": {"order": ["tools", "media"]}})
    # wrong account password / short passphrase refused
    assert export(c, pw="nope").status_code == 403
    assert export(c, pp="short").status_code == 422
    r = export(c)
    assert r.status_code == 200 and r.headers["content-disposition"].startswith('attachment; filename="arrhub-settings-')
    blob = r.content
    doc = json.loads(blob)
    assert doc["format"] == "arrhub-export" and doc["counts"] == {"integrations": 2, "notification_targets": 1}
    assert b"sonarr-secret-key" not in blob and b"arrhub-key" not in blob and b"Sonarr" not in blob  # all encrypted

    # change things after the export
    c.delete(f"/api/integrations/{rad}")
    add(c, type="prowlarr", name="Prowlarr", port=9696)
    c.put(f"/api/integrations/{son}", json={"type": "sonarr", "name": "Sonarr", "host": "10.0.0.99", "port": 8989, "credentials": {"api_key": "other"}})
    c.put("/api/notifications/rules", json={"rules": {"disk_full": {"threshold": 95}}})

    files = {"file": ("backup.arrhub", blob, "application/octet-stream")}
    bad = c.post("/api/backup/import/preview", files=files, data={"passphrase": "wrong passphrase!"})
    assert bad.status_code == 422 and "Wrong passphrase" in bad.json()["detail"]
    tampered = doc | {"counts": {"integrations": 9, "notification_targets": 1}}
    t = c.post("/api/backup/import/preview", files={"file": ("x", json.dumps(tampered).encode())}, data={"passphrase": PP})
    assert t.status_code == 422
    assert c.post("/api/backup/import/preview", files={"file": ("x", b"hello")}, data={"passphrase": PP}).status_code == 422

    p = c.post("/api/backup/import/preview", files=files, data={"passphrase": PP}).json()
    plan = p["plan"]
    assert [i["name"] for i in plan["integrations"]["added"]] == ["Radarr"]
    assert [i["name"] for i in plan["integrations"]["removed"]] == ["Prowlarr"]
    ch = plan["integrations"]["changed"][0]
    assert ch["name"] == "Sonarr" and {"field": "host", "from": "10.0.0.99", "to": "10.0.0.5"} in ch["changes"]
    assert {"field": "credentials", "from": "(set)", "to": "(replaced)"} in ch["changes"]
    assert any(s["field"] == "Alert rules" for s in plan["settings"]) and plan["total"] >= 4
    assert "sonarr-secret-key" not in json.dumps(p) and "other" not in json.dumps(p)

    # apply needs the account password
    assert c.post("/api/backup/import/apply", files=files, data={"passphrase": PP, "password": "nope"}).status_code == 403
    r = c.post("/api/backup/import/apply", files=files, data={"passphrase": PP, "password": PW})
    assert r.status_code == 200 and r.json()["removed"] == 1
    ints = {i["name"]: i for i in c.get("/api/integrations").json()}
    assert set(ints) == {"Sonarr", "Radarr"} and ints["Sonarr"]["host"] == "10.0.0.5" and ints["Radarr"]["id"] == rad
    rules = {r["id"]: r for r in c.get("/api/notifications/rules").json()["rules"]}
    assert rules["disk_full"]["threshold"] == 80
    assert [t["name"] for t in c.get("/api/notifications/targets").json()] == ["Apprise LXC"]
    assert c.get("/api/prefs/sidebar").json()["value"] == {"order": ["tools", "media"]}
    # the restored credentials work (decryptable server-side, still hidden from the browser)
    from app.crypto import decrypt_json
    from app.db import Integration, SessionLocal
    with SessionLocal() as db:
        assert decrypt_json(db.get(Integration, son).credentials) == {"api_key": "sonarr-secret-key"}
    # nothing left to change after importing the same file
    assert c.post("/api/backup/import/preview", files=files, data={"passphrase": PP}).json()["plan"]["total"] == 0
    acts = [a["action"] for a in c.get("/api/audit").json()]
    assert {"backup.export", "backup.import", "backup.export_denied", "backup.import_denied"} <= set(acts)
    assert "sonarr-secret-key" not in json.dumps(c.get("/api/audit").json())
