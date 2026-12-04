"""Every settings area of Sonarr, Radarr and Prowlarr through ArrHub: general/UI, lists, quality sizes, custom formats."""
import json

import respx

from test_arr_settings import QBIT, R, audits, radarr

P = "http://10.0.0.40:9696/api/v1"
S = "http://10.0.0.30:8989/api/v3"

HOST = {"id": 1, "bindAddress": "*", "port": 9696, "urlBase": "", "instanceName": "Prowlarr", "applicationUrl": "",
        "authenticationMethod": "forms", "authenticationRequired": "enabled", "username": "admin", "password": "hunter2",
        "apiKey": "THE-KEY", "proxyEnabled": False, "proxyType": "http", "proxyPassword": "", "logLevel": "info",
        "branch": "master", "backupInterval": 7, "certificateValidation": "enabled"}
UI = {"id": 1, "firstDayOfWeek": 0, "theme": "auto", "uiLanguage": 1, "showRelativeDates": True}
APP = {"id": 2, "name": "Sonarr", "syncLevel": "fullSync", "appProfileId": 1, "implementation": "Sonarr", "implementationName": "Sonarr",
       "configContract": "SonarrSettings", "tags": [],
       "fields": [{"name": "prowlarrUrl", "label": "Prowlarr server", "value": "http://10.0.0.40:9696", "type": "textbox"},
                  {"name": "baseUrl", "label": "Sonarr server", "value": "http://10.0.0.30:8989", "type": "textbox"},
                  {"name": "apiKey", "label": "API key", "value": "sonarr-key", "type": "textbox", "privacy": "apiKey"}]}
DEF_1337 = {"id": 0, "name": "1337x", "implementation": "Cardigann", "implementationName": "Cardigann", "definitionName": "1337x",
            "configContract": "CardigannSettings", "protocol": "torrent", "privacy": "public", "description": "1337X is a public torrent site",
            "enable": False, "redirect": False, "appProfileId": 0, "priority": 25, "downloadClientId": 0, "added": "0001-01-01T00:00:00Z",
            "indexerUrls": ["https://1337x.to/"], "tags": [],
            "fields": [{"name": "definitionFile", "value": "1337x", "type": "textbox", "hidden": "hidden"},
                       {"name": "baseUrl", "label": "Base URL", "type": "select", "value": None,
                        "selectOptions": [{"value": "https://1337x.to/", "name": "https://1337x.to/"}]}]}
DEF_ABC = {**DEF_1337, "name": "ABC", "definitionName": "abc", "description": "Another one"}


def prowlarr(c, **kw):
    r = c.post("/api/integrations", json={"type": "prowlarr", "name": "Prowlarr", "host": "10.0.0.40", "port": 9696,
                                          "credentials": {"api_key": "k"}, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def sonarr(c):
    r = c.post("/api/integrations", json={"type": "sonarr", "name": "Sonarr", "host": "10.0.0.30", "port": 8989, "credentials": {"api_key": "k"}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_prowlarr_general_hides_api_key_and_masks_passwords(authed):
    c = authed
    pid = prowlarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{P}/config/host").respond(json=HOST)
        m.get(f"{P}/language").respond(json=[{"id": 1, "name": "English"}, {"id": 2, "name": "French"}])
        put = m.put(f"{P}/config/host/1").respond(202, json=HOST)
        d = c.get(f"/api/apps/{pid}/settings/config/host").json()
        assert "THE-KEY" not in json.dumps(d) and "hunter2" not in json.dumps(d)
        f = {x["key"]: x for x in d["fields"]}
        assert "apiKey" not in f and f["password"]["type"] == "secret" and f["password"]["value"] == "__arrhub_unchanged__"
        assert f["port"]["risky"] and f["port"]["restart"] and f["port"]["group"] == "Host" and f["proxyType"]["group"] == "Proxy"
        assert f["authenticationMethod"]["type"] == "select" and f["logLevel"]["options"][0] == {"value": "info", "label": "Info"}
        # unchanged password placeholder keeps the stored one; a port change says a restart is needed
        r = c.put(f"/api/apps/{pid}/settings/config/host", json={"changes": {"password": "__arrhub_unchanged__", "port": 9697, "branch": "develop"}})
        assert r.status_code == 200 and r.json()["restart"] is True
        sent = json.loads(put.calls.last.request.content)
        assert sent["password"] == "hunter2" and sent["port"] == 9697 and sent["apiKey"] == "THE-KEY"
        # the API key can't be changed from ArrHub; secret changes are audited without values
        assert c.put(f"/api/apps/{pid}/settings/config/host", json={"changes": {"apiKey": "x"}}).status_code == 400
        c.put(f"/api/apps/{pid}/settings/config/host", json={"changes": {"password": "n3w-pass"}})
        assert json.loads(put.calls.last.request.content)["password"] == "n3w-pass"
        assert c.put(f"/api/apps/{pid}/settings/config/host", json={"changes": {"proxyType": "carrier-pigeon"}}).status_code == 400
        # UI: language choices come from the app
        m.get(f"{P}/config/ui").respond(json=UI)
        u = {x["key"]: x for x in c.get(f"/api/apps/{pid}/settings/config/ui").json()["fields"]}
        assert u["uiLanguage"]["options"][1] == {"value": 2, "label": "French"} and u["firstDayOfWeek"]["options"][1]["label"] == "Monday"
        # restart
        rs = m.post(f"{P}/system/restart").respond(200)
        assert c.post(f"/api/apps/{pid}/settings/restart").json() == {"restarting": True} and rs.called
    assert "n3w-pass" not in json.dumps(c.get("/api/audit").json())
    assert audits(c, "settings.restart")


def test_prowlarr_apps_and_indexers(authed):
    c = authed
    pid = prowlarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{P}/applications").respond(json=[APP])
        m.get(f"{P}/tag").respond(json=[])
        m.get(f"{P}/appprofile").respond(json=[{"id": 1, "name": "Standard"}, {"id": 2, "name": "Interactive only"}])
        m.get(f"{P}/applications/2").respond(json=APP)
        put = m.put(f"{P}/applications/2").respond(202, json=APP)
        d = c.get(f"/api/apps/{pid}/settings/providers/applications").json()
        props = {p["key"]: p for p in d["items"][0]["props"]}
        assert props["syncLevel"]["type"] == "select" and props["appProfileId"]["options"][1]["label"] == "Interactive only"
        assert "sonarr-key" not in json.dumps(d)
        r = c.put(f"/api/apps/{pid}/settings/providers/applications/2", json={"props": {"syncLevel": "addOnly", "appProfileId": 2}})
        assert r.status_code == 200, r.text
        sent = json.loads(put.calls.last.request.content)
        assert sent["syncLevel"] == "addOnly" and sent["appProfileId"] == 2 and sent["fields"][2]["value"] == "sonarr-key"
        assert c.put(f"/api/apps/{pid}/settings/providers/applications/2", json={"props": {"syncLevel": "sometimes"}}).status_code == 400

        # indexers: light type list, then the full form for one definition (Cardigann definitions share an implementation)
        m.get(f"{P}/indexer/schema").respond(json=[DEF_ABC, DEF_1337])
        m.get(f"{P}/downloadclient").respond(json=[{"id": 5, "name": "qBit"}])
        types = c.get(f"/api/apps/{pid}/settings/providers/indexer/schema").json()
        assert [t["label"] for t in types] == ["1337x", "ABC"] and types[0]["template"] == "1337x" and "fields" not in types[0]
        t = c.get(f"/api/apps/{pid}/settings/providers/indexer/schema/template", params={"key": "1337x"}).json()
        assert t["name"] == "1337x" and t["id"] is None and t["privacy"] == "public"
        props = {p["key"]: p for p in t["props"]}
        assert "added" not in props and "definitionName" not in props and props["downloadClientId"]["options"][0]["label"] == "Any download client"
        post = m.post(f"{P}/indexer").respond(201, json={**DEF_1337, "id": 12})
        r = c.post(f"/api/apps/{pid}/settings/providers/indexer",
                   json={"template": "1337x", "name": "1337x", "props": {"enable": True, "appProfileId": 1},
                         "fields": {"baseUrl": "https://1337x.to/"}})
        assert r.status_code == 200, r.text
        body = json.loads(post.calls.last.request.content)
        assert body["definitionName"] == "1337x" and body["enable"] is True and body["appProfileId"] == 1
        assert {f["name"]: f["value"] for f in body["fields"]}["baseUrl"] == "https://1337x.to/"
    assert "settings.indexer_add" in [a["action"] for a in audits(c, "settings.indexer")]


def test_sync_profiles_and_tags(authed):
    c = authed
    pid = prowlarr(c)
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{P}/appprofile").respond(json=[{"id": 1, "name": "Standard", "enableRss": True, "enableInteractiveSearch": True,
                                                 "enableAutomaticSearch": True, "minimumSeeders": 1}])
        m.get(f"{P}/tag").respond(json=[{"id": 1, "label": "flaresolverr"}, {"id": 2, "label": "old"}])
        post = m.post(f"{P}/appprofile").respond(201, json={"id": 2})
        d = c.get(f"/api/apps/{pid}/settings/resources/appprofile").json()
        assert d["items"][0]["title"] == "Standard" and [f["key"] for f in d["fields"]][0] == "name"
        r = c.post(f"/api/apps/{pid}/settings/resources/appprofile", json={"values": {"name": "Interactive", "enableRss": False,
                                                                                    "enableAutomaticSearch": False, "minimumSeeders": 3}})
        assert r.status_code == 200 and r.json()["created"]
        body = json.loads(post.calls.last.request.content)
        assert body == {"name": "Interactive", "enableRss": False, "enableInteractiveSearch": True, "enableAutomaticSearch": False, "minimumSeeders": 3}
        assert c.post(f"/api/apps/{pid}/settings/resources/appprofile", json={"values": {"minimumSeeders": "lots"}}).status_code == 400
        assert c.post(f"/api/apps/{pid}/settings/resources/appprofile", json={"values": {"enableRss": True}}).status_code == 400  # name required
        # tags: usage from /tag/detail, an in-use tag can't be removed
        m.get(f"{P}/tag/detail").respond(json=[{"id": 1, "label": "flaresolverr", "indexerIds": [3, 4], "indexerProxyIds": [1]},
                                               {"id": 2, "label": "old", "indexerIds": []}])
        tags = c.get(f"/api/apps/{pid}/settings/resources/tag").json()["items"]
        assert tags[0]["subtitle"] == "Used by 2 indexers, 1 indexer proxy" and tags[0]["in_use"] and not tags[1]["in_use"]
        m.get(f"{P}/tag/1").respond(json={"id": 1, "label": "flaresolverr"})
        m.get(f"{P}/tag/detail/1").respond(json={"id": 1, "indexerIds": [3]})
        d1 = m.delete(f"{P}/tag/1").respond(200)
        r = c.delete(f"/api/apps/{pid}/settings/resources/tag/1")
        assert r.status_code == 400 and "still in use" in r.json()["detail"]["message"] and not d1.called
        m.get(f"{P}/tag/2").respond(json={"id": 2, "label": "old"})
        m.get(f"{P}/tag/detail/2").respond(json={"id": 2, "indexerIds": []})
        m.delete(f"{P}/tag/2").respond(200)
        assert c.delete(f"/api/apps/{pid}/settings/resources/tag/2").json() == {"name": "old"}
        # Sonarr-only lists aren't offered by Prowlarr
        assert c.get(f"/api/apps/{pid}/settings/resources/releaseprofile").status_code == 400
        assert c.get(f"/api/apps/{pid}/settings/rootfolders").status_code == 400


def test_delay_and_release_profiles(authed):
    c = authed
    sid = sonarr(c)
    default = {"id": 1, "enableUsenet": True, "enableTorrent": True, "preferredProtocol": "usenet", "usenetDelay": 0, "torrentDelay": 0,
               "bypassIfHighestQuality": True, "bypassIfAboveCustomFormatScore": False, "minimumCustomFormatScore": 0, "order": 2147483647, "tags": []}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{S}/delayprofile").respond(json=[default])
        m.get(f"{S}/tag").respond(json=[{"id": 3, "label": "anime"}])
        m.get(f"{S}/delayprofile/1").respond(json=default)
        put = m.put(f"{S}/delayprofile/1").respond(202, json=default)
        d = c.get(f"/api/apps/{sid}/settings/resources/delayprofile").json()
        assert d["items"][0]["protected"] and d["items"][0]["title"].startswith("Default")
        r = c.put(f"/api/apps/{sid}/settings/resources/delayprofile/1", json={"values": {"torrentDelay": 60, "preferredProtocol": "torrent"}})
        assert r.status_code == 200 and len(r.json()["changed"]) == 2
        assert json.loads(put.calls.last.request.content)["torrentDelay"] == 60
        assert c.put(f"/api/apps/{sid}/settings/resources/delayprofile/1", json={"values": {"tags": [3]}}).status_code == 400
        assert c.put(f"/api/apps/{sid}/settings/resources/delayprofile/1", json={"values": {"preferredProtocol": "carrier"}}).status_code == 400
        assert c.delete(f"/api/apps/{sid}/settings/resources/delayprofile/1").status_code == 400
        # a new profile needs a tag and goes after the existing ones
        post = m.post(f"{S}/delayprofile").respond(201, json={"id": 2})
        assert c.post(f"/api/apps/{sid}/settings/resources/delayprofile", json={"values": {"usenetDelay": 30}}).status_code == 400
        assert c.post(f"/api/apps/{sid}/settings/resources/delayprofile", json={"values": {"usenetDelay": 30, "tags": [3]}}).status_code == 200
        body = json.loads(post.calls.last.request.content)
        assert body["tags"] == [3] and body["order"] == 2147483648 and body["usenetDelay"] == 30
        # release profiles: terms are lists, the indexer is a choice
        rp = {"id": 4, "name": "No x265", "enabled": True, "required": [], "ignored": ["x265"], "indexerId": 0, "tags": []}
        m.get(f"{S}/releaseprofile").respond(json=[rp])
        m.get(f"{S}/indexer").respond(json=[{"id": 9, "name": "NZBgeek"}])
        m.get(f"{S}/releaseprofile/4").respond(json=rp)
        rput = m.put(f"{S}/releaseprofile/4").respond(202, json=rp)
        d = c.get(f"/api/apps/{sid}/settings/resources/releaseprofile").json()
        f = {x["key"]: x for x in d["fields"]}
        assert f["indexerId"]["options"] == [{"value": 0, "label": "Any indexer"}, {"value": 9, "label": "NZBgeek"}]
        assert d["items"][0]["subtitle"] == "must not contain x265"
        c.put(f"/api/apps/{sid}/settings/resources/releaseprofile/4", json={"values": {"ignored": ["x265", " HEVC "], "indexerId": 9}})
        sent = json.loads(rput.calls.last.request.content)
        assert sent["ignored"] == ["x265", "HEVC"] and sent["indexerId"] == 9


def test_quality_definitions(authed):
    c = authed
    rid = radarr(c)
    defs = [{"id": 2, "quality": {"id": 3, "name": "WEBDL-1080p"}, "title": "WEBDL-1080p", "weight": 10, "minSize": 5, "maxSize": 400, "preferredSize": 95},
            {"id": 1, "quality": {"id": 1, "name": "SDTV"}, "title": "SDTV", "weight": 2, "minSize": 0, "maxSize": 100, "preferredSize": 95}]
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/qualitydefinition").respond(json=defs)
        put = m.put(f"{R}/qualitydefinition/update").respond(202, json=defs)
        d = c.get(f"/api/apps/{rid}/settings/qualitydefinitions").json()
        assert [x["quality"] for x in d] == ["SDTV", "WEBDL-1080p"]
        r = c.put(f"/api/apps/{rid}/settings/qualitydefinitions", json={"changes": {"2": {"min": 10, "max": None}}})
        assert r.status_code == 200, r.text
        sent = json.loads(put.calls.last.request.content)
        assert len(sent) == 1 and sent[0]["minSize"] == 10 and sent[0]["maxSize"] is None
        bad = c.put(f"/api/apps/{rid}/settings/qualitydefinitions", json={"changes": {"1": {"min": 200}}})
        assert bad.status_code == 400 and "minimum" in bad.json()["detail"]["message"]
        # older apps without the bulk endpoint get one call per definition
        m.put(f"{R}/qualitydefinition/update").respond(404)
        one = m.put(f"{R}/qualitydefinition/1").respond(202, json=defs[1])
        assert c.put(f"/api/apps/{rid}/settings/qualitydefinitions", json={"changes": {"1": {"title": "SD"}}}).status_code == 200 and one.called
    assert audits(c, "settings.quality_definitions")


def test_custom_formats_and_profile_copy(authed):
    c = authed
    rid = radarr(c)
    schema = [{"name": "", "implementation": "ReleaseTitleSpecification", "implementationName": "Release Title", "negate": False, "required": False,
               "fields": [{"name": "value", "label": "Regular expression", "type": "textbox", "value": None}]},
              {"name": "", "implementation": "SizeSpecification", "implementationName": "Size", "negate": False, "required": False,
               "fields": [{"name": "min", "label": "Minimum size", "type": "number", "value": 0}, {"name": "max", "label": "Maximum size", "type": "number", "value": 0}]}]
    cf = {"id": 11, "name": "x265", "includeCustomFormatWhenRenaming": False,
          "specifications": [{"name": "x265", "implementation": "ReleaseTitleSpecification", "implementationName": "Release Title", "negate": False,
                              "required": False, "fields": [{"name": "value", "label": "Regular expression", "type": "textbox", "value": "[xh]\\.?265"}]}]}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/customformat").respond(json=[cf])
        m.get(f"{R}/customformat/schema").respond(json=schema)
        m.get(f"{R}/customformat/11").respond(json=cf)
        put = m.put(f"{R}/customformat/11").respond(202, json=cf)
        d = c.get(f"/api/apps/{rid}/settings/customformats").json()
        assert d["formats"][0]["specifications"][0]["fields"][0]["value"] == "[xh]\\.?265" and len(d["schema"]) == 2
        r = c.put(f"/api/apps/{rid}/settings/customformats/11", json={"include_when_renaming": True, "specifications": [
            {"name": "x265", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "[xh]\\.?265"}},
            {"name": "Big", "implementation": "SizeSpecification", "fields": {"min": 20}}]})
        assert r.status_code == 200, r.text
        fields = {x["field"] for x in r.json()["changed"]}
        assert {"Include in {Custom Formats} renaming", "Condition: Big", "Condition: x265"} <= fields
        sent = json.loads(put.calls.last.request.content)
        assert sent["includeCustomFormatWhenRenaming"] is True and sent["specifications"][0]["required"] is True
        assert {f["name"]: f["value"] for f in sent["specifications"][1]["fields"]} == {"min": 20, "max": 0}
        assert c.put(f"/api/apps/{rid}/settings/customformats/11", json={"specifications": []}).status_code == 400
        assert c.put(f"/api/apps/{rid}/settings/customformats/11", json={"specifications": [{"name": "a", "implementation": "Nope"}]}).status_code == 400
        post = m.post(f"{R}/customformat").respond(201, json={"id": 12, "name": "HDR"})
        r = c.post(f"/api/apps/{rid}/settings/customformats", json={"name": "HDR", "specifications": [
            {"name": "HDR", "implementation": "ReleaseTitleSpecification", "fields": {"value": "HDR"}}]})
        assert r.status_code == 200 and r.json()["id"] == 12 and json.loads(post.calls.last.request.content)["name"] == "HDR"
        # profiles: copy and delete
        prof = {"id": 4, "name": "HD", "upgradeAllowed": True, "cutoff": 7, "items": [{"quality": {"id": 7, "name": "Bluray-1080p"}, "items": [], "allowed": True}],
                "formatItems": []}
        m.get(f"{R}/qualityprofile/4").respond(json=prof)
        ppost = m.post(f"{R}/qualityprofile").respond(201, json={"id": 5, "name": "HD copy"})
        r = c.post(f"/api/apps/{rid}/settings/profiles", json={"name": "HD copy", "copy_from": 4})
        assert r.json()["id"] == 5
        body = json.loads(ppost.calls.last.request.content)
        assert "id" not in body and body["name"] == "HD copy" and body["cutoff"] == 7
        m.delete(f"{R}/qualityprofile/4").respond(400, json=[{"errorMessage": "Profile [HD] is in use by 3 movies"}])
        r = c.delete(f"/api/apps/{rid}/settings/profiles/4")
        assert r.status_code == 422 and "in use" in r.json()["detail"]["message"]
    acts = {a["action"] for a in audits(c, "settings.")}
    assert {"settings.custom_format_edit", "settings.custom_format_add", "settings.quality_profile_add"} <= acts


def test_metadata_providers_and_read_only(authed):
    c = authed
    rid = radarr(c, options={"read_only": True})
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/metadata").respond(json=[{**QBIT, "id": 1, "name": "Kodi (XBMC) / Emby", "implementation": "XbmcMetadata"}])
        m.get(f"{R}/tag").respond(json=[])
        assert c.get(f"/api/apps/{rid}/settings/providers/metadata").status_code == 200
    assert c.post(f"/api/apps/{rid}/settings/resources/tag", json={"values": {"label": "x"}}).status_code == 403
    assert c.put(f"/api/apps/{rid}/settings/qualitydefinitions", json={"changes": {"1": {"min": 1}}}).status_code == 403
    assert c.delete(f"/api/apps/{rid}/settings/customformats/1").status_code == 403
    assert c.post(f"/api/apps/{rid}/settings/restart").status_code == 403
