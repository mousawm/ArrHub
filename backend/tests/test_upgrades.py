"""Media journey says when a download replaces a file that's on disk already."""
import httpx
import pytest
import respx

from test_crossapp import add
from test_journey_board import MOVIE, R, S, SHOW, ago, fresh  # noqa: F401  (fresh: clears what was remembered)

Q = lambda name: {"quality": {"name": name}}  # noqa: E731
GB = 1024**3


def get(url, body):
    respx.get(url).mock(return_value=httpx.Response(200, json=body))


def radarr(authed, has_file=True, history=(), queue=True, **q):
    add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    lib = {**MOVIE, "id": 4, "monitored": True, "isAvailable": True, "hasFile": has_file}
    if has_file:
        lib |= {"sizeOnDisk": 4 * GB, "movieFile": {"quality": Q("WEBDL-1080p")}}
    get(f"{R}/movie", [lib])
    get(f"{R}/qualityprofile", [])
    get(f"{R}/command", [])
    hist = [{"movieId": 4, "movie": MOVIE, "data": {}, **h} for h in history]
    get(f"{R}/history/movie", hist)
    get(f"{R}/history", {"records": hist})
    get(f"{R}/queue", {"records": [{"id": 9, "movieId": 4, "movie": MOVIE, "title": "Dune.2160p", "size": 20 * GB, "sizeleft": 10 * GB, "status": "downloading",
                                    "downloadId": "NEW", "quality": Q("Bluray-2160p"), "added": ago(0.5), **q}] if queue else []})


def steps(authed, **ref):
    return authed.get("/api/timeline", params=ref).json()["steps"]


def movie_steps(authed):
    return steps(authed, type="movie", tmdb=438631)


@respx.mock
def test_a_movie_that_is_on_disk_is_being_upgraded(authed):
    radarr(authed)
    by = {s["key"]: s for s in movie_steps(authed)}
    assert by["downloading"]["upgrade"] == {"have": "WEBDL-1080p", "size": 4 * GB, "new": "Bluray-2160p", "new_size": 20 * GB}
    assert by["imported"]["title"] == "On disk"  # what you have doesn't vanish because a better one is on its way
    assert [s["key"] for s in movie_steps(authed)] == ["added", "imported", "downloading"]  # what you have, then what's coming
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is True and item["progress"] == 50 and "you have WEBDL-1080p" in item["detail"]
    assert authed.get("/api/journeys/library", params={"type": "movie"}).json()["items"][0]["journey"]["upgrade"] is True


@respx.mock
def test_a_first_download_is_not_an_upgrade(authed):
    radarr(authed, has_file=False)
    by = {s["key"]: s for s in movie_steps(authed)}
    assert by["downloading"]["upgrade"] is None and list(by) == ["added", "downloading"]
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is False and "you have" not in item["detail"]


@respx.mock
def test_the_file_that_just_came_in_is_not_what_it_replaces(authed):
    radarr(authed, history=[{"eventType": "downloadFolderImported", "date": ago(0), "downloadId": "NEW"}], trackedDownloadState="importing")
    assert [s["upgrade"] for s in movie_steps(authed) if s["key"] == "downloading"] == [None]


@respx.mock
@pytest.mark.parametrize("why,title,upgraded", [("Upgrade", "Imported as an upgrade", True), ("Manual", "Imported", False)])
def test_an_import_that_replaced_a_file(authed, why, title, upgraded):
    radarr(authed, queue=False, history=[
        {"eventType": "downloadFolderImported", "date": ago(2), "downloadId": "NEW", "quality": Q("Bluray-2160p")},
        {"eventType": "movieFileDeleted", "date": ago(2.001), "data": {"reason": why}, "quality": Q("WEBDL-1080p")}])
    last = next(s for s in movie_steps(authed) if s["key"] == "imported")
    assert last["title"] == title and ("replaced the WEBDL-1080p file" in last["detail"]) is upgraded
    assert authed.get("/api/journeys").json()["items"][0]["upgrade"] is upgraded


@respx.mock
def test_a_season_pack_with_some_episodes_on_disk(authed):
    add(authed, type="sonarr", name="Sonarr", host="10.0.0.4", port=8989, credentials={"api_key": "k"})
    get(f"{S}/series", [{**SHOW, "id": 7, "monitored": True, "statistics": {"episodeFileCount": 1, "episodeCount": 2}}])
    get(f"{S}/qualityprofile", [])
    get(f"{S}/command", [])
    get(f"{S}/history/series", [])
    get(f"{S}/history", {"records": []})
    ep = lambda n: {"id": 500 + n, "seasonNumber": 2, "episodeNumber": n, "hasFile": n == 1, "episodeFileId": 31 if n == 1 else 0}  # noqa: E731
    get(f"{S}/episode", [ep(1), ep(2)])
    get(f"{S}/episodefile", [{"id": 31, "size": GB, "quality": Q("HDTV-720p")}])
    get(f"{S}/queue", {"records": [{"id": 90 + n, "seriesId": 7, "episodeId": 500 + n, "series": SHOW, "episode": ep(n), "title": "Severance.S02", "size": 100, "sizeleft": 50,
                                    "status": "downloading", "downloadId": "P", "quality": Q("WEBDL-1080p"), "added": ago(1)} for n in (1, 2)]})
    got = [s["upgrade"] for s in steps(authed, type="series", tvdb=371980) if s["key"] == "downloading"]
    assert got == [{"have": "HDTV-720p", "size": GB, "new": "WEBDL-1080p", "new_size": None}, None]
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is False and "1 of them is an upgrade" in item["detail"]
