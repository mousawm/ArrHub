"""Media journey says when a download replaces a file that's on disk already."""
import httpx
import pytest
import respx

from app.services import crossapp
from test_crossapp import add
from test_journey_board import MOVIE, R, S, SHOW, ago, fresh  # noqa: F401  (fresh: clears what was remembered)

Q = lambda name: {"quality": {"name": name}}  # noqa: E731
GB = 1024**3


def get(url, body):
    respx.get(url).mock(return_value=httpx.Response(200, json=body))


def radarr(authed, has_file=True, history=(), queue=True, **q):
    iid = add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    lib = {**MOVIE, "id": 4, "monitored": True, "isAvailable": True, "hasFile": has_file}
    if has_file:
        lib |= {"sizeOnDisk": 4 * GB, "movieFile": {"quality": Q("WEBDL-1080p"), "relativePath": "Dune.1080p.mkv"}}
    get(f"{R}/movie", [lib])
    get(f"{R}/qualityprofile", [])
    get(f"{R}/command", [])
    hist = [{"movieId": 4, "movie": MOVIE, "data": {}, **h} for h in history]
    get(f"{R}/history/movie", hist)
    get(f"{R}/history", {"records": hist})
    get(f"{R}/queue", {"records": [{"id": 9, "movieId": 4, "movie": MOVIE, "title": "Dune.2160p", "size": 20 * GB, "sizeleft": 10 * GB, "status": "downloading",
                                    "downloadId": "NEW", "quality": Q("Bluray-2160p"), "added": ago(0.5), **q}] if queue else []})
    return iid


def steps(authed, **ref):
    return authed.get("/api/timeline", params=ref).json()["steps"]


def movie_steps(authed):
    return steps(authed, type="movie", tmdb=438631)


@respx.mock
def test_a_movie_that_is_on_disk_is_being_upgraded(authed):
    radarr(authed)
    by = {s["key"]: s for s in movie_steps(authed)}
    assert by["downloading"]["upgrade"] == {"have": "WEBDL-1080p", "size": 4 * GB, "file": "Dune.1080p.mkv", "new": "Bluray-2160p", "new_size": 20 * GB}
    assert by["imported"]["title"] == "On disk"  # what you have doesn't vanish because a better one is on its way
    assert [s["key"] for s in movie_steps(authed)] == ["added", "imported", "downloading"]  # what you have, then what's coming
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is True and item["progress"] == 50 and "WEBDL-1080p → Bluray-2160p" in item["detail"]
    assert authed.get("/api/journeys/library", params={"type": "movie"}).json()["items"][0]["journey"]["upgrade"] is True


@respx.mock
def test_the_queue_says_which_file_an_upgrade_replaces(authed):
    iid = radarr(authed)
    row = lambda: authed.get(f"/api/apps/{iid}/queue").json()["items"][0]  # noqa: E731
    assert row()["has_file"] and row()["have"] == {"quality": "WEBDL-1080p", "size": 4 * GB, "file": "Dune.1080p.mkv"}
    get(f"{R}/queue", {"records": [{"id": 9, "movieId": 4, "movie": MOVIE | {"hasFile": True}, "title": "Dune.2160p", "trackedDownloadState": "imported"}]})
    assert not row()["has_file"] and "have" not in row()  # what's on disk is this very download


@respx.mock
def test_the_queue_still_loads_when_the_files_cannot_be_read(authed):
    iid = radarr(authed, movie=MOVIE | {"hasFile": True})
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(500))
    row = authed.get(f"/api/apps/{iid}/queue").json()["items"][0]
    assert row["has_file"] and row["have"] is None


@pytest.mark.parametrize("old,new,says", [("HDTV-720p", "Bluray-1080p · a.mkv", "HDTV-720p → Bluray-1080p · a.mkv"), (None, "Bluray-1080p", "Replaced the old file · Bluray-1080p"),
                                          ("HDTV-720p", "", "Replaced the HDTV-720p file")])
def test_old_file_to_new_file(old, new, says):
    assert crossapp._swapped(old, new) == says


@respx.mock
def test_a_first_download_is_not_an_upgrade(authed):
    radarr(authed, has_file=False)
    by = {s["key"]: s for s in movie_steps(authed)}
    assert by["downloading"]["upgrade"] is None and list(by) == ["added", "downloading"]
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is False and "→" not in item["detail"]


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
    assert last["title"] == title and last["detail"].startswith("WEBDL-1080p → Bluray-2160p") is upgraded
    assert authed.get("/api/journeys").json()["items"][0]["upgrade"] is upgraded


@respx.mock
def test_a_season_pack_with_some_episodes_on_disk(authed):
    iid = add(authed, type="sonarr", name="Sonarr", host="10.0.0.4", port=8989, credentials={"api_key": "k"})
    get(f"{S}/series", [{**SHOW, "id": 7, "monitored": True, "statistics": {"episodeFileCount": 1, "episodeCount": 2}}])
    get(f"{S}/qualityprofile", [])
    get(f"{S}/command", [])
    get(f"{S}/history/series", [])
    get(f"{S}/history", {"records": []})
    ep = lambda n: {"id": 500 + n, "seasonNumber": 2, "episodeNumber": n, "hasFile": n == 1, "episodeFileId": 31 if n == 1 else 0}  # noqa: E731
    get(f"{S}/episode", [ep(1), ep(2)])
    get(f"{S}/episodefile", [{"id": 31, "size": GB, "quality": Q("HDTV-720p"), "relativePath": "Season 02/Severance.S02E01.mkv"}])
    pack = {"records": [{"id": 90 + n, "seriesId": 7, "episodeId": 500 + n, "series": SHOW, "episode": ep(n), "title": "Severance.S02", "size": 100, "sizeleft": 50,
                                    "status": "downloading", "downloadId": "P", "quality": Q("WEBDL-1080p"), "added": ago(1)} for n in (1, 2)]}
    get(f"{S}/queue", pack)
    got = [s["upgrade"] for s in steps(authed, type="series", tvdb=371980) if s["key"] == "downloading"]
    assert got == [{"have": "HDTV-720p", "size": GB, "file": "Season 02/Severance.S02E01.mkv", "new": "WEBDL-1080p", "new_size": None}, None]
    item = authed.get("/api/journeys").json()["items"][0]
    assert item["upgrade"] is False and "1 of them is an upgrade" in item["detail"]
    rows = authed.get(f"/api/apps/{iid}/queue").json()["items"]
    assert [(r["has_file"], r.get("have")) for r in rows] == [(True, {"quality": "HDTV-720p", "size": GB, "file": "Season 02/Severance.S02E01.mkv"}), (False, None)]
    get(f"{S}/queue", {"records": [{"id": 91, "seriesId": 7, "episodeId": 501, "series": SHOW, "episode": ep(1), "title": "Severance.S02E01", "size": 100, "sizeleft": 50,
                                    "status": "downloading", "downloadId": "ONE", "quality": Q("WEBDL-1080p"), "added": ago(1)}]})
    assert [s["upgrade"]["new_size"] for s in steps(authed, type="series", tvdb=371980) if s["key"] == "downloading"] == [100]  # on its own, so the size is its own
    get(f"{S}/queue", pack)
    eps = authed.get(f"/api/apps/{iid}/library/7/episodes").json()
    assert [(e["quality"], e["download"]["quality"]) for e in eps] == [("HDTV-720p", "WEBDL-1080p"), (None, "WEBDL-1080p")]


@respx.mock
def test_an_upgrade_is_one_line_in_recent_activity(authed):
    old = {"eventType": "movieFileDeleted", "date": ago(3), "data": {"reason": "Upgrade"}, "quality": Q("WEBDL-1080p")}
    new = {"eventType": "downloadFolderImported", "date": ago(2.7), "downloadId": "NEW", "quality": Q("Bluray-2160p")}  # copying took 18 minutes
    radarr(authed, queue=False, history=[new, old])
    (e,) = authed.get("/api/activity").json()["events"]
    assert e["kind"] == "upgraded" and e["detail"].startswith("WEBDL-1080p → Bluray-2160p") and e["ts"] == new["date"]
    last = next(s for s in movie_steps(authed) if s["key"] == "imported")
    assert last["title"] == "Imported as an upgrade"


@respx.mock
def test_an_upgrade_still_being_copied_does_not_look_like_a_loss(authed):
    radarr(authed, queue=False, history=[
        {"eventType": "movieFileDeleted", "date": ago(0.1), "data": {"reason": "Upgrade"}, "quality": Q("WEBDL-1080p")},
        {"eventType": "downloadFolderImported", "date": ago(50), "quality": Q("WEBDL-1080p")}])
    got = authed.get("/api/activity").json()["events"]
    assert [(e["kind"], e["detail"]) for e in got][0] == ("replacing", "The WEBDL-1080p file, to make room for an upgrade") and got[1]["kind"] == "imported"


@respx.mock
def test_a_file_someone_deleted_is_not_an_upgrade(authed):
    radarr(authed, queue=False, history=[
        {"eventType": "downloadFolderImported", "date": ago(1), "quality": Q("Bluray-2160p")},
        {"eventType": "movieFileDeleted", "date": ago(1.1), "data": {"reason": "Manual"}, "quality": Q("WEBDL-1080p")}])
    assert [e["kind"] for e in authed.get("/api/activity").json()["events"]] == ["imported", "deleted"]


@respx.mock
@pytest.mark.parametrize("queue,state,title,importing", [
    ({"sizeleft": 0, "status": "completed", "trackedDownloadState": "importing"}, "active", "Importing", True),
    ({"sizeleft": 0, "status": "completed", "trackedDownloadState": "importPending"}, "waiting", "Downloaded · waiting to import", True),
    ({"sizeleft": 0, "status": "downloading"}, "active", "Importing", True),  # Radarr hasn't noticed yet that it's all there
    ({}, "active", "Downloading", False),
    ({"status": "queued"}, "waiting", "Queued in download client", False)])
def test_a_finished_download_is_importing_not_downloading(authed, queue, state, title, importing):
    radarr(authed, **queue)
    step = next(s for s in movie_steps(authed) if s["key"] == "downloading")
    assert (step["state"], step["title"], step["importing"]) == (state, title, importing)
    item = authed.get("/api/journeys").json()["items"][0]
    assert (item["state"], item["importing"]) == (state, importing)
    assert authed.get("/api/journeys/library", params={"type": "movie"}).json()["items"][0]["journey"]["importing"] is importing
