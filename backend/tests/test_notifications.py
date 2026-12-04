"""Stage 12: alert rules (thresholds, durations, on/off) and Apprise notification targets."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import respx

from app.services import alerts as engine
from app.services import notify
from app.services.poller import poller
from tests.test_alerts_home import add, reset_poller, snap

API = "http://10.0.0.40:8000"


def run():
    asyncio.run(engine.run_alerts())


def titles(c):
    return sorted(a["title"] for a in c.get("/api/alerts").json())


def test_rules_thresholds_toggle_and_duration(authed):
    c = authed
    reset_poller()
    engine._since.clear()
    son = add(c, type="sonarr", name="Sonarr")
    poller.cache[son] = snap(son)
    poller.summaries[son] = {"storage": [{"path": "/data", "free": 200, "total": 1000}],  # 80% used
                             "queue": {"attention": 1, "attention_items": [{"title": "a"}]}}
    rules = {r["id"]: r for r in c.get("/api/notifications/rules").json()["rules"]}
    assert rules["disk_full"]["threshold"] == 85 and rules["import_stuck"]["duration"] == 0 and rules["app_offline"]["enabled"]
    run()
    assert titles(c) == ["Sonarr: 1 download needs attention"]  # 80% < 85%
    # lower the disk threshold; make stuck imports wait 30 minutes; turn health off
    r = c.put("/api/notifications/rules", json={"rules": {"disk_full": {"threshold": 75}, "import_stuck": {"duration": 30},
                                                            "app_health": {"enabled": False}}})
    assert r.status_code == 200 and len(r.json()["changed"]) == 3
    poller.summaries[son]["health"] = [{"type": "error", "source": "X", "message": "Broken"}]
    run()
    t = titles(c)
    assert "Sonarr: /data is 80% full" in t and not any("Broken" in x for x in t)
    assert "Sonarr: 1 download needs attention" in t  # already open: stays open despite the new duration
    # a new stuck download is held back until it has lasted 30 minutes
    c.put("/api/notifications/rules", json={"rules": {"import_stuck": {"enabled": False}}})
    run()
    assert "Sonarr: 1 download needs attention" not in titles(c)
    c.put("/api/notifications/rules", json={"rules": {"import_stuck": {"enabled": True}}})
    run()
    assert "Sonarr: 1 download needs attention" not in titles(c)
    fp = f"queue:{son}"
    engine._since[fp] = datetime.now(timezone.utc) - timedelta(minutes=31)
    run()
    assert "Sonarr: 1 download needs attention" in titles(c)
    # validation
    assert c.put("/api/notifications/rules", json={"rules": {"nope": {"enabled": True}}}).status_code == 422
    assert c.put("/api/notifications/rules", json={"rules": {"app_offline": {"threshold": 80}}}).status_code == 422
    assert c.put("/api/notifications/rules", json={"rules": {"disk_full": {"threshold": 20}}}).status_code == 422
    assert any(a["action"] == "alerts.rules" for a in c.get("/api/audit").json())


def test_targets_secrets_validation_and_test(authed):
    c = authed
    # built-in Apprise: URLs validated, never returned
    bad = c.post("/api/notifications/targets", json={"name": "Phone", "kind": "apprise", "urls": ["nonsense://x"]})
    assert bad.status_code == 422 and "nonsense://" in bad.json()["detail"]
    r = c.post("/api/notifications/targets", json={"name": "Phone", "kind": "apprise",
                                                   "urls": ["ntfy://ntfy.sh/arrhub-secret-topic", "tgram://123456:ABCDEF/987"]})
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["summary"] == ["ntfy://", "tgram://"] and "secret-topic" not in json.dumps(c.get("/api/notifications/targets").json())
    # edit without urls keeps them
    r = c.put(f"/api/notifications/targets/{t['id']}", json={"name": "Phone", "kind": "apprise", "min_severity": "error"})
    assert r.status_code == 200 and r.json()["summary"] == ["ntfy://", "tgram://"] and r.json()["min_severity"] == "error"
    # external Apprise API with a config key
    r = c.post("/api/notifications/targets", json={"name": "Apprise LXC", "kind": "apprise_api", "api_url": API, "key": "arrhub"})
    assert r.status_code == 200 and r.json()["summary"] == ["Apprise API at 10.0.0.40:8000", "config key"]
    api_id = r.json()["id"]
    assert c.post("/api/notifications/targets", json={"name": "x", "kind": "apprise_api", "api_url": "ftp://x"}).status_code == 422
    with respx.mock(assert_all_called=False) as m:
        ok = m.post(f"{API}/notify/arrhub").respond(200, json={})
        assert c.post(f"/api/notifications/targets/{api_id}/test").json() == {"ok": True, "message": "Test notification sent"}
        body = json.loads(ok.calls.last.request.content)
        assert body["title"] == "ArrHub · Test notification" and body["type"] == "info"
        m.post(f"{API}/notify/arrhub").respond(424, json={"error": "One or more notifications could not be sent"})
        r = c.post(f"/api/notifications/targets/{api_id}/test").json()
        assert r["ok"] is False and "HTTP 424" in r["message"]
    # unsaved form test (stateless URLs through the API)
    with respx.mock(assert_all_called=False) as m:
        st = m.post(f"{API}/notify/").respond(200, json={})
        r = c.post("/api/notifications/test", json={"name": "x", "kind": "apprise_api", "api_url": API, "urls": ["json://10.0.0.9/hook?token=zzz"]})
        assert r.json()["ok"] and json.loads(st.calls.last.request.content)["urls"] == "json://10.0.0.9/hook?token=zzz"
    audit = json.dumps(c.get("/api/audit").json())
    assert "secret-topic" not in audit and "ABCDEF" not in audit and "zzz" not in audit
    assert c.delete(f"/api/notifications/targets/{t['id']}").status_code == 200


def test_alerts_dispatch_filters_cooldown_and_log(authed, monkeypatch):
    c = authed
    reset_poller()
    engine._since.clear()
    notify._last_sent.clear()
    c.put("/api/notifications/settings", json={"base_url": "http://192.168.1.10:8765/"})
    c.post("/api/notifications/targets", json={"name": "Errors only", "kind": "apprise_api", "api_url": API, "key": "k1", "min_severity": "error"})
    c.post("/api/notifications/targets", json={"name": "Storage", "kind": "apprise_api", "api_url": API, "key": "k2", "min_severity": "info",
                                               "categories": ["storage"], "on_resolved": True})
    son = add(c, type="sonarr", name="Sonarr")
    rad = add(c, type="radarr", name="Radarr")
    poller.cache.update({son: snap(son, "offline", message="refused", error_kind="unreachable"), rad: snap(rad)})
    poller.summaries[rad] = {"storage": [{"path": "/movies", "free": 50, "total": 1000}]}
    with respx.mock(assert_all_called=False) as m:
        k1 = m.post(f"{API}/notify/k1").respond(200, json={})
        k2 = m.post(f"{API}/notify/k2").respond(500, text="boom")
        run()
        assert k1.call_count == 1 and "Sonarr is unreachable" in json.loads(k1.calls.last.request.content)["title"]
        assert k2.call_count == 1
        sent = json.loads(k2.calls.last.request.content)
        assert "/movies is 95% full" in sent["title"] and sent["body"].endswith("http://192.168.1.10:8765/app/%d" % rad) and sent["type"] == "warning"
        run()  # still open: nothing new
        assert k1.call_count == 1 and k2.call_count == 1
        poller.summaries[rad] = {"storage": [{"path": "/movies", "free": 900, "total": 1000}]}
        k2.respond(200, json={})
        run()  # resolved → only the target that asked for resolutions
        assert k2.call_count == 2 and json.loads(k2.calls.last.request.content)["title"].startswith("ArrHub · Resolved:")
        assert json.loads(k2.calls.last.request.content)["type"] == "success" and k1.call_count == 1
    log = c.get("/api/notifications/log").json()
    assert [e["ok"] for e in log] == [True, False, True] and "HTTP 500" in log[1]["error"]
    # flapping: reopened within the cooldown is not re-sent
    ev = [{"event": "opened", "fingerprint": "x", "severity": "error", "category": "connection", "title": "t", "message": "", "link": ""}]
    with respx.mock(assert_all_called=False) as m:
        k1 = m.post(f"{API}/notify/k1").respond(200, json={})
        assert asyncio.run(notify.dispatch(ev)) == 1 and asyncio.run(notify.dispatch(ev)) == 0


def test_scrub_hides_tokens():
    assert notify.scrub("Failed to send to tgram://123:ABC/456 (timeout)") == "Failed to send to tgram://… (timeout)"
