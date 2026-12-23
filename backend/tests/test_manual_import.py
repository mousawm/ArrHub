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
Q = {"quality": {"id": 3, "name": "WEBDL-1080p"}, "revision": {"version": 1, "real": 0, "isRepack": False}}


def son(memo=None):
    return SonarrConnector(ConnectionConfig(host="10.0.0.5", port=8989, credentials={"api_key": "k"}), memo=memo if memo is not None else {})


def rad(memo=None):
    return RadarrConnector(ConnectionConfig(host="10.0.0.5", port=7878, credentials={"api_key": "k"}), memo=memo if memo is not None else {})


SCAN = [{"id": 1, "path": "/dl/Show.S01E02/show.s01e02.mkv", "relativePath": "show.s01e02.mkv", "folderName": "Show.S01E02", "size": 100,
         "series": {"id": 7, "title": "Show"}, "seasonNumber": 1, "episodes": [{"id": 70, "seasonNumber": 1, "episodeNumber": 2, "title": "Two"}],
         "quality": Q, "languages": [{"id": 1, "name": "English"}], "releaseGroup": "GRP", "downloadId": "HASH",
         "rejections": [{"reason": "Not an upgrade", "type": "permanent"}]}]


@respx.mock
async def test_scan_by_download_id_normalizes_and_remembers_paths():
    route = respx.get(f"{S}/manualimport").mock(return_value=httpx.Response(200, json=SCAN))
    memo: dict = {}
    res = await son(memo).manual_import_scan(download_id="HASH")
    it = res["items"][0]
    assert (it["media_id"], it["media_title"], it["episode_ids"], it["quality_name"]) == (7, "Show", [70], "WEBDL-1080p")
    assert (it["rejections"][0]["reason"], it["rejections"][0]["type"]) == ("Not an upgrade", "permanent")
    assert it["rejections"][0]["why"] == "You already have this in the same or better quality."
    assert route.calls[0].request.url.params["downloadId"] == "HASH"
    assert "/dl/Show.S01E02/show.s01e02.mkv" in memo["scan_paths"][1]


async def test_scan_requires_source():
    with pytest.raises(ConnectorError):
        await son().manual_import_scan()


@respx.mock
async def test_sonarr_import_payload():
    respx.get(f"{S}/manualimport").mock(return_value=httpx.Response(200, json=SCAN))
    cmd = respx.post(f"{S}/command").mock(return_value=httpx.Response(201, json={"id": 9, "name": "ManualImport", "status": "queued"}))
    memo: dict = {}
    c = son(memo)
    await c.manual_import_scan(download_id="HASH")
    f = {"path": "/dl/Show.S01E02/show.s01e02.mkv", "folder_name": "Show.S01E02", "media_id": 7, "episode_ids": [70],
         "quality": Q, "languages": [{"id": 1, "name": "English"}], "release_group": "GRP", "download_id": "HASH"}
    res = await c.manual_import([f], "move")
    body = json.loads(cmd.calls[0].request.content)
    assert body["name"] == "ManualImport" and body["importMode"] == "move"
    assert body["files"][0] | {} == {"path": f["path"], "folderName": "Show.S01E02", "quality": Q, "languages": [{"id": 1, "name": "English"}],
                                     "releaseGroup": "GRP", "downloadId": "HASH", "indexerFlags": 0, "seriesId": 7, "episodeIds": [70]}
    assert res["id"] == 9


@respx.mock
async def test_radarr_import_payload_and_missing_movie():
    respx.get(f"{R}/manualimport").mock(return_value=httpx.Response(200, json=[{"path": "/dl/m.mkv", "movie": {"id": 4, "title": "Dune", "year": 2021}, "quality": Q}]))
    cmd = respx.post(f"{R}/command").mock(return_value=httpx.Response(201, json={"id": 1}))
    c = rad()
    scan = await c.manual_import_scan(folder="/dl")
    assert scan["items"][0]["media_title"] == "Dune"
    with pytest.raises(ConnectorError, match="Choose a movie"):
        await c.manual_import([{"path": "/dl/m.mkv", "quality": Q}], "auto")
    await c.manual_import([{"path": "/dl/m.mkv", "media_id": 4, "quality": Q}], "copy")
    assert json.loads(cmd.calls[0].request.content)["files"][0]["movieId"] == 4


async def test_import_rejects_paths_not_from_a_scan():
    with pytest.raises(ConnectorError, match="Scan the folder again"):
        await son().manual_import([{"path": "/etc/passwd", "media_id": 1, "episode_ids": [1], "quality": Q}], "auto")


async def test_import_requires_episode_mapping_and_valid_mode():
    memo = {"scan_paths": (0, {"/x.mkv": __import__("time").monotonic()})}
    with pytest.raises(ConnectorError, match="series and episode"):
        await son(memo).manual_import([{"path": "/x.mkv", "media_id": 1, "quality": Q}], "auto")
    with pytest.raises(ConnectorError, match="Import mode"):
        await son(memo).manual_import([{"path": "/x.mkv", "media_id": 1, "episode_ids": [2], "quality": Q}], "hardlink")


@respx.mock
async def test_filesystem_and_options():
    respx.get(f"{S}/filesystem").mock(return_value=httpx.Response(200, json={"parent": "/", "directories": [{"type": "folder", "name": "downloads", "path": "/downloads/"}], "files": []}))
    respx.get(f"{S}/rootfolder").mock(return_value=httpx.Response(200, json=[{"path": "/tv"}]))
    respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"records": [{"outputPath": "/downloads/complete/sonarr/X"}]}))
    fs = await son().filesystem("/")
    assert fs["directories"] == [{"name": "downloads", "path": "/downloads/"}]
    assert {"label": "Download folder", "path": "/downloads/complete/sonarr"} in fs["shortcuts"]
    respx.get(f"{S}/qualitydefinition").mock(return_value=httpx.Response(200, json=[{"quality": {"id": 3, "name": "WEBDL-1080p", "resolution": 1080}}]))
    respx.get(f"{S}/language").mock(return_value=httpx.Response(200, json=[{"id": 1, "name": "English"}]))
    opts = await son().manual_import_options()
    assert opts["qualities"][0]["name"] == "WEBDL-1080p" and opts["languages"][0]["name"] == "English"
