import json

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.base import ConnectorError
from app.connectors.radarr import RadarrConnector
from app.connectors.sonarr import SonarrConnector

S = "http://10.0.0.5:8989/api/v3"
R = "http://10.0.0.5:7878/api/v3"


def son():
    return SonarrConnector(ConnectionConfig(host="10.0.0.5", port=8989, credentials={"api_key": "k"}))


def rad():
    return RadarrConnector(ConnectionConfig(host="10.0.0.5", port=7878, credentials={"api_key": "k"}))


@respx.mock
async def test_sonarr_queue_normalized():
    route = respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"totalRecords": 1, "records": [{
        "id": 9, "seriesId": 3, "title": "Show.S01E02.1080p", "series": {"title": "Show"},
        "episode": {"seasonNumber": 1, "episodeNumber": 2, "title": "Two"}, "quality": {"quality": {"name": "WEBDL-1080p"}},
        "size": 1000, "sizeleft": 250, "timeleft": "00:05:00", "status": "downloading", "trackedDownloadStatus": "warning",
        "trackedDownloadState": "importPending", "statusMessages": [{"title": "x", "messages": ["Unable to parse"]}],
        "downloadClient": "qBittorrent", "downloadId": "ABCDEF", "protocol": "torrent"}]}))
    q = await son().queue()
    item = q["items"][0]
    assert (item["media_title"], item["label"], item["progress"], item["attention"]) == ("Show", "S01E02 · Two", 75.0, True)
    assert item["messages"] == ["Unable to parse"] and item["download_id"] == "ABCDEF" and item["media_id"] == 3
    params = route.calls[0].request.url.params
    assert params["includeSeries"] == "true" and params["includeEpisode"] == "true"


@respx.mock
async def test_queue_remove_bulk_request():
    route = respx.delete(f"{R}/queue/bulk").mock(return_value=httpx.Response(200))
    await rad().queue_remove([1, 2], remove_from_client=True, blocklist=True, skip_redownload=False)
    req = route.calls[0].request
    assert json.loads(req.content) == {"ids": [1, 2]}
    assert (req.url.params["removeFromClient"], req.url.params["blocklist"], req.url.params["skipRedownload"]) == ("true", "true", "false")


@respx.mock
async def test_actions_map_to_commands():
    route = respx.post(f"{S}/command").mock(return_value=httpx.Response(201, json={"id": 77, "name": "RssSync", "status": "queued"}))
    res = await son().run_action("rss_sync")
    assert res == {"id": 77, "name": "RssSync", "status": "queued", "result": None, "message": None, "queued": None, "started": None, "ended": None}
    assert json.loads(route.calls[0].request.content) == {"name": "RssSync"}
    await son().run_action("search", [5])
    assert json.loads(route.calls[1].request.content) == {"name": "SeriesSearch", "seriesId": 5}
    r2 = respx.post(f"{R}/command").mock(return_value=httpx.Response(201, json={"id": 1}))
    await rad().run_action("search", [5, 6])
    assert json.loads(r2.calls[0].request.content) == {"name": "MoviesSearch", "movieIds": [5, 6]}
    await rad().run_action("search_missing")
    assert json.loads(r2.calls[1].request.content) == {"name": "MissingMoviesSearch"}


async def test_unknown_action_rejected():
    with pytest.raises(ConnectorError):
        await son().run_action("delete_everything")
    with pytest.raises(ConnectorError):
        await son().run_action("rss_sync", [1])  # not an item action


@respx.mock
async def test_library_normalized_with_poster_and_profile():
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{
        "id": 4, "title": "Dune", "year": 2021, "monitored": True, "hasFile": True, "isAvailable": True, "qualityProfileId": 2,
        "sizeOnDisk": 50, "images": [{"coverType": "poster", "url": "/radarr/MediaCover/4/poster.jpg?lastWrite=1"}],
        "movieFile": {"quality": {"quality": {"name": "Bluray-2160p"}}}, "tmdbId": 438631}]))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[{"id": 2, "name": "UHD"}]))
    lib = await rad().library()
    assert lib[0]["poster"] == "/MediaCover/4/poster-250.jpg"
    assert (lib[0]["profile"], lib[0]["file_quality"], lib[0]["missing"]) == ("UHD", "Bluray-2160p", 0)


@respx.mock
async def test_sonarr_item_with_season_stats():
    respx.get(f"{S}/series/3").mock(return_value=httpx.Response(200, json={"id": 3, "title": "Show", "statistics": {"episodeFileCount": 1, "episodeCount": 2}}))
    respx.get(f"{S}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{S}/episode").mock(return_value=httpx.Response(200, json=[
        {"seasonNumber": 1, "hasFile": True, "monitored": True, "airDateUtc": "2020-01-01T00:00:00Z"},
        {"seasonNumber": 1, "hasFile": False, "monitored": True, "airDateUtc": "2020-01-08T00:00:00Z"},
        {"seasonNumber": 2, "hasFile": False, "monitored": True, "airDateUtc": "2099-01-01T00:00:00Z"}]))
    item = await son().item(3)
    assert item["missing"] == 1
    assert item["season_stats"] == [{"season": 1, "episodes": 2, "have": 1, "missing": 1, "monitored": 2},
                                    {"season": 2, "episodes": 1, "have": 0, "missing": 0, "monitored": 1}]


@respx.mock
async def test_set_monitored_uses_editor():
    route = respx.put(f"{S}/series/editor").mock(return_value=httpx.Response(202, json=[]))
    await son().set_monitored([1, 2], False)
    assert json.loads(route.calls[0].request.content) == {"seriesIds": [1, 2], "monitored": False}


@respx.mock
async def test_app_status_filters_logs_and_detects_update():
    respx.get(f"{S}/system/status").mock(return_value=httpx.Response(200, json={"version": "4.0.1", "branch": "main"}))
    respx.get(f"{S}/health").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{S}/diskspace").mock(return_value=httpx.Response(200, json=[{"path": "/", "freeSpace": 1, "totalSpace": 2}]))
    respx.get(f"{S}/rootfolder").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{S}/log").mock(return_value=httpx.Response(200, json={"records": [
        {"level": "Info", "message": "ok"}, {"level": "Error", "message": "boom", "exception": "Trace"}, {"level": "Warn", "message": "meh"}]}))
    respx.get(f"{S}/update").mock(return_value=httpx.Response(200, json=[{"version": "4.0.2", "installable": True}, {"version": "4.0.1", "installed": True}]))
    st = await son().app_status()
    assert [x["message"] for x in st["logs"]] == ["boom", "meh"]
    assert st["update"] == {"available": "4.0.2", "installed": "4.0.1", "mechanism": None, "can_install": True, "blocked_reason": None}


@respx.mock
async def test_logs_all_levels():
    respx.get(f"{S}/log").mock(return_value=httpx.Response(200, json={"records": [{"level": "Info", "message": "a"}, {"level": "Error", "message": "b"}]}))
    assert [x["level"] for x in await son().logs()] == ["info", "error"]


# ---- managing one title -------------------------------------------------------------------------------------------
PROFILES = [{"id": 1, "name": "HD"}, {"id": 2, "name": "UHD"}]


def show(**over):
    return {"id": 3, "title": "Show", "path": "/tv/Show", "monitored": True, "qualityProfileId": 1, "tags": [7], "statistics": {},
            "seasons": [{"seasonNumber": 2, "monitored": True}, {"seasonNumber": 0, "monitored": False}, {"seasonNumber": 1, "monitored": False},
                        {"seasonNumber": 3, "monitored": True}]} | over


def episodes():  # season 2 is on, but one of its episodes isn't; season 3 has been announced without episodes
    return [{"id": 10 * s + n, "seasonNumber": s, "episodeNumber": n, "hasFile": f, "monitored": m, "airDateUtc": "2020-01-01T00:00:00Z"}
            for s, n, f, m in ((0, 1, False, False), (1, 1, False, False), (1, 2, False, False), (2, 1, True, True), (2, 2, True, False))]


def mock_show(series=None):
    respx.get(f"{S}/series/3").mock(return_value=httpx.Response(200, json=series or show()))
    respx.get(f"{S}/episode").mock(return_value=httpx.Response(200, json=episodes()))
    respx.get(f"{S}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
    return (respx.put(f"{S}/series/3").mock(return_value=httpx.Response(202, json={})), respx.put(f"{S}/episode/monitor").mock(return_value=httpx.Response(202, json=[])),
            respx.put(f"{S}/series/editor").mock(return_value=httpx.Response(202, json=[])))


def body(route, n=0):
    return json.loads(route.calls[n].request.content)


@respx.mock
async def test_manage_view_lists_profiles_and_every_season():
    mock_show()
    v = await son().manage_view(3)
    assert (v["profile_id"], v["profile"], v["monitored"]) == (1, "HD", True)
    assert v["profiles"] == PROFILES
    assert [(s["season"], s["on"], s["monitored"], s["have"], s["episodes"]) for s in v["season_list"]] == [
        (1, False, 0, 0, 2), (2, True, 1, 2, 2), (3, True, 0, 0, 0), (0, False, 0, 0, 1)]


@respx.mock
async def test_manage_changes_profile_and_monitoring_without_touching_anything_else():
    series, eps, editor = mock_show()
    assert await son().manage_save(3, profile_id=2, monitored=False) == {"profile": "UHD", "warning": None}
    assert body(editor) == {"seriesIds": [3], "monitored": False, "qualityProfileId": 2}
    await son().manage_save(3, monitored=True)
    assert body(editor, 1) == {"seriesIds": [3], "monitored": True}
    assert not series.called and not eps.called


@respx.mock
async def test_manage_seasons():
    series, eps, editor = mock_show()
    await son().manage_save(3, profile_id=2, seasons={1: True, 2: True, 3: False})
    sent = body(series)
    assert {s["seasonNumber"]: s["monitored"] for s in sent["seasons"]} == {0: False, 1: True, 2: True, 3: False}
    assert (sent["qualityProfileId"], sent["monitored"], sent["path"], sent["tags"]) == (2, True, "/tv/Show", [7])  # the rest goes back as it was
    assert [body(eps, i) for i in range(len(eps.calls))] == [{"episodeIds": [22], "monitored": True}]  # season 2 was on already, so Sonarr leaves its episodes alone
    assert not editor.called


@respx.mock
async def test_manage_season_that_only_has_episodes_to_change():
    series, eps, _ = mock_show()
    await son().manage_save(3, seasons={2: True})
    assert not series.called and body(eps) == {"episodeIds": [22], "monitored": True}


@respx.mock
async def test_manage_says_what_was_not_saved():
    _, eps, _ = mock_show()
    eps.mock(return_value=httpx.Response(500))
    out = await son().manage_save(3, seasons={1: True, 2: True})
    assert "The rest is saved, but 1 episode couldn't be changed" in out["warning"]
    with pytest.raises(ConnectorError):  # nothing else was saved, so it simply failed
        await son().manage_save(3, seasons={2: True})


@respx.mock
async def test_manage_refuses_what_it_cannot_do():
    series, eps, editor = mock_show()
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
    movies = respx.put(f"{R}/movie/editor").mock(return_value=httpx.Response(202, json=[]))
    for app, kw in ((son(), {}), (son(), {"profile_id": 9}), (son(), {"seasons": {8: True}}), (rad(), {"seasons": {1: True}}), (rad(), {"profile_id": 9})):
        with pytest.raises(ConnectorError) as e:
            await app.manage_save(3, **kw)
        assert e.value.kind == "config"
    assert not any(r.called for r in (series, eps, editor, movies))
    await rad().manage_save(4, profile_id=2)
    assert body(movies) == {"movieIds": [4], "qualityProfileId": 2}


@respx.mock
async def test_manage_view_of_a_movie():
    respx.get(f"{R}/movie/4").mock(return_value=httpx.Response(200, json={"id": 4, "title": "Dune", "monitored": True, "qualityProfileId": 2}))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=PROFILES))
    v = await rad().manage_view(4)
    assert (v["profile_id"], v["profile"], v["season_list"]) == (2, "UHD", [])
