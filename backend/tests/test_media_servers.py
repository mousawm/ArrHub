import json

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.base import ConnectorError
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.media_server import is_lan, quality_label
from app.connectors.plex import PlexConnector

J = "http://10.0.0.9:8096"
X = "http://10.0.0.10:32400"


def jf():
    return JellyfinConnector(ConnectionConfig(host="10.0.0.9", port=8096, credentials={"api_key": "k"}), memo={})


def px():
    return PlexConnector(ConnectionConfig(host="10.0.0.10", port=32400, credentials={"token": "t"}), memo={})


def test_helpers():
    assert is_lan("192.168.1.5") and is_lan("10.0.0.2:51000") and is_lan("::1")
    assert is_lan("8.8.8.8") is False and is_lan(None) is None and is_lan("not-an-ip") is None
    assert is_lan("203.0.113.7") is False  # documentation range is not a LAN
    assert is_lan("100.101.5.6") is True and is_lan("::ffff:192.168.1.9") is True
    assert quality_label(height=2160) == "4K" and quality_label(height=1080) == "1080p" and quality_label(resolution="4k") == "4K"
    assert quality_label(resolution="720") == "720p" and quality_label() is None


@respx.mock
async def test_jellyfin_stream_normalized():
    respx.get(f"{J}/Sessions").mock(return_value=httpx.Response(200, json=[
        {"Id": "abc-1", "UserName": "Sara", "DeviceName": "iPad", "Client": "Jellyfin iOS", "RemoteEndPoint": "203.0.113.7",
         "NowPlayingItem": {"Id": "e1", "SeriesId": "s1", "SeriesName": "The Bear", "ParentIndexNumber": 4, "IndexNumber": 2, "Name": "Bolognese",
                            "Type": "Episode", "RunTimeTicks": 1_000_000_000, "Height": 1080,
                            "MediaStreams": [{"Type": "Video", "Codec": "hevc"}, {"Type": "Audio", "Codec": "eac3"}]},
         "PlayState": {"PositionTicks": 250_000_000, "PlayMethod": "Transcode", "IsPaused": False},
         "TranscodingInfo": {"VideoCodec": "h264", "AudioCodec": "aac", "IsVideoDirect": False, "IsAudioDirect": False, "Bitrate": 4_000_000,
                             "HardwareAccelerationType": "vaapi", "TranscodeReasons": ["VideoCodecNotSupported", "AudioCodecNotSupported"], "Height": 720}},
        {"Id": "idle", "UserName": "x"}]))
    s = (await jf().sessions())[0]
    assert (s["title"], s["subtitle"], s["image"], s["progress"], s["position_ms"], s["duration_ms"]) == ("The Bear", "S04E02 · Bolognese", "/Items/s1/Images/Primary", 25.0, 25000, 100000)
    assert (s["method"], s["transcode"], s["hw"], s["hw_type"], s["quality"], s["bitrate_kbps"], s["local"]) == ("transcode", True, True, "vaapi", "720p", 4000, False)
    assert s["video"] == {"source": "hevc", "target": "h264", "decision": "transcode"}
    assert s["reasons"] == ["Video codec not supported", "Audio codec not supported"]


@respx.mock
async def test_jellyfin_actions_and_validation():
    stop = respx.post(f"{J}/Sessions/abc-1/Playing/Stop").mock(return_value=httpx.Response(204))
    msg = respx.post(f"{J}/Sessions/abc-1/Message").mock(return_value=httpx.Response(204))
    await jf().session_action("abc-1", "stop")
    await jf().session_action("abc-1", "message", "Server restarting in 5 minutes")
    assert stop.called and json.loads(msg.calls[0].request.content)["Text"] == "Server restarting in 5 minutes"
    with pytest.raises(ConnectorError):
        await jf().session_action("../x", "stop")
    with pytest.raises(ConnectorError):
        await jf().session_action("abc-1", "message", "   ")
    with pytest.raises(ConnectorError):
        await jf().server_log("../../etc/passwd")


@respx.mock
async def test_jellyfin_libraries_counts_and_scan():
    respx.get(f"{J}/Library/VirtualFolders").mock(return_value=httpx.Response(200, json=[
        {"Name": "Movies", "CollectionType": "movies", "ItemId": "lib1", "Locations": ["/media/movies"]},
        {"Name": "Shows", "CollectionType": "tvshows", "ItemId": "lib2", "Locations": ["/media/tv"]}]))

    def items(req):
        t = req.url.params.get("IncludeItemTypes")
        assert req.url.params["CollapseBoxSetItems"] == "false"  # or everything in a collection is left out of the count
        return httpx.Response(200, json={"TotalRecordCount": {"Movie": 900, "Series": 180, "Episode": 7000}[t]})
    respx.get(f"{J}/Items").mock(side_effect=items)
    libs = await jf().libraries()
    assert [(x["name"], x["count"], x.get("episodes")) for x in libs] == [("Movies", 900, None), ("Shows", 180, 7000)]
    one = respx.post(f"{J}/Items/lib1/Refresh").mock(return_value=httpx.Response(204))
    allr = respx.post(f"{J}/Library/Refresh").mock(return_value=httpx.Response(204))
    await jf().library_scan("lib1", force=True)
    await jf().library_scan(None)
    assert one.calls[0].request.url.params["MetadataRefreshMode"] == "FullRefresh" and allr.called


@respx.mock
async def test_jellyfin_tasks():
    respx.get(f"{J}/ScheduledTasks").mock(return_value=httpx.Response(200, json=[
        {"Id": "t1", "Name": "Scan Media Library", "Category": "Library", "State": "Running", "CurrentProgressPercentage": 42.5,
         "LastExecutionResult": {"Status": "Completed", "EndTimeUtc": "2026-12-02T10:00:00Z"}, "Triggers": [{}]}]))
    run = respx.post(f"{J}/ScheduledTasks/Running/t1").mock(return_value=httpx.Response(204))
    t = (await jf().tasks())[0]
    assert (t["state"], t["progress"], t["last"]["status"]) == ("running", 42.5, "completed")
    await jf().task_run("t1")
    assert run.called


@respx.mock
async def test_plex_stream_and_terminate():
    respx.get(f"{X}/status/sessions").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Metadata": [
        {"type": "movie", "title": "Dune", "year": 2021, "duration": 1000, "viewOffset": 400, "thumb": "/library/metadata/5/thumb/1",
         "User": {"title": "guest"}, "Player": {"title": "Shield", "product": "Plex for Android", "state": "buffering"},
         "Session": {"id": "sess-9", "bandwidth": 21000, "location": "wan"},
         "Media": [{"videoCodec": "hevc", "audioCodec": "truehd", "videoResolution": "4k", "container": "mkv"}],
         "TranscodeSession": {"videoDecision": "copy", "audioDecision": "transcode", "audioCodec": "aac", "container": "mkv"}}]}}))
    s = (await px().sessions())[0]
    assert (s["id"], s["method"], s["transcode"], s["quality"], s["local"], s["state"], s["bitrate_kbps"]) == ("sess-9", "transcode", True, "4K", False, "buffering", 21000)
    assert s["reasons"] == ["Audio truehd → aac"] and s["video"]["decision"] == "copy"
    term = respx.get(f"{X}/status/sessions/terminate").mock(return_value=httpx.Response(200))
    await px().session_action("sess-9", "terminate", "Maintenance")
    assert term.calls[0].request.url.params["reason"] == "Maintenance"
    with pytest.raises(ConnectorError):
        await px().session_action("sess-9", "stop")


@respx.mock
async def test_plex_status_remote_access_and_butler():
    respx.get(f"{X}/").mock(return_value=httpx.Response(200, json={"MediaContainer": {"friendlyName": "pms", "version": "1.42", "myPlexSubscription": True}}))
    respx.get(f"{X}/myplex/account").mock(return_value=httpx.Response(200, json={"MyPlex": {}, "mappingState": "unreachable", "mappingError": "unreachable"}))
    respx.get(f"{X}/updater/status").mock(return_value=httpx.Response(200, json={"MediaContainer": {"canInstall": True, "Release": [{"version": "1.43.0"}]}}))
    st = await px().app_status()
    assert any(n["tone"] == "warn" and "Remote access" in n["text"] for n in st["notices"])
    assert any("1.43.0" in n["text"] for n in st["notices"])
    respx.get(f"{X}/butler").mock(return_value=httpx.Response(200, json={"MediaContainer": {"ButlerTasks": {"ButlerTask": [
        {"name": "BackupDatabase", "title": "Backup Database", "enabled": True, "interval": 3}]}}}))
    run = respx.post(f"{X}/butler/BackupDatabase").mock(return_value=httpx.Response(200))
    tasks = await px().tasks()
    assert tasks[0]["id"] == "BackupDatabase" and tasks[0]["interval_days"] == 3
    await px().task_run("BackupDatabase")
    assert run.called
    with pytest.raises(ConnectorError):
        await px().task_run("Backup;rm")


@respx.mock
async def test_plex_find_by_guid_and_activity():
    respx.get(f"{X}/hubs/search").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Hub": [
        {"type": "movie", "Metadata": [{"ratingKey": "9", "title": "Dune", "year": 2021, "viewCount": 3, "Guid": [{"id": "tmdb://438631"}]}]},
        {"type": "artist", "Metadata": [{"title": "Dune (band)"}]}]}}))
    respx.get(f"{X}/").mock(return_value=httpx.Response(200, json={"MediaContainer": {"machineIdentifier": "m1"}}))
    f = await px().find({"type": "movie", "title": "Dune", "tmdb": 438631})
    assert f["play_count"] == 3 and f["external"] == "/web/index.html#!/server/m1/details?key=%2Flibrary%2Fmetadata%2F9"
    s = await px().search("dune")
    assert len(s) == 1 and s[0]["timeline"]["tmdb"] == 438631
    respx.get(f"{X}/status/sessions/history/all").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Metadata": [
        {"type": "movie", "title": "Dune", "viewedAt": 1700000000, "accountID": 1}]}}))
    respx.get(f"{X}/accounts").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Account": [{"id": 1, "name": "Mona"}]}}))
    a = await px().activity()
    assert a[0]["kind"] == "watched" and a[0]["detail"] == "by Mona" and a[0]["ts"].startswith("2023-11-14")
