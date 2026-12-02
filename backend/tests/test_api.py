import httpx
import respx

from app.db import AuditLog, Integration, SessionLocal

SONARR = {"type": "sonarr", "name": "Sonarr", "host": "192.168.1.10", "port": 8989,
          "credentials": {"api_key": "supersecretkey123"}}


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_first_run_setup_flow(client):
    assert client.get("/api/auth/state").json() == {"needs_setup": True, "user": None}
    r = client.post("/api/auth/setup", json={"username": "admin", "password": "short"})
    assert r.status_code == 422
    r = client.post("/api/auth/setup", json={"username": "admin", "password": "correct-horse-battery"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/auth/state").json()["user"]["username"] == "admin"
    assert client.post("/api/auth/setup", json={"username": "x2xx", "password": "correct-horse-battery"}).status_code == 409


def test_requires_auth(client):
    assert client.get("/api/integrations").status_code == 401


def test_csrf_header_required(authed):
    r = authed.post("/api/integrations", json=SONARR, headers={"X-Requested-With": ""})
    assert r.status_code == 403


def test_login_rate_limited(authed):
    authed.post("/api/auth/logout")
    for _ in range(5):
        assert authed.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert authed.post("/api/auth/login", json={"username": "admin", "password": "nope"}).status_code == 429


def test_create_integration_never_returns_secret(authed):
    r = authed.post("/api/integrations", json=SONARR)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["credentials"] == {"api_key": {"set": True}}
    assert "supersecretkey123" not in r.text
    assert "supersecretkey123" not in authed.get("/api/integrations").text
    # encrypted at rest
    with SessionLocal() as db:
        row = db.get(Integration, body["id"])
        assert "supersecretkey123" not in row.credentials
        audit = db.query(AuditLog).filter(AuditLog.action == "integration.create").one()
        assert "supersecretkey123" not in str(audit.details)


def test_update_keeps_secret_when_blank(authed):
    iid = authed.post("/api/integrations", json=SONARR).json()["id"]
    upd = {**SONARR, "name": "Sonarr 4K", "port": 8990, "credentials": {"api_key": ""}}
    r = authed.put(f"/api/integrations/{iid}", json=upd)
    assert r.status_code == 200 and r.json()["name"] == "Sonarr 4K"
    from app.crypto import decrypt_json
    with SessionLocal() as db:
        assert decrypt_json(db.get(Integration, iid).credentials)["api_key"] == "supersecretkey123"


def test_multiple_instances_and_reorder_and_unique_names(authed):
    a = authed.post("/api/integrations", json=SONARR).json()["id"]
    b = authed.post("/api/integrations", json={**SONARR, "name": "Sonarr 4K"}).json()["id"]
    assert authed.post("/api/integrations", json=SONARR).status_code == 409
    authed.post("/api/integrations/reorder", json={"ids": [b, a]})
    assert [i["id"] for i in authed.get("/api/integrations").json()] == [b, a]


def test_disable_and_delete(authed):
    iid = authed.post("/api/integrations", json=SONARR).json()["id"]
    r = authed.patch(f"/api/integrations/{iid}", json={"enabled": False})
    assert r.json()["enabled"] is False and r.json()["status"]["state"] == "disabled"
    assert authed.delete(f"/api/integrations/{iid}").status_code == 200
    assert authed.get("/api/integrations").json() == []


def test_validation_errors(authed):
    assert authed.post("/api/integrations", json={**SONARR, "type": "nope"}).status_code == 422
    assert authed.post("/api/integrations", json={**SONARR, "host": "bad host!"}).status_code == 422
    assert authed.post("/api/integrations", json={**SONARR, "accent_color": "red"}).status_code == 422


@respx.mock
def test_test_endpoint_uses_stored_secret(authed):
    iid = authed.post("/api/integrations", json=SONARR).json()["id"]
    route = respx.get("http://192.168.1.10:8989/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"appName": "Sonarr", "version": "4.0.0"}))
    r = authed.post("/api/integrations/test", json={**SONARR, "id": iid, "credentials": {"api_key": ""}})
    assert r.json()["ok"] is True and r.json()["version"] == "4.0.0"
    assert route.calls[-1].request.headers["X-Api-Key"] == "supersecretkey123"


def test_catalog(authed):
    data = authed.get("/api/integrations/catalog").json()
    assert {s["id"] for s in data["sections"]} == {"media", "indexers", "requests", "infrastructure"}
    assert any(c["type"] == "plex" for c in data["connectors"])


def test_prefs_roundtrip(authed):
    assert authed.put("/api/prefs/appearance", json={"theme": "light"}).status_code == 200
    assert authed.get("/api/prefs/appearance").json() == {"theme": "light"}
    assert authed.put("/api/prefs/evil", json={}).status_code == 404
