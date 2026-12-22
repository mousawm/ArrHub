"""Finding apps and wiring them together (D44)."""
import json

import httpx
import pytest
import respx

from app.services import wiring
from app.services.poller import poller

from test_crossapp import add

P = "http://10.0.0.3:9696/api/v1"
R = "http://10.0.0.5:7878/api/v3"
SE = "http://10.0.0.6:5055/api/v1"
MEDIA = {"id": 1, "copyUsingHardlinks": True}


@pytest.fixture(autouse=True)
def fresh():
    poller.memo.clear()


def ok(body):
    return httpx.Response(200, json=body)


def fields(**kw):
    return [{"name": k, "value": v, "type": "textbox"} for k, v in kw.items()]


def base(c, radarr_host="10.0.0.5", **radarr):
    ids = {"prowlarr": add(c, type="prowlarr", name="Prowlarr", host="10.0.0.3", port=9696, credentials={"api_key": "pk"}),
           "radarr": add(c, type="radarr", name="Radarr", host=radarr_host, port=7878, credentials={"api_key": "radarr-key"}, **radarr),
           "qbit": add(c, type="qbittorrent", name="qBit", host="10.0.0.7", port=8080, credentials={"username": "u", "password": "secret-pw"})}
    poller.cache.clear()
    respx.get(f"{P}/health").mock(return_value=ok([]))
    respx.get(f"{P}/command").mock(return_value=ok([]))
    return ids


def links(c):
    poller.memo.clear()
    r = c.get("/api/connect")
    assert r.status_code == 200, r.text
    assert "radarr-key" not in r.text and "secret-pw" not in r.text
    return {x["id"]: x for x in r.json()["links"]}


@respx.mock
def test_missing_links_are_found_and_fixed(authed):
    i = base(authed)
    apps, clients = [], []
    respx.get(f"{P}/applications").mock(side_effect=lambda r: ok(apps))
    respx.get(f"{P}/applications/schema").mock(return_value=ok([{"implementation": "Radarr", "implementationName": "Radarr", "configContract": "RadarrSettings", "name": "", "syncLevel": "addOnly",
                                                                  "fields": fields(prowlarrUrl="http://localhost:9696", baseUrl="http://localhost:7878", apiKey="")}]))
    respx.get(f"{R}/downloadclient").mock(side_effect=lambda r: ok(clients))
    respx.get(f"{R}/downloadclient/schema").mock(return_value=ok([{"implementation": "QBittorrent", "implementationName": "qBittorrent", "configContract": "x", "name": "", "enable": False,
                                                                    "fields": fields(host="localhost", port=8080, useSsl=False, urlBase="", username="", password="", movieCategory="radarr")}]))
    respx.get(f"{R}/config/mediamanagement").mock(return_value=ok({**MEDIA, "copyUsingHardlinks": False}))
    put = respx.put(f"{R}/config/mediamanagement/1").mock(return_value=httpx.Response(202, json={}))

    def made(store):
        def go(r):
            store.append(json.loads(r.content))
            return httpx.Response(201, json={"id": 1, "name": "x"})
        return go
    respx.post(f"{P}/applications").mock(side_effect=made(apps))
    respx.post(f"{R}/downloadclient").mock(side_effect=made(clients))
    a, d, h = f"{i['prowlarr']}>{i['radarr']}:indexers", f"{i['radarr']}>{i['qbit']}:downloads", f"{i['radarr']}:hardlinks"
    before = links(authed)
    assert (before[a]["state"], before[d]["state"], before[h]["state"]) == ("missing", "missing", "off")
    assert before[a]["fix"] == "Add Radarr to Prowlarr"
    r = authed.post("/api/connect/fix", json={"ids": [a, d, h]})
    assert all(x["ok"] for x in r.json()["results"]), r.text
    f = {x["name"]: x["value"] for x in apps[0]["fields"]}
    assert f == {"prowlarrUrl": "http://10.0.0.3:9696", "baseUrl": "http://10.0.0.5:7878", "apiKey": "radarr-key"} and apps[0]["syncLevel"] == "fullSync"
    f = {x["name"]: x["value"] for x in clients[0]["fields"]}
    assert (f["host"], f["port"], f["username"], f["password"], f["movieCategory"], clients[0]["enable"]) == ("10.0.0.7", 8080, "u", "secret-pw", "radarr", True)
    assert json.loads(put.calls[0].request.content)["copyUsingHardlinks"] is True
    after = links(authed)
    assert after[a]["state"] == after[d]["state"] == "ok"
    # fixing again changes nothing
    assert authed.post("/api/connect/fix", json={"ids": [a]}).json()["results"][0]["message"] == "Already connected" and len(apps) == 1


@respx.mock
def test_docker_names_count_as_connected_and_localhost_cant_be_shared(authed):
    i = base(authed)
    respx.get(f"{P}/applications").mock(return_value=ok([{"id": 1, "name": "Radarr", "implementation": "Radarr", "syncLevel": "fullSync", "fields": fields(baseUrl="http://radarr:7878")}]))
    respx.get(f"{R}/downloadclient").mock(return_value=ok([]))
    respx.get(f"{R}/config/mediamanagement").mock(return_value=ok(MEDIA))
    assert links(authed)[f"{i['prowlarr']}>{i['radarr']}:indexers"]["state"] == "ok"
    # another machine's Radarr on the same port is not this Radarr
    respx.get(f"{P}/applications").mock(return_value=ok([{"id": 1, "name": "Radarr", "implementation": "Radarr", "fields": fields(baseUrl="http://10.0.0.99:7878")}]))
    assert links(authed)[f"{i['prowlarr']}>{i['radarr']}:indexers"]["state"] == "missing"


@respx.mock
def test_localhost_and_read_only_block_fixes(authed):
    base(authed, radarr_host="localhost")
    respx.get(f"{P}/applications").mock(return_value=ok([]))
    respx.get("http://localhost:7878/api/v3/downloadclient").mock(return_value=ok([]))
    respx.get("http://localhost:7878/api/v3/config/mediamanagement").mock(return_value=ok(MEDIA))
    link = next(x for x in links(authed).values() if x["kind"] == "indexers")
    assert link["fix"] is None and "localhost" in link["blocked"]
    r = authed.post("/api/connect/fix", json={"ids": [link["id"]]}).json()["results"][0]
    assert not r["ok"]


@respx.mock
def test_keys_known_by_seerr_are_reused_without_showing_them(authed):
    se = add(authed, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"})
    poller.cache.clear()
    respx.get(f"{SE}/settings/radarr").mock(return_value=ok([{"id": 0, "name": "R", "hostname": "10.0.0.5", "port": 7878, "apiKey": "radarr-key", "useSsl": False, "baseUrl": ""}]))
    respx.get(f"{SE}/settings/sonarr").mock(return_value=ok([]))
    r = authed.get("/api/connect")
    assert "radarr-key" not in r.text
    assert r.json()["learned"] == [{"type": "radarr", "name": "Radarr", "host": "10.0.0.5", "port": 7878, "https": False, "path": "", "username": "",
                                     "source": {"id": se, "name": "Seerr", "type": "seerr"}, "ready": True, "sure": True}]
    status = respx.get(f"{R}/system/status").mock(return_value=httpx.Response(401))
    body = {"type": "radarr", "host": "10.0.0.5", "port": 7878, "source_id": se}
    assert authed.post("/api/connect/adopt", json=body).status_code == 400
    status.mock(return_value=ok({"version": "5.1", "appName": "Radarr"}))
    r = authed.post("/api/connect/adopt", json=body)
    assert r.status_code == 200 and r.json()["name"] == "Radarr" and "radarr-key" not in r.text
    assert status.calls[-1].request.headers["x-api-key"] == "radarr-key"
    poller.cache.clear()
    assert authed.post("/api/connect/adopt", json={**body, "type": "sonarr"}).status_code == 400


def test_masked_keys_are_not_keys():
    assert wiring._usable_key("********") == "" and wiring._usable_key("abc") == "abc" and wiring._usable_key(None) == ""


@pytest.mark.parametrize("t", ["8.8.8.0/24", "192.168.0.0/16", "1.1.1.1", "a b", "x/y"])
def test_scan_stays_on_your_own_network(authed, t):
    assert authed.post("/api/connect/scan", json={"targets": [t]}).status_code == 400


@respx.mock
def test_scan_identifies_apps(authed, monkeypatch):
    async def fake(host, port, timeout):
        return (host, port) in {("10.0.0.5", 7878), ("10.0.0.8", 32400), ("10.0.0.9", 8080)}
    monkeypatch.setattr(wiring, "_open", fake)
    respx.get("http://10.0.0.5:7878/").mock(return_value=httpx.Response(200, text="<html><title>Radarr</title>"))
    respx.get("http://10.0.0.8:32400/identity").mock(return_value=httpx.Response(200, text='<MediaContainer machineIdentifier="x"/>'))
    respx.get("http://10.0.0.9:8080/").mock(return_value=httpx.Response(200, text="<title>My router</title>"))
    respx.get("http://10.0.0.9:8080/api/v1/status").mock(return_value=httpx.Response(404))
    r = authed.post("/api/connect/scan", json={"targets": ["10.0.0.5", "10.0.0.8", "10.0.0.9"]}).json()
    assert {(x["type"], x["host"]) for x in r["found"]} == {("radarr", "10.0.0.5"), ("plex", "10.0.0.8")}
