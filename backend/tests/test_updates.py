"""ArrHub self-update: release check, alert + notification, opt-in Watchtower trigger."""
import asyncio

import httpx
import pytest
import respx

from app import version
from app.services import updates

GH = "https://api.github.com/repos/mousawm/arrhub/releases/latest"
WT = "http://watchtower:8080/v1/update"
REL = {"tag_name": "v1.2.0", "name": "ArrHub 1.2.0", "html_url": "https://github.com/mousawm/arrhub/releases/tag/v1.2.0",
       "published_at": "2026-12-01T10:00:00Z", "body": "### New\n- Update button"}


@pytest.fixture
def v110(monkeypatch):
    monkeypatch.setattr(updates, "VERSION", "1.1.0")
    monkeypatch.delenv("WATCHTOWER_HTTP_API_TOKEN", raising=False)
    monkeypatch.delenv("ARRHUB_WATCHTOWER_TOKEN", raising=False)


def test_semver():
    assert version.is_newer("v1.10.0", "1.9.3") and not version.is_newer("1.2.0", "1.2.0")
    assert version.is_newer("1.2.0", "1.2.0-rc.1") and not version.is_newer("1.2.0-rc.1", "1.2.0")
    assert version.is_dev("dev") and not version.is_dev("1.0.0") and not version.is_newer("1.0.0", "dev")


def test_check_alert_and_notification(authed, v110, monkeypatch):
    c = authed
    from app.crypto import encrypt_json
    from app.db import NotificationTarget, SessionLocal
    from app.services import alerts
    import app.services.notify as notify
    with SessionLocal() as db:
        db.add(NotificationTarget(name="ntfy", kind="apprise", secret=encrypt_json({"urls": ["json://h/x"]}),
                                  summary=["json"], min_severity="error", categories=[]))
        db.commit()
    sent = []

    async def fake_send(kind, secret, title, body, ntype):
        sent.append(title)
    monkeypatch.setattr(notify, "send", fake_send)
    with respx.mock(assert_all_called=False) as m:
        m.get(GH).respond(404, json={"message": "Not Found"})
        st = c.post("/api/system/update/check").json()
        assert st["latest"] is None and "No releases" in st["error"] and not st["update_available"]
        m.get(GH).respond(json=REL)
        st = c.post("/api/system/update/check").json()
    assert st["current"] == "1.1.0" and st["latest"] == "1.2.0" and st["update_available"]
    assert st["release"]["notes"].startswith("### New") and st["watchtower"] == {"configured": False, "host": None}
    # GitHub down later: the last known release is kept
    with respx.mock() as m:
        m.get(GH).mock(side_effect=httpx.ConnectError("x"))
        st = c.post("/api/system/update/check").json()
    assert st["latest"] == "1.2.0" and "Couldn't reach GitHub" in st["error"]
    # the check itself opened the alert and sent it (update notices ignore the severity filter)
    al = [a for a in c.get("/api/alerts").json() if a["category"] == "update"]
    assert al and al[0]["title"] == "ArrHub 1.2.0 is available"
    assert sent == ["ArrHub · ArrHub 1.2.0 is available"]
    # the rule can switch it off
    c.put("/api/notifications/rules", json={"rules": {"arrhub_update": {"enabled": False}}})
    asyncio.run(alerts.run_alerts())
    assert not [a for a in c.get("/api/alerts").json() if a["category"] == "update"]


def test_apply_is_opt_in_and_triggers_watchtower(authed, v110, monkeypatch):
    c = authed
    with respx.mock() as m:
        m.get(GH).respond(json=REL)
        c.post("/api/system/update/check")
    assert c.post("/api/system/update/apply").status_code == 403  # switch off by default
    c.put("/api/system/update/settings", json={"allow_apply": True})
    assert c.post("/api/system/update/apply").status_code == 409  # no Watchtower configured
    monkeypatch.setenv("WATCHTOWER_HTTP_API_TOKEN", "wt-secret-token")
    st = c.get("/api/system/update").json()
    assert st["watchtower"] == {"configured": True, "host": "watchtower:8080"} and "wt-secret" not in str(st)
    with respx.mock() as m:
        m.get(WT).respond(401)
        assert c.post("/api/system/update/watchtower/test").json()["ok"]
        wrong = m.post(WT).respond(401)
        r = c.post("/api/system/update/apply")
        assert r.status_code == 502 and "refused the token" in r.json()["detail"]
        assert wrong.calls.last.request.headers["authorization"] == "Bearer wt-secret-token"
        assert c.get("/api/system/update").json()["pending"] is None
        # Watchtower finishes quickly without replacing us: nothing newer to pull
        m.post(WT).respond(200)
        r = c.post("/api/system/update/apply")
        assert r.status_code == 409 and "no newer" in r.json()["detail"]
        # Watchtower is busy pulling (no quick answer), then restarts us = started
        async def slow(request):
            await asyncio.sleep(30)
            return httpx.Response(200)
        monkeypatch.setattr(updates.trigger, "__defaults__", (0.2,))
        m.post(WT).mock(side_effect=slow)
        r = c.post("/api/system/update/apply")
        assert r.status_code == 200 and r.json() == {"started": True, "from": "1.1.0", "to": "1.2.0"}
    st = c.get("/api/system/update").json()
    assert st["pending"]["to"] == "1.2.0"
    assert c.post("/api/system/update/apply").status_code == 409  # already in progress
    # the new container starts on 1.2.0
    monkeypatch.setattr(updates, "VERSION", "1.2.0")
    updates.finish_pending()
    st = c.get("/api/system/update").json()
    assert st["pending"] is None and st["last"]["ok"] and st["last"]["to"] == "1.2.0" and not st["update_available"]
    acts = [a["action"] for a in c.get("/api/audit").json()]
    assert {"update.settings", "update.start", "update.failed", "update.done"} <= set(acts)
    assert "wt-secret-token" not in str(c.get("/api/audit").json())
