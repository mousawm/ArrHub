import httpx
import respx

from app.db import AuditLog, SessionLocal

SON = {"type": "sonarr", "name": "Sonarr", "host": "10.0.0.5", "port": 8989, "credentials": {"api_key": "k"}}


def add(c, **kw):
    r = c.post("/api/integrations", json=SON | kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


@respx.mock
def test_action_audited(authed):
    iid = add(authed)
    respx.post("http://10.0.0.5:8989/api/v3/command").mock(return_value=httpx.Response(201, json={"id": 5, "name": "RssSync", "status": "queued"}))
    r = authed.post(f"/api/apps/{iid}/actions", json={"action": "rss_sync"})
    assert r.status_code == 200 and r.json()["id"] == 5
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "action.rss_sync").count() == 1


def test_read_only_blocks_writes(authed):
    iid = add(authed, options={"read_only": True})
    for path, body in (("actions", {"action": "rss_sync"}), ("queue/remove", {"ids": [1]}), ("library/monitor", {"ids": [1], "monitored": True}),
                       ("library/1/manage", {"monitored": True})):
        r = authed.post(f"/api/apps/{iid}/{path}", json=body)
        assert r.status_code == 403 and "read-only" in r.json()["detail"]


@respx.mock
def test_manage_is_audited_with_what_changed(authed):
    iid = add(authed)
    api = "http://10.0.0.5:8989/api/v3"
    respx.get(f"{api}/qualityprofile").mock(return_value=httpx.Response(200, json=[{"id": 2, "name": "UHD"}]))
    respx.get(f"{api}/series/3").mock(return_value=httpx.Response(200, json={"id": 3, "title": "Show", "seasons": [{"seasonNumber": 1, "monitored": False}]}))
    respx.get(f"{api}/episode").mock(return_value=httpx.Response(200, json=[]))
    saved = respx.put(f"{api}/series/3").mock(return_value=httpx.Response(202, json={}))
    r = authed.post(f"/api/apps/{iid}/library/3/manage", json={"profile_id": 2, "seasons": {"1": True}, "label": "Show"})
    assert r.status_code == 200 and r.json() == {"ok": True, "warning": None} and saved.called
    with SessionLocal() as db:
        row = db.query(AuditLog).filter(AuditLog.action == "library.manage").one()
        assert row.details == {"item": 3, "target": "Show", "profile": "UHD", "seasons": {"1": True}}
    assert authed.post(f"/api/apps/{iid}/library/3/manage", json={}).status_code == 400


def test_unsupported_operation_404(authed):
    iid = add(authed, type="plex", name="Plex", port=32400, credentials={"token": "t"})
    assert authed.get(f"/api/apps/{iid}/queue").status_code == 404


def test_disabled_integration_409(authed):
    iid = add(authed, enabled=False)
    assert authed.get(f"/api/apps/{iid}/queue").status_code == 409


@respx.mock
def test_upstream_error_502_and_unknown_action_400(authed):
    iid = add(authed)
    respx.get("http://10.0.0.5:8989/api/v3/queue").mock(return_value=httpx.Response(401))
    r = authed.get(f"/api/apps/{iid}/queue")
    assert r.status_code == 502 and r.json()["detail"]["kind"] == "auth"
    assert authed.post(f"/api/apps/{iid}/actions", json={"action": "nuke_it"}).status_code == 400
    assert authed.post(f"/api/apps/{iid}/actions", json={"action": "../x"}).status_code == 422


@respx.mock
def test_mediacover_proxy_allowlist(authed):
    iid = add(authed)
    assert authed.get(f"/api/integrations/{iid}/image", params={"path": "/api/v3/system/status"}).status_code == 404
    # /MediaCover/... redirects to /login when Sonarr uses Forms auth; ArrHub must use the API route with the key
    login = respx.get("http://10.0.0.5:8989/MediaCover/7/poster-250.jpg").mock(
        return_value=httpx.Response(302, headers={"location": "/login"}))
    api = respx.get("http://10.0.0.5:8989/api/v3/mediacover/7/poster-250.jpg").mock(
        return_value=httpx.Response(200, content=b"\xff\xd8jpeg", headers={"content-type": "image/jpeg"}))
    r = authed.get(f"/api/integrations/{iid}/image", params={"path": "/MediaCover/7/poster-250.jpg"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert api.called and not login.called
    assert api.calls.last.request.headers.get("x-api-key")


def test_manual_import_guards(authed):
    ro = add(authed, name="RO", options={"read_only": True})
    body = {"files": [{"path": "/a.mkv", "media_id": 1, "episode_ids": [1], "quality": {"quality": {"id": 1}}}], "import_mode": "move"}
    assert authed.post(f"/api/apps/{ro}/manual-import", json=body).status_code == 403
    rw = add(authed, name="RW")
    r = authed.post(f"/api/apps/{rw}/manual-import", json=body)
    assert r.status_code == 400 and "Scan the folder again" in r.json()["detail"]["message"]
    assert authed.post(f"/api/apps/{rw}/manual-import", json={**body, "import_mode": "hardlink"}).status_code == 422
    plex = add(authed, type="plex", name="Plex", port=32400, credentials={"token": "t"})
    assert authed.get(f"/api/apps/{plex}/manual-import", params={"folder": "/x"}).status_code == 404


@respx.mock
def test_downloads_owner_mapping_from_arr_settings(authed):
    son = add(authed)
    qbit = add(authed, type="qbittorrent", name="qBit", host="10.0.0.9", port=8080, credentials={})
    respx.get("http://10.0.0.5:8989/api/v3/downloadclient").mock(return_value=httpx.Response(200, json=[
        {"name": "qBittorrent", "implementation": "QBittorrent", "enable": True,
         "fields": [{"name": "host", "value": "10.0.0.9"}, {"name": "port", "value": 8080}, {"name": "tvCategory", "value": "tv-sonarr"}]}]))
    Q = "http://10.0.0.9:8080/api/v2"
    respx.get(f"{Q}/transfer/info").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
    respx.get(f"{Q}/torrents/categories").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{Q}/torrents/info").mock(return_value=httpx.Response(200, json=[
        {"hash": "c" * 40, "name": "a", "state": "downloading", "category": "tv-sonarr"},
        {"hash": "d" * 40, "name": "b", "state": "downloading", "category": "movies"},
        {"hash": "e" * 40, "name": "c", "state": "downloading", "category": ""}]))
    items = authed.get(f"/api/apps/{qbit}/downloads").json()["items"]
    assert items[0]["owner"] == {"integration_id": son, "name": "Sonarr", "type": "sonarr"}
    assert items[1]["owner"] is None and items[2]["owner"] is None  # no Radarr configured


def test_download_writes_read_only(authed):
    qbit = add(authed, type="qbittorrent", name="qBit", port=8080, credentials={}, options={"read_only": True})
    assert authed.post(f"/api/apps/{qbit}/downloads/action", json={"action": "pause", "ids": ["a" * 40]}).status_code == 403
    assert authed.post(f"/api/apps/{qbit}/client", json={"action": "toggle_alt_speed"}).status_code == 403


@respx.mock
def test_prowlarr_apps_linked_to_integrations_and_guards(authed):
    son = add(authed)  # Sonarr at 10.0.0.5:8989
    pr = add(authed, type="prowlarr", name="Prowlarr", host="10.0.0.7", port=9696, options={"read_only": True})
    P = "http://10.0.0.7:9696/api/v1"
    respx.get(f"{P}/applications").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "name": "Sonarr", "fields": [{"name": "baseUrl", "value": "http://10.0.0.5:8989"}]},
        {"id": 2, "name": "Lidarr", "fields": [{"name": "baseUrl", "value": "http://10.0.0.9:8686"}]}]))
    respx.get(f"{P}/health").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{P}/command").mock(return_value=httpx.Response(200, json=[]))
    items = authed.get(f"/api/apps/{pr}/applications").json()["items"]
    assert items[0]["integration"] == {"id": son, "name": "Sonarr", "type": "sonarr"} and items[1]["integration"] is None
    # read-only: enabling is blocked, testing (diagnostic) is allowed
    assert authed.post(f"/api/apps/{pr}/indexers/enable", json={"ids": [1], "enabled": False}).status_code == 403
    respx.post(f"{P}/indexer/testall").mock(return_value=httpx.Response(200, json=[]))
    assert authed.post(f"/api/apps/{pr}/indexers/test", json={}).status_code == 200


def test_session_actions_need_feature_toggle(authed):
    jf = add(authed, type="jellyfin", name="JF", host="10.0.0.9", port=8096)
    r = authed.post(f"/api/apps/{jf}/sessions/abc/action", json={"action": "stop"})
    assert r.status_code == 403 and "Allow stopping playback" in r.json()["detail"]
    ro = add(authed, type="jellyfin", name="JF RO", host="10.0.0.9", port=8096, options={"allow_stop_playback": True, "read_only": True})
    assert authed.post(f"/api/apps/{ro}/sessions/abc/action", json={"action": "stop"}).status_code == 403


@respx.mock
def test_session_action_allowed_when_enabled_and_audited(authed):
    jf = add(authed, type="jellyfin", name="JF", host="10.0.0.9", port=8096, options={"allow_stop_playback": True})
    respx.post("http://10.0.0.9:8096/Sessions/abc/Playing/Stop").mock(return_value=httpx.Response(204))
    assert authed.post(f"/api/apps/{jf}/sessions/abc/action", json={"action": "stop", "label": "Sara · The Bear"}).status_code == 200
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "session.stop").count() == 1


@respx.mock
def test_now_playing_merges_servers_and_isolates_failures(authed):
    add(authed, type="jellyfin", name="JF", host="10.0.0.9", port=8096)
    add(authed, type="plex", name="Plex", host="10.0.0.10", port=32400, credentials={"token": "t"})
    respx.get("http://10.0.0.9:8096/Sessions").mock(return_value=httpx.Response(200, json=[
        {"Id": "a", "UserName": "Sara", "NowPlayingItem": {"Name": "Dune", "Type": "Movie"}, "PlayState": {"PlayMethod": "DirectPlay"}}]))
    respx.get("http://10.0.0.10:32400/status/sessions").mock(return_value=httpx.Response(401))
    d = authed.get("/api/now-playing").json()
    assert [s["name"] for s in d["servers"]] == ["JF", "Plex"]
    assert d["servers"][1]["error"] and d["servers"][0]["count"] == 1
    assert d["streams"][0]["title"] == "Dune" and d["streams"][0]["server"]["name"] == "JF" and d["streams"][0]["server"]["can_stop"] is False


@respx.mock
def test_seerr_poster_proxy_allowlist(authed, monkeypatch):
    se = add(authed, type="seerr", name="Seerr", host="10.0.0.8", port=5055)
    assert authed.get(f"/api/integrations/{se}/image", params={"path": "/api/v1/settings/main"}).status_code == 404
    respx.get("https://image.tmdb.org/t/p/w300/abc.jpg").mock(return_value=httpx.Response(200, content=b"\\x89PNG", headers={"content-type": "image/png"}))
    r = authed.get(f"/api/integrations/{se}/image", params={"path": "/t/p/w300/abc.jpg"})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


@respx.mock
def test_install_update_blocked_when_read_only(authed):
    ro = add(authed, type="prowlarr", name="Prowlarr RO", host="10.0.0.7", port=9696, options={"read_only": True})
    assert authed.post(f"/api/apps/{ro}/update/install").status_code == 403
    pr = add(authed, type="prowlarr", name="Prowlarr", host="10.0.0.7", port=9696)
    P = "http://10.0.0.7:9696/api/v1"
    respx.get(f"{P}/system/status").mock(return_value=httpx.Response(200, json={"version": "2.7.0", "isDocker": False, "packageUpdateMechanism": "builtIn"}))
    respx.get(f"{P}/update").mock(return_value=httpx.Response(200, json=[{"version": "3.1.0", "installable": True, "installed": False}]))
    respx.post(f"{P}/command").mock(return_value=httpx.Response(201, json={"id": 4, "name": "ApplicationUpdate", "status": "queued"}))
    r = authed.post(f"/api/apps/{pr}/update/install")
    assert r.status_code == 200 and r.json()["to_version"] == "3.1.0"
