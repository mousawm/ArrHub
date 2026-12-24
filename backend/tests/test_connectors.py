import json

import httpx
import pytest
import respx

from app.connectors import REGISTRY, ConnectionConfig, catalog
from app.connectors.bazarr import BazarrConnector
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.lingarr import LingarrConnector
from app.connectors.plex import PlexConnector
from app.connectors.prowlarr import ProwlarrConnector
from app.connectors.proxmox import ProxmoxConnector
from app.connectors.qbittorrent import QBittorrentConnector
from app.connectors.radarr import RadarrConnector
from app.connectors.sabnzbd import SABnzbdConnector
from app.connectors.seerr import SeerrConnector
from app.connectors.sonarr import SonarrConnector


def cfg(port, **kw):
    creds = kw.pop("creds", {"api_key": "k"})
    return ConnectionConfig(host="192.168.1.10", port=port, credentials=creds, **kw)


def test_registry_metadata_complete():
    types = {m.type for m in catalog()}
    assert types == {"sonarr", "radarr", "bazarr", "lingarr", "prowlarr", "qbittorrent", "sabnzbd",
                     "seerr", "jellyfin", "plex", "proxmox", "recyclarr"}
    for m in catalog():
        assert m.default_port > 0 and m.accent.startswith("#") and m.section
        for f in m.fields:
            if f.secret:
                assert f.type == "password"


def test_base_url_building():
    assert cfg(8989, url_base="/sonarr/").base_url == "http://192.168.1.10:8989/sonarr"
    c = ConnectionConfig(host="https://pve.lan/", port=8006, use_https=True)
    assert c.base_url == "https://pve.lan:8006"


@respx.mock
async def test_sonarr_ok_sends_api_key():
    route = respx.get("http://192.168.1.10:8989/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"appName": "Sonarr", "version": "4.0.15.2941"}))
    res = await SonarrConnector(cfg(8989)).test_connection()
    assert res.ok and res.version == "4.0.15.2941"
    assert route.calls[0].request.headers["X-Api-Key"] == "k"


@respx.mock
async def test_sonarr_detects_wrong_app():
    respx.get("http://192.168.1.10:8989/api/v3/system/status").mock(
        return_value=httpx.Response(200, json={"appName": "Radarr", "version": "5.0"}))
    res = await SonarrConnector(cfg(8989)).test_connection()
    assert not res.ok and res.error_kind == "bad_response" and "Radarr" in res.message


@respx.mock
async def test_invalid_key_is_auth_error():
    respx.get("http://192.168.1.10:7878/api/v3/system/status").mock(return_value=httpx.Response(401))
    res = await RadarrConnector(cfg(7878)).test_connection()
    assert res.error_kind == "auth" and res.hint


@respx.mock
async def test_unreachable_and_timeout():
    respx.get("http://192.168.1.10:9696/api/v1/system/status").mock(side_effect=httpx.ConnectError("refused"))
    res = await ProwlarrConnector(cfg(9696)).test_connection()
    assert res.error_kind == "unreachable"
    respx.get("http://192.168.1.10:9696/api/v1/system/status").mock(side_effect=httpx.ReadTimeout("slow"))
    res = await ProwlarrConnector(cfg(9696)).test_connection()
    assert res.error_kind == "timeout"


@respx.mock
async def test_tls_error_classified():
    # message format httpx produces for certificate failures
    err = httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate (_ssl.c:1032)")
    respx.get("https://192.168.1.10:8006/api2/json/version").mock(side_effect=err)
    res = await ProxmoxConnector(cfg(8006, use_https=True, creds={"token_id": "a@pve!b", "token_secret": "s"})).test_connection()
    assert res.error_kind == "tls"


@respx.mock
async def test_url_base_404_hint():
    respx.get("http://192.168.1.10:8989/api/v3/system/status").mock(return_value=httpx.Response(404))
    res = await SonarrConnector(cfg(8989)).test_connection()
    assert res.error_kind == "not_found" and "URL base" in res.hint


async def test_missing_required_field():
    res = await SonarrConnector(cfg(8989, creds={})).test_connection()
    assert res.error_kind == "config" and "API key" in res.message


@respx.mock
async def test_bazarr():
    r = respx.get("http://192.168.1.10:6767/api/system/status").mock(
        return_value=httpx.Response(200, json={"data": {"bazarr_version": "1.5.3"}}))
    res = await BazarrConnector(cfg(6767)).test_connection()
    assert res.ok and res.version == "1.5.3" and r.calls[0].request.headers["X-API-KEY"] == "k"


@respx.mock
async def test_seerr_validates_key():
    respx.get("http://192.168.1.10:5055/api/v1/status").mock(return_value=httpx.Response(200, json={"version": "2.7.0"}))
    respx.get("http://192.168.1.10:5055/api/v1/request/count").mock(return_value=httpx.Response(403))
    res = await SeerrConnector(cfg(5055)).test_connection()
    assert res.error_kind == "auth"


@respx.mock
async def test_jellyfin():
    r = respx.get("http://192.168.1.10:8096/System/Info").mock(
        return_value=httpx.Response(200, json={"Version": "10.11.2", "ServerName": "jf"}))
    res = await JellyfinConnector(cfg(8096)).test_connection()
    assert res.ok and res.version == "10.11.2"
    assert 'Token="k"' in r.calls[0].request.headers["Authorization"]


@respx.mock
async def test_plex():
    r = respx.get("http://192.168.1.10:32400/").mock(
        return_value=httpx.Response(200, json={"MediaContainer": {"version": "1.42.1", "friendlyName": "pms"}}))
    res = await PlexConnector(cfg(32400, creds={"token": "tok"})).test_connection()
    assert res.ok and res.version == "1.42.1" and r.calls[0].request.headers["X-Plex-Token"] == "tok"


@respx.mock
async def test_qbittorrent_login_and_bad_password():
    respx.post("http://192.168.1.10:8080/api/v2/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.get("http://192.168.1.10:8080/api/v2/app/version").mock(return_value=httpx.Response(200, text="v5.1.2"))
    respx.get("http://192.168.1.10:8080/api/v2/app/webapiVersion").mock(return_value=httpx.Response(200, text="2.11.4"))
    res = await QBittorrentConnector(cfg(8080, creds={"username": "admin", "password": "x"})).test_connection()
    assert res.ok and res.version == "5.1.2"
    respx.post("http://192.168.1.10:8080/api/v2/auth/login").mock(return_value=httpx.Response(200, text="Fails."))
    res = await QBittorrentConnector(cfg(8080, creds={"username": "admin", "password": "bad"})).test_connection()
    assert res.error_kind == "auth"


@respx.mock
async def test_sabnzbd_bad_key():
    respx.get("http://192.168.1.10:8080/api", params={"mode": "version"}).mock(
        return_value=httpx.Response(200, json={"version": "4.5.3"}))
    respx.get("http://192.168.1.10:8080/api", params={"mode": "queue"}).mock(
        return_value=httpx.Response(200, json={"status": False, "error": "API Key Incorrect"}))
    res = await SABnzbdConnector(cfg(8080)).test_connection()
    assert res.error_kind == "auth"


@respx.mock
async def test_proxmox_token_header():
    r = respx.get("https://192.168.1.10:8006/api2/json/version").mock(
        return_value=httpx.Response(200, json={"data": {"version": "9.0.3", "release": "9.0"}}))
    respx.get("https://192.168.1.10:8006/api2/json/nodes").mock(
        return_value=httpx.Response(200, json={"data": [{"node": "pve"}]}))
    c = ProxmoxConnector(cfg(8006, use_https=True, verify_tls=False,
                             creds={"token_id": "arrhub@pve!arrhub", "token_secret": "uuid"}))
    res = await c.test_connection()
    assert res.ok and res.details["nodes"] == ["pve"]
    assert r.calls[0].request.headers["Authorization"] == "PVEAPIToken=arrhub@pve!arrhub=uuid"


async def test_proxmox_bad_token_format():
    res = await ProxmoxConnector(cfg(8006, creds={"token_id": "nobang", "token_secret": "x"})).test_connection()
    assert res.error_kind == "config"


@respx.mock
async def test_lingarr_version_and_key():
    respx.get("http://192.168.1.10:9876/api/Version").mock(
        return_value=httpx.Response(200, json={"currentVersion": "1.0.4", "latestVersion": "1.0.4", "newVersion": False}))
    stats = respx.get("http://192.168.1.10:9876/api/Statistics").mock(return_value=httpx.Response(200, json={"totalFilesTranslated": 12}))
    res = await LingarrConnector(cfg(9876, creds={"api_key": "lk"})).test_connection()
    assert res.ok and res.version == "1.0.4" and stats.calls[0].request.headers["X-Api-Key"] == "lk"
    stats.mock(return_value=httpx.Response(401, json={"message": "Authentication required", "authenticated": False}))
    res = await LingarrConnector(cfg(9876, creds={})).test_connection()
    assert res.error_kind == "auth"
    stats.mock(return_value=httpx.Response(403, json={"message": "Onboarding required", "onboardingRequired": True}))
    res = await LingarrConnector(cfg(9876, creds={})).test_connection()
    assert res.error_kind == "config" and "onboarding" in res.message


def test_all_registered_connectors_have_unique_types():
    assert len(REGISTRY) == len({c.meta.type for c in REGISTRY.values()})


@respx.mock
async def test_proxmox_activity_names_guests():
    base = "https://192.168.1.10:8006/api2/json"
    respx.get(f"{base}/cluster/tasks").mock(return_value=httpx.Response(200, json={"data": [
        {"type": "vzstart", "id": "105", "user": "root@pam", "status": "OK", "starttime": 1700000000, "endtime": 1700000005},
        {"type": "vzdump", "id": "106", "user": "root@pam", "status": "ERROR: disk full", "endtime": 1700000100},
        {"type": "aptupdate", "id": "", "status": "OK", "endtime": 1700000200}]}))
    respx.get(f"{base}/cluster/resources").mock(return_value=httpx.Response(200, json={"data": [{"vmid": 105, "name": "sonarr", "type": "lxc"}]}))
    c = ProxmoxConnector(cfg(8006, use_https=True, creds={"token_id": "a@pve!b", "token_secret": "s"}), memo={})
    a = await c.activity()
    assert [(e["kind"], e["title"]) for e in a] == [("failed", "LXC 106 backed up"), ("power", "LXC 105 (sonarr) started")]
    assert "disk full" in a[0]["detail"]


@respx.mock
async def test_qbittorrent_login_explains_failures():
    base = "http://192.168.1.10:8080/api/v2"
    creds = {"username": "admin", "password": "x"}
    login = respx.post(f"{base}/auth/login").mock(return_value=httpx.Response(200, text="Fails."))
    res = await QBittorrentConnector(cfg(8080, creds=creds)).test_connection()
    assert res.error_kind == "auth" and "username or password is wrong" in res.message
    assert login.calls[0].request.headers["Referer"] == "http://192.168.1.10:8080"
    login.mock(return_value=httpx.Response(403, text="Your IP address has been banned"))
    res = await QBittorrentConnector(cfg(8080, creds=creds)).test_connection()
    assert "banned" in res.message
    # success via cookie with an empty body
    login.mock(return_value=httpx.Response(204, headers={"set-cookie": "QBT_SID_8080=abc; path=/"}))
    respx.get(f"{base}/app/version").mock(return_value=httpx.Response(200, text="v5.1.0"))
    respx.get(f"{base}/app/webapiVersion").mock(return_value=httpx.Response(200, text="2.11.4"))
    res = await QBittorrentConnector(cfg(8080, creds=creds)).test_connection()
    assert res.ok and res.version == "5.1.0"


@respx.mock
@pytest.mark.parametrize("kind,body", [("standard", {"name": "SeasonSearch", "seriesId": 7, "seasonNumber": 4}), ("anime", {"name": "EpisodeSearch", "episodeIds": [41, 42]})])
async def test_automatic_searches_never_ask_for_a_whole_anime_season(kind, body):
    """Sonarr goes through every episode of one anyway, and only lets go of what it found when the whole season is done."""
    base = "http://192.168.1.10:8989/api/v3"
    show = {"title": "Bleach", "seriesType": kind}
    respx.get(f"{base}/wanted/missing").respond(json={"records": [{"id": i, "seriesId": 7, "seasonNumber": 4, "episodeNumber": i - 40, "series": show} for i in (41, 42)]})
    command = respx.post(f"{base}/command").respond(201, json={"id": 1})
    async with SonarrConnector(cfg(8989)) as c:
        units = await c.wanted_units()
        assert [u["key"] for u in units] == ["season:7:4"]
        await c.search_unit(units[0])
    assert json.loads(command.calls.last.request.content) == body
