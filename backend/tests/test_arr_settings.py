"""Stage 12: Sonarr/Radarr settings editing through ArrHub."""
import json

import respx

R = "http://10.0.0.31:7878/api/v3"

MM = {"id": 1, "recycleBin": "", "recycleBinCleanupDays": 7, "downloadPropersAndRepacks": "preferAndUpgrade",
      "deleteEmptyFolders": False, "fileDate": "none", "minimumFreeSpaceWhenImporting": 100, "copyUsingHardlinks": True,
      "extraFileExtensions": "srt"}
QBIT = {"id": 3, "name": "qBit", "enable": True, "protocol": "torrent", "priority": 1, "removeCompletedDownloads": True,
        "removeFailedDownloads": True, "implementation": "QBittorrent", "implementationName": "qBittorrent",
        "configContract": "QBittorrentSettings", "tags": [],
        "fields": [{"order": 0, "name": "host", "label": "Host", "value": "10.0.0.5", "type": "textbox"},
                   {"order": 1, "name": "port", "label": "Port", "value": 8080, "type": "number"},
                   {"order": 2, "name": "username", "label": "Username", "value": "admin", "type": "textbox", "privacy": "userName"},
                   {"order": 3, "name": "password", "label": "Password", "value": "hunter2", "type": "password", "privacy": "password"},
                   {"order": 4, "name": "movieCategory", "label": "Category", "value": "radarr", "type": "textbox"}]}
PROFILE = {"id": 4, "name": "HD", "upgradeAllowed": True, "cutoff": 1001, "minFormatScore": 0, "cutoffFormatScore": 0,
           "minUpgradeFormatScore": 1,
           "items": [{"quality": {"id": 1, "name": "SDTV"}, "items": [], "allowed": False},
                     {"id": 1001, "name": "WEB 1080p", "allowed": True, "items": [
                         {"quality": {"id": 3, "name": "WEBDL-1080p"}, "items": [], "allowed": True},
                         {"quality": {"id": 15, "name": "WEBRip-1080p"}, "items": [], "allowed": True}]},
                     {"quality": {"id": 7, "name": "Bluray-1080p"}, "items": [], "allowed": True}],
           "formatItems": [{"format": 11, "name": "x265", "score": 0}, {"format": 12, "name": "DV", "score": 0}]}


def radarr(c, **kw):
    r = c.post("/api/integrations", json={"type": "radarr", "name": "Radarr", "host": "10.0.0.31", "port": 7878,
                                          "credentials": {"api_key": "k"}, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def audits(c, prefix):
    return [a for a in c.get("/api/audit").json() if a["action"].startswith(prefix)]


def test_media_management_and_naming(authed):
    c = authed
    rid = radarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/config/mediamanagement").respond(json=MM)
        put = m.put(f"{R}/config/mediamanagement/1").respond(202, json=MM)
        d = c.get(f"/api/apps/{rid}/settings/config/mediamanagement").json()
        f = {x["key"]: x for x in d["fields"]}
        assert f["downloadPropersAndRepacks"]["type"] == "select" and f["deleteEmptyFolders"]["type"] == "bool"
        assert f["fileDate"]["options"][1]["label"] == "In cinemas date" and "id" not in f
        r = c.put(f"/api/apps/{rid}/settings/config/mediamanagement", json={"changes": {"deleteEmptyFolders": True, "recycleBinCleanupDays": 7}})
        assert r.status_code == 200 and r.json()["changed"] == [{"field": "Delete empty folders", "from": False, "to": True}]
        sent = json.loads(put.calls.last.request.content)
        assert sent["deleteEmptyFolders"] is True and sent["copyUsingHardlinks"] is True  # rest of the config preserved
        # wrong types and unknown keys are refused before anything is sent
        assert c.put(f"/api/apps/{rid}/settings/config/mediamanagement", json={"changes": {"deleteEmptyFolders": "yes"}}).status_code == 400
        assert c.put(f"/api/apps/{rid}/settings/config/mediamanagement", json={"changes": {"bogus": 1}}).status_code == 400
        assert c.put(f"/api/apps/{rid}/settings/config/mediamanagement", json={"changes": {"fileDate": "tomorrow"}}).status_code == 400
        assert put.call_count == 1
        # Servarr validation errors come back readable
        m.put(f"{R}/config/mediamanagement/1").respond(400, json=[{"propertyName": "RecycleBin", "errorMessage": "Path does not exist"}])
        r = c.put(f"/api/apps/{rid}/settings/config/mediamanagement", json={"changes": {"recycleBin": "/nope"}})
        assert r.status_code == 422 and "Path does not exist" in r.json()["detail"]["message"]
    a = audits(c, "settings.mediamanagement")
    assert len(a) == 1 and a[0]["details"]["changes"][0]["to"] is True


def test_providers_hide_secrets_and_keep_them(authed):
    c = authed
    rid = radarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/downloadclient").respond(json=[QBIT])
        m.get(f"{R}/tag").respond(json=[{"id": 1, "label": "4k"}])
        m.get(f"{R}/downloadclient/3").respond(json=QBIT)
        put = m.put(f"{R}/downloadclient/3").respond(202, json=QBIT)
        test = m.post(f"{R}/downloadclient/test").respond(400, json=[{"propertyName": "Host", "errorMessage": "Unable to connect to qBittorrent"}])
        d = c.get(f"/api/apps/{rid}/settings/providers/downloadclient").json()
        assert "hunter2" not in json.dumps(d)
        pw = next(f for f in d["items"][0]["fields"] if f["name"] == "password")
        assert pw["secret"] and pw["value"] == "__arrhub_unchanged__"
        props = {p["key"] for p in d["items"][0]["props"]}
        assert {"enable", "priority", "removeCompletedDownloads"} <= props and "implementation" not in props
        # edit a field + a prop; the password placeholder keeps the stored password
        r = c.put(f"/api/apps/{rid}/settings/providers/downloadclient/3",
                  json={"props": {"priority": 5}, "fields": {"port": 8090, "password": "__arrhub_unchanged__"}, "tags": [1]})
        assert r.status_code == 200, r.text
        sent = json.loads(put.calls.last.request.content)
        f = {x["name"]: x["value"] for x in sent["fields"]}
        assert f["password"] == "hunter2" and f["port"] == 8090 and sent["priority"] == 5 and sent["tags"] == [1]
        # a new password is sent, but never recorded in the audit log
        c.put(f"/api/apps/{rid}/settings/providers/downloadclient/3", json={"fields": {"password": "s3cret!"}})
        assert json.loads(put.calls.last.request.content)["fields"][3]["value"] == "s3cret!"
        assert "s3cret" not in json.dumps(c.get("/api/audit").json()) and "hunter2" not in json.dumps(c.get("/api/audit").json())
        # test reports the app's reason, doesn't raise
        t = c.post(f"/api/apps/{rid}/settings/providers/downloadclient/3/test", json={"fields": {"host": "10.0.0.9"}}).json()
        assert t == {"ok": False, "message": "Host: Unable to connect to qBittorrent"} and test.called
        # can't touch structural keys
        assert c.put(f"/api/apps/{rid}/settings/providers/downloadclient/3", json={"props": {"implementation": "X"}}).status_code == 400
        # create from schema
        m.get(f"{R}/downloadclient/schema").respond(json=[{**QBIT, "id": 0, "name": None}])
        post = m.post(f"{R}/downloadclient").respond(201, json={**QBIT, "id": 9, "name": "qBit 2"})
        r = c.post(f"/api/apps/{rid}/settings/providers/downloadclient",
                   json={"implementation": "QBittorrent", "name": "qBit 2", "fields": {"host": "10.0.0.6", "password": "pw"}})
        assert r.status_code == 200 and r.json()["id"] == 9
        body = json.loads(post.calls.last.request.content)
        assert body["name"] == "qBit 2" and "id" not in body
        m.delete(f"{R}/downloadclient/3").respond(200)
        assert c.delete(f"/api/apps/{rid}/settings/providers/downloadclient/3").json() == {"name": "qBit"}
    acts = [a["action"] for a in audits(c, "settings.downloadclient")]
    assert acts.count("settings.downloadclient_edit") == 2 and "settings.downloadclient_add" in acts and "settings.downloadclient_delete" in acts


def test_quality_profile_and_scores(authed):
    c = authed
    rid = radarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/qualityprofile").respond(json=[PROFILE])
        m.get(f"{R}/customformat").respond(json=[{"id": 11, "name": "x265"}, {"id": 12, "name": "DV"}])
        m.get(f"{R}/qualityprofile/4").respond(json=PROFILE)
        put = m.put(f"{R}/qualityprofile/4").respond(202, json=PROFILE)
        d = c.get(f"/api/apps/{rid}/settings/profiles").json()
        p = d["profiles"][0]
        assert [i["name"] for i in p["items"]] == ["Bluray-1080p", "WEB 1080p", "SDTV"]  # best first
        assert p["items"][1]["qualities"] == ["WEBRip-1080p", "WEBDL-1080p"] and p["trash_managed"] is False
        r = c.put(f"/api/apps/{rid}/settings/profiles/4", json={"scores": {"11": -10000}, "allowed": {"q1": True}, "min_format_score": 10})
        assert r.status_code == 200, r.text
        ch = {x["field"]: x for x in r.json()["changed"]}
        assert ch["Score: x265"]["to"] == -10000 and ch["Quality SDTV"]["to"] == "Allowed" and ch["Minimum custom format score"]["to"] == 10
        sent = json.loads(put.calls.last.request.content)
        assert sent["formatItems"][0]["score"] == -10000 and sent["items"][0]["allowed"] is True
        # cutoff must be allowed; at least one quality allowed
        assert c.put(f"/api/apps/{rid}/settings/profiles/4", json={"allowed": {"g1001": False}}).status_code == 400
        assert c.put(f"/api/apps/{rid}/settings/profiles/4", json={"scores": {"99": 5}}).status_code == 400


def test_read_only_and_wrong_app(authed):
    c = authed
    rid = radarr(c, options={"read_only": True})
    assert c.put(f"/api/apps/{rid}/settings/config/naming", json={"changes": {"renameMovies": True}}).status_code == 403
    assert c.delete(f"/api/apps/{rid}/settings/providers/indexer/1").status_code == 403
    q = c.post("/api/integrations", json={"type": "qbittorrent", "name": "q", "host": "10.0.0.5", "port": 8080,
                                         "credentials": {"username": "a", "password": "b"}}).json()["id"]
    assert c.get(f"/api/apps/{q}/settings/config/naming").status_code == 400  # qBittorrent has settings, but no "naming" page
    assert c.get(f"/api/apps/{q}/settings/providers/indexer").status_code == 404  # the Servarr-only editors stay Servarr-only
    assert c.get(f"/api/apps/{rid}/settings/config/bogus").status_code == 400  # unknown areas are refused
    assert c.get(f"/api/apps/{rid}/settings/providers/applications").status_code == 400  # Prowlarr-only list
