import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.base import ConnectorError
from app.connectors.qbittorrent import QBittorrentConnector
from app.connectors.sabnzbd import SABnzbdConnector

Q = "http://10.0.0.5:8080/api/v2"
SAB = "http://10.0.0.6:8085/api"
H1, H2 = "a" * 40, "B" * 40


def qb(user="admin"):
    return QBittorrentConnector(ConnectionConfig(host="10.0.0.5", port=8080, credentials={"username": user, "password": "pw"}), memo={})


def sab():
    return SABnzbdConnector(ConnectionConfig(host="10.0.0.6", port=8085, credentials={"api_key": "k"}), memo={})


def qb_login():
    return respx.post(f"{Q}/auth/login").mock(return_value=httpx.Response(200, text="Ok."))


@respx.mock
async def test_qbit_downloads_normalized():
    login = qb_login()
    respx.get(f"{Q}/transfer/info").mock(return_value=httpx.Response(200, json={"dl_info_speed": 100, "up_info_speed": 5, "dl_rate_limit": 0, "up_rate_limit": 1024}))
    respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="1"))
    respx.get(f"{Q}/torrents/categories").mock(return_value=httpx.Response(200, json={"tv-sonarr": {}, "radarr": {}}))
    respx.get(f"{Q}/torrents/info").mock(return_value=httpx.Response(200, json=[
        {"hash": H2, "name": "x", "state": "stalledUP", "progress": 1, "size": 10, "ratio": 1.2345, "added_on": 1700000000, "completion_on": -1,
         "tags": "a, b", "tracker": "https://tracker.example:443/announce", "category": "tv-sonarr"}]))
    d = await qb().downloads()
    it = d["items"][0]
    assert login.call_count == 1
    assert (it["id"], it["group"], it["label"], it["ratio"], it["tags"], it["tracker"], it["completed"]) == \
        (H2.lower(), "seeding", "Seeding (idle)", 1.23, ["a", "b"], "tracker.example", None)
    assert d["alt_speed"] is True and d["categories"] == ["radarr", "tv-sonarr"] and d["speed"]["ul_limit"] == 1024


@respx.mock
@pytest.mark.parametrize("webapi,verb", [("2.11.4", "stop"), ("2.9.3", "pause")])
async def test_qbit_pause_uses_version_specific_verb(webapi, verb):
    qb_login()
    respx.get(f"{Q}/app/webapiVersion").mock(return_value=httpx.Response(200, text=webapi))
    route = respx.post(f"{Q}/torrents/{verb}").mock(return_value=httpx.Response(200))
    await qb().download_action("pause", [H1, H2])
    assert route.calls[0].request.content.decode() == f"hashes={H1}%7C{H2.lower()}"


@respx.mock
async def test_qbit_delete_with_files_and_validation():
    qb_login()
    respx.get(f"{Q}/app/webapiVersion").mock(return_value=httpx.Response(200, text="2.11.4"))
    route = respx.post(f"{Q}/torrents/delete").mock(return_value=httpx.Response(200))
    await qb().download_action("delete", [H1], delete_files=True)
    assert "deleteFiles=true" in route.calls[0].request.content.decode()
    with pytest.raises(ConnectorError, match="Invalid torrent hash"):
        await qb().download_action("delete", ["../etc"])
    with pytest.raises(ConnectorError, match="needs explicit"):
        await qb().download_action("delete", ["all"])
    with pytest.raises(ConnectorError, match="Unsupported"):
        await qb().download_action("setLocation", [H1])


@respx.mock
async def test_qbit_toggle_alt_speed():
    qb_login()
    toggle = respx.post(f"{Q}/transfer/toggleSpeedLimitsMode").mock(return_value=httpx.Response(200))
    respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
    assert await qb().client_action("toggle_alt_speed") == {"alt_speed": False}
    assert toggle.called


@respx.mock
async def test_sab_downloads_and_history():
    def handler(req):
        mode = req.url.params["mode"]
        if mode == "queue":
            return httpx.Response(200, json={"queue": {"paused": True, "kbpersec": "2048", "speedlimit": "50", "speedlimit_abs": "5242880", "timeleft": "0:10:00",
                "slots": [{"nzo_id": "SABnzbd_nzo_abc", "filename": "Show.S01E01", "status": "Downloading", "percentage": "40", "mb": "1000", "mbleft": "600", "cat": "tv", "timeleft": "0:05:00"}]}})
        if mode == "get_cats":
            return httpx.Response(200, json={"categories": ["*", "tv", "movies"]})
        if mode == "history":
            return httpx.Response(200, json={"history": {"total_size": "1 T", "slots": [{"nzo_id": "SABnzbd_nzo_x", "name": "Bad", "status": "Failed", "fail_message": "CRC error", "bytes": 5, "completed": 1700000000, "category": "*"}]}})
        return httpx.Response(404)
    respx.get(SAB).mock(side_effect=handler)
    d = await sab().downloads()
    it = d["items"][0]
    assert (it["id"], it["group"], it["progress"], it["size"], it["size_left"]) == ("SABnzbd_nzo_abc", "downloading", 40.0, 1000 * 1024 * 1024, 600 * 1024 * 1024)
    assert d["paused"] is True and d["speed"]["dl"] == 2048 * 1024 and d["speed_limit_pct"] == 50 and d["categories"] == ["tv", "movies"]
    h = await sab().history()
    assert h["items"][0]["fail_message"] == "CRC error" and h["items"][0]["category"] == ""


@respx.mock
async def test_sab_writes_are_not_retried():
    route = respx.get(SAB).mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(ConnectorError):
        await sab().download_action("delete", ["SABnzbd_nzo_abc"], delete_files=True)
    assert route.call_count == 1  # reads retry, writes must not


@respx.mock
async def test_sab_actions_and_speed_limit():
    route = respx.get(SAB).mock(return_value=httpx.Response(200, json={"status": True}))
    s = sab()
    await s.download_action("delete", ["SABnzbd_nzo_a", "SABnzbd_nzo_b"], delete_files=True)
    p = route.calls[-1].request.url.params
    assert (p["mode"], p["name"], p["value"], p["del_files"]) == ("queue", "delete", "SABnzbd_nzo_a,SABnzbd_nzo_b", "1")
    await s.client_action("set_speed_limit", 25)
    p = route.calls[-1].request.url.params
    assert (p["mode"], p["name"], p["value"]) == ("config", "speedlimit", "25")
    with pytest.raises(ConnectorError):
        await s.client_action("set_speed_limit", 500)
    with pytest.raises(ConnectorError):
        await s.download_action("pause", ["bad id;rm"])
