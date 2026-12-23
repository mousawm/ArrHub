from datetime import datetime, timezone

from app.db import Alert, Integration, SessionLocal
from app.services import alerts as engine
from app.services.poller import StatusSnapshot, poller


def snap(i, state="online", **kw):
    return StatusSnapshot(id=i, state=state, checked_at=datetime.now(timezone.utc), **kw)


def add(client, **kw):
    body = {"host": "10.0.0.5", "port": 1, "credentials": {"api_key": "k"}} | kw
    r = client.post("/api/integrations", json=body)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def reset_poller():
    for d in (poller.cache, poller.summaries, poller.summary_errors, poller.history, poller.memo):
        d.clear()


def test_alert_lifecycle_and_dependency(authed):
    reset_poller()
    son = add(authed, type="sonarr", name="Sonarr")
    prow = add(authed, type="prowlarr", name="Prowlarr")
    poller.cache.update({son: snap(son), prow: snap(prow, "offline", message="refused", error_kind="unreachable")})
    poller.summaries[son] = {"health": [{"type": "warning", "source": "X", "message": "Disk slow"}],
                             "queue": {"attention": 2, "attention_items": [{"title": "a"}]},
                             "storage": [{"path": "/data", "free": 50, "total": 1000}]}
    import asyncio
    asyncio.run(engine.run_alerts())
    titles = sorted(a["title"] for a in authed.get("/api/alerts").json())
    assert "Prowlarr is unreachable" in titles
    assert "Sonarr can't search: Prowlarr offline" in titles
    assert "Sonarr: Disk slow" in titles and "Sonarr: 2 downloads need attention" in titles
    assert "Sonarr: /data is 95% full" in titles
    assert authed.get("/api/alerts/count").json()["count"] == 5

    # acknowledge + snooze reduce the bell count
    rows = authed.get("/api/alerts").json()
    authed.post(f"/api/alerts/{rows[0]['id']}/ack")
    authed.post(f"/api/alerts/{rows[1]['id']}/snooze", json={"minutes": 60})
    assert authed.get("/api/alerts/count").json()["count"] == 3

    # Prowlarr recovers -> its alerts resolve and move to history
    poller.cache[prow] = snap(prow)
    asyncio.run(engine.run_alerts())
    open_titles = [a["title"] for a in authed.get("/api/alerts").json()]
    assert "Prowlarr is unreachable" not in open_titles and "Sonarr can't search: Prowlarr offline" not in open_titles
    assert any(a["title"] == "Prowlarr is unreachable" for a in authed.get("/api/alerts?state=resolved").json())


def test_pending_integrations_keep_their_alerts(authed):
    reset_poller()
    son = add(authed, type="sonarr", name="Sonarr")
    with SessionLocal() as db:
        db.add(Alert(fingerprint=f"conn:{son}", integration_id=son, severity="error", category="connection", title="old"))
        db.commit()
    import asyncio
    other = add(authed, type="radarr", name="Radarr")
    poller.cache[other] = snap(other)
    asyncio.run(engine.run_alerts())  # Sonarr not yet polled after restart -> alert untouched
    assert [a["title"] for a in authed.get("/api/alerts").json()] == ["old"]


def test_home_strip_only_includes_configured_features(authed):
    reset_poller()
    son = add(authed, type="sonarr", name="Sonarr")
    poller.cache[son] = snap(son)
    poller.summaries[son] = {"storage": [{"path": "/tv", "free": 100, "total": 1000}]}
    strip = authed.get("/api/home").json()["strip"]
    assert set(strip) == {"health", "storage"}
    assert strip["storage"]["pct_free"] == 10.0 and strip["storage"]["low"] is True

    qb = add(authed, type="qbittorrent", name="qBit", credentials={})
    pve = add(authed, type="proxmox", name="PVE", credentials={"token_id": "a@b!c", "token_secret": "s"})
    js = add(authed, type="jellyfin", name="JF")
    add(authed, type="seerr", name="Seerr")  # never polled -> value None but item present
    poller.cache.update({qb: snap(qb), pve: snap(pve), js: snap(js)})
    poller.summaries[qb] = {"dl_speed": 1000, "downloading": 3, "waiting": 64}
    poller.summaries[js] = {"stream_count": 2, "transcode": 1}
    poller.summaries[pve] = {"storage": [{"id": "local", "used": 50, "total": 100}], "guests": {"101": {"vmid": 101, "name": "sonarr", "cpu": 3.0, "mem_pct": 40}}}
    with SessionLocal() as db:
        db.get(Integration, son).proxmox_vmid = "101"
        db.commit()
    data = authed.get("/api/home").json()
    s = data["strip"]
    assert s["downloads"]["dl_speed"] == 1000 and s["downloads"]["active"] == 3 and s["downloads"]["waiting"] == 64
    assert s["playing"] == {"streams": 2, "transcode": 1}
    assert s["requests"] == {"pending": None}
    assert s["storage"]["label"] == "/tv"  # 10% free beats Proxmox 50%
    assert data["widgets"][str(son)]["lxc"]["name"] == "sonarr"


def test_image_proxy_rejects_arbitrary_paths(authed):
    jf = add(authed, type="jellyfin", name="JF")
    assert authed.get(f"/api/integrations/{jf}/image", params={"path": "/System/Info"}).status_code == 404
    son = add(authed, type="sonarr", name="S")
    assert authed.get(f"/api/integrations/{son}/image", params={"path": "/Items/a/Images/Primary"}).status_code == 404


def test_home_settings_pref_allowed(authed):
    assert authed.put("/api/prefs/home_settings", json={"refresh_seconds": 60}).status_code == 200
