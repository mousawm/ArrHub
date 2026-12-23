"""Where the Media journey board says a title is, and which section it belongs in."""
import httpx
import pytest
import respx
from datetime import datetime, timedelta, timezone

from app.services import crossapp

from test_crossapp import SE, add

S = "http://10.0.0.4:8989/api/v3"
R = "http://10.0.0.5:7878/api/v3"
SHOW = {"title": "Severance", "year": 2022, "tvdbId": 371980, "images": []}
MOVIE = {"title": "Dune", "year": 2021, "tmdbId": 438631, "images": []}
NOW = datetime.now(timezone.utc)


def ago(hours: float) -> str:
    return (NOW - timedelta(hours=hours)).isoformat()


@pytest.fixture(autouse=True)
def fresh():
    from app.services.poller import poller
    def reset():
        crossapp.clear_activity_cache()
        poller.memo.clear()
        poller.cache.clear()
    reset()
    yield
    reset()


def sonarr(authed, history=(), queue=()):
    add(authed, type="sonarr", name="Sonarr", host="10.0.0.4", port=8989, credentials={"api_key": "k"})
    ep = lambda n: {"seasonNumber": 2, "episodeNumber": n}  # noqa: E731
    respx.get(f"{S}/history").mock(return_value=httpx.Response(200, json={"records": [
        {"eventType": kind, "date": ago(h), "seriesId": 7, "episodeId": 500 + n, "series": SHOW, "episode": ep(n), "data": {}} for kind, n, h in history]}))
    respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {"id": 90 + n, "seriesId": 7, "episodeId": 500 + n, "series": SHOW, "episode": ep(n), "title": f"Severance.S02E0{n}", "size": 100, "sizeleft": 100 - done,
         "status": "downloading", "downloadClient": "qBit", "added": ago(h), **extra} for n, done, h, extra in queue]}))
    respx.get(f"{S}/series").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{S}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))


def seerr(authed, *requests, path="tv/95396", body={"name": "Severance", "firstAirDate": "2022-02-18"}):
    add(authed, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"})
    respx.get(f"{SE}/request").mock(return_value=httpx.Response(200, json={"results": [{"id": n, **r} for n, r in enumerate(requests, 1)]}))
    respx.get(f"{SE}/{path}").mock(return_value=httpx.Response(200, json=body))
    respx.get(f"{SE}/settings/logs").mock(return_value=httpx.Response(200, json={"results": []}))


def tv(status, created, updated=None, media=4):
    return {"type": "tv", "status": status, "createdAt": ago(created), "updatedAt": ago(updated or created), "media": {"tmdbId": 95396, "tvdbId": 371980, "status": media}}


def radarr(authed, history=(), queue=(), name="Radarr", host="10.0.0.5", files=False):
    R = f"http://{host}:7878/api/v3"
    add(authed, type="radarr", name=name, host=host, port=7878, credentials={"api_key": "k"})
    respx.get(f"{R}/history").mock(return_value=httpx.Response(200, json={"records": [
        {"eventType": kind, "date": ago(h), "movieId": 4, "movie": MOVIE, "data": {}} for kind, h in history]}))
    respx.get(f"{R}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {"id": 9, "movieId": 4, "movie": MOVIE, "title": "Dune.2021", "size": 100, "sizeleft": 0, "status": "completed", "added": ago(h), **extra} for h, extra in queue]}))
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 4, **MOVIE, "monitored": True, "hasFile": True}] if files else []))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))


def board(authed):
    r = authed.get("/api/journeys").json()
    assert not r["errors"], r["errors"]
    return r


def only(authed):
    items = board(authed)["items"]
    assert len(items) == 1
    return items[0]


@respx.mock
def test_an_imported_episode_does_not_hide_one_still_downloading(authed):
    sonarr(authed, [("downloadFolderImported", 4, 1), ("grabbed", 5, 3), ("grabbed", 4, 3)], [(5, 40, 3, {})])
    i = only(authed)
    assert (i["stage"], i["state"], i["group"], i["progress"]) == ("downloading", "active", "moving", 40.0)
    assert i["reached"] == ["grabbed", "downloading"]  # not "imported": that was another episode


@respx.mock
def test_a_failure_after_an_import_needs_attention(authed):
    sonarr(authed, [("downloadFailed", 5, 1), ("downloadFolderImported", 4, 2), ("grabbed", 5, 3), ("grabbed", 4, 3)])
    i = only(authed)
    assert (i["stage"], i["state"], i["group"]) == ("downloading", "failed", "attention")


@respx.mock
def test_a_new_grab_after_an_older_import_starts_over(authed):
    sonarr(authed, [("grabbed", 5, 0.1), ("downloadFolderImported", 4, 48), ("grabbed", 4, 50)])
    i = only(authed)
    assert (i["stage"], i["group"]) == ("grabbed", "moving")  # just grabbed: the queue may not list it yet


@respx.mock
def test_a_grab_that_vanished_needs_attention(authed):
    sonarr(authed, [("grabbed", 5, 5)])
    i = only(authed)
    assert (i["stage"], i["state"], i["group"]) == ("grabbed", "waiting", "attention")
    assert i["detail"].startswith("S02E05 · Sonarr grabbed it, but it left the download queue without being imported.")


@respx.mock
@pytest.mark.parametrize("history", [
    [("downloadFolderImported", 6, 1), ("grabbed", 6, 2), ("downloadFailed", 5, 4), ("grabbed", 5, 6)],
    [("downloadFolderImported", 6, 1), ("grabbed", 6, 2), ("grabbed", 5, 6)]])
def test_a_later_episode_arriving_does_not_hide_a_stuck_one(authed, history):
    sonarr(authed, history)
    i = only(authed)
    assert i["group"] == "attention" and i["detail"].startswith("S02E05")


@respx.mock
@pytest.mark.parametrize("dropped", [[("grabbed", 5)], [("downloadIgnored", 4), ("grabbed", 5)], [("downloadFailed", 4), ("grabbed", 5)]])
def test_a_dropped_upgrade_leaves_the_movie_in_the_library(authed, dropped):
    radarr(authed, [*dropped, ("downloadFolderImported", 200), ("grabbed", 201)])
    i = only(authed)
    assert (i["stage"], i["group"]) == ("imported", "finished")


@respx.mock
def test_a_dropped_upgrade_of_a_movie_whose_import_is_out_of_sight(authed):
    radarr(authed, [("grabbed", 5)], files=True)
    assert only(authed)["group"] == "finished"


@respx.mock
def test_an_ignored_download_is_not_followed_or_listed_as_activity(authed):
    radarr(authed, [("downloadIgnored", 4), ("grabbed", 5)])
    assert board(authed)["items"] == []
    assert [e["kind"] for e in authed.get("/api/activity").json()["events"]] == ["grabbed"]


@respx.mock
def test_one_radarr_importing_does_not_hide_the_other_still_downloading(authed):
    radarr(authed, [("downloadFolderImported", 1), ("grabbed", 3)])
    radarr(authed, [("grabbed", 3)], [(3, {"sizeleft": 60, "status": "downloading"})], name="Radarr 4K", host="10.0.0.15")
    i = only(authed)
    assert (i["stage"], i["state"], i["progress"], i["app"]["name"]) == ("downloading", "active", 40.0, "Radarr 4K")


@respx.mock
def test_several_downloads_show_the_one_that_is_stuck(authed):
    bad = {"trackedDownloadStatus": "warning", "statusMessages": [{"title": "x", "messages": ["No files found are eligible for import"]}]}
    sonarr(authed, [], [(4, 40, 2, {}), (5, 100, 3, bad), (6, 10, 1, {})])
    i = only(authed)
    assert (i["state"], i["group"], i["progress"]) == ("failed", "attention", 50.0)
    assert i["detail"].startswith("3 episodes · 1 needs attention") and "Sonarr found no video it could import" in i["detail"]
    assert i["href"].endswith("queue?id=95")


@respx.mock
def test_a_movie_imported_while_still_listed_in_the_queue_is_finished(authed):
    radarr(authed, [("downloadFolderImported", 0.1), ("grabbed", 3)], [(3, {})])
    i = only(authed)
    assert (i["stage"], i["state"], i["group"]) == ("imported", "done", "finished")


@respx.mock
def test_requests_without_a_download_yet(authed):
    add(authed, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"})
    req = lambda n, status, media: {"id": n, "type": "movie", "status": status, "createdAt": ago(5), "updatedAt": ago(4), "media": {"tmdbId": n, "status": media}}  # noqa: E731
    respx.get(f"{SE}/request").mock(return_value=httpx.Response(200, json={"results": [req(1, 1, 2), req(2, 3, 1), req(3, 2, 3), req(4, 2, 5)]}))
    for n, t in enumerate(["Asked", "Declined", "Approved", "Available"], 1):
        respx.get(f"{SE}/movie/{n}").mock(return_value=httpx.Response(200, json={"title": t, "releaseDate": "2021-01-01"}))
    r = board(authed)
    got = {i["title"]: (i["stage"], i["state"], i["group"]) for i in r["items"]}
    assert got == {"Asked": ("requested", "waiting", "moving"), "Declined": ("approved", "failed", "finished"),
                   "Approved": ("approved", "done", "moving"), "Available": ("imported", "done", "finished")}
    assert [i["group"] for i in r["items"]] == ["moving", "moving", "finished", "finished"]  # what's still going on comes first


@respx.mock
@pytest.mark.parametrize("requests, want", [
    ([tv(1, 2), tv(2, 90, 89)], ("requested", "waiting", "moving")),  # next season asked for while part of the show is here
    ([tv(2, 2, 1)], ("approved", "done", "moving")),  # next season approved, nothing grabbed yet
    ([tv(5, 50, media=4)], ("imported", "done", "finished")),
    ([tv(5, 50, media=7)], ("requested", "done", "finished")),  # completed, then deleted: nobody is waiting for approval
    ([tv(4, 5, media=1)], ("requested", "failed", "attention"))])
def test_where_a_request_stands(authed, requests, want):
    seerr(authed, *requests)
    i = only(authed)
    assert (i["stage"], i["state"], i["group"]) == want


@respx.mock
def test_requests_next_to_episodes(authed):
    sonarr(authed, [("downloadFolderImported", 5, 3), ("grabbed", 5, 4)])
    seerr(authed, tv(1, 20), tv(2, 30, 29))
    assert only(authed)["stage"] == "requested"  # still waiting for approval, whatever arrived since


@respx.mock
def test_an_approved_request_is_answered_by_the_import(authed):
    sonarr(authed, [("downloadFolderImported", 5, 3), ("grabbed", 5, 4)])
    seerr(authed, tv(2, 30, 29))
    i = only(authed)
    assert (i["stage"], i["group"], i["detail"]) == ("imported", "finished", "S02E05")
    assert i["reached"] == ["requested", "approved", "grabbed", "imported"]


@respx.mock
def test_the_title_page_gets_a_link_to_import_a_blocked_download(authed):
    bad = {"trackedDownloadStatus": "warning", "trackedDownloadState": "importPending", "downloadId": "AB/C"}
    radarr(authed, [], [(3, bad)])
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 4, **MOVIE, "monitored": True, "hasFile": False}]))
    respx.get(f"{R}/history/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{R}/command").mock(return_value=httpx.Response(200, json=[]))
    steps = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()["steps"]
    dl = next(s for s in steps if s["key"] == "downloading")
    assert dl["state"] == "failed" and dl["manual_import"].endswith("/manual-import?downloadId=AB%2FC")
    assert dl["queue"]["download_id"] == "AB/C" and dl["queue"]["media_title"] and dl["queue"]["delayed"] is False


@respx.mock
def test_steps_are_only_the_ones_your_apps_report(authed):
    radarr(authed, [("grabbed", 1)])
    baz = add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    assert baz
    # Bazarr's history doesn't say which title it belongs to, so it isn't asked; without Seerr there's nothing to request
    assert [s["key"] for s in board(authed)["stages"]] == ["grabbed", "downloading", "imported"]
