from types import SimpleNamespace

import httpx
import pytest
import respx

from app.services import crossapp

R = "http://10.0.0.5:7878/api/v3"
SE = "http://10.0.0.6:5055/api/v1"
Q = "http://10.0.0.7:8080/api/v2"
J = "http://10.0.0.8:8096"
B = "http://10.0.0.9:6767/api"

MOVIE = {"id": 4, "title": "Dune", "year": 2021, "tmdbId": 438631, "imdbId": "tt1160419", "monitored": True, "hasFile": True,
         "images": [{"coverType": "poster", "url": "/MediaCover/4/poster.jpg"}], "added": "2024-01-01T00:00:00Z", "sizeOnDisk": 5}


def add(c, **kw):
    r = c.post("/api/integrations", json=kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def setup_apps(c):
    return {
        "radarr": add(c, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"}),
        "seerr": add(c, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"}),
        "qbit": add(c, type="qbittorrent", name="qBit", host="10.0.0.7", port=8080, credentials={"username": "u", "password": "p"}),
        "jelly": add(c, type="jellyfin", name="Jellyfin", host="10.0.0.8", port=8096, credentials={"api_key": "k"}),
        "bazarr": add(c, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"}),
    }


def mock_radarr(queue=None):
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[MOVIE, {"id": 5, "title": "Arrival", "year": 2016, "tmdbId": 329865}]))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{R}/history/movie").mock(return_value=httpx.Response(200, json=[
        {"eventType": "grabbed", "date": "2024-01-02T10:00:00Z", "downloadId": "ABC", "data": {"indexer": "NZBgeek", "downloadClientName": "qBit"},
         "quality": {"quality": {"name": "Bluray-1080p"}}},
        {"eventType": "downloadFolderImported", "date": "2024-01-02T11:00:00Z", "data": {"importedPath": "/m/Dune/Dune.mkv"}}]))
    respx.get(f"{R}/queue").mock(return_value=httpx.Response(200, json={"totalRecords": len(queue or []), "records": queue or []}))


@respx.mock
def test_timeline_links_every_app(authed):
    ids = setup_apps(authed)
    mock_radarr([{"id": 77, "movieId": 4, "title": "Dune.2021.2160p", "movie": {"title": "Dune"}, "size": 100, "sizeleft": 40,
                  "status": "downloading", "downloadId": "ABC", "protocol": "torrent", "downloadClient": "qBit"}])
    respx.get(f"{SE}/movie/438631").mock(return_value=httpx.Response(200, json={
        "title": "Dune", "releaseDate": "2021-09-15", "posterPath": "/abc.jpg", "externalIds": {"imdbId": "tt1160419"},
        "mediaInfo": {"status": 5, "requests": [{"id": 1, "status": 2, "requestedBy": {"displayName": "Mona"},
                                                 "modifiedBy": {"displayName": "admin"}, "createdAt": "2024-01-01T09:00:00Z"}]}}))
    respx.post(f"{Q}/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.get(f"{Q}/transfer/info").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
    respx.get(f"{Q}/torrents/categories").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{Q}/torrents/info").mock(return_value=httpx.Response(200, json=[{"hash": "abc", "name": "Dune.2021.2160p", "state": "downloading", "progress": 0.6}]))
    respx.get(f"{J}/Items").mock(return_value=httpx.Response(200, json={"Items": [
        {"Id": "j1", "Name": "Dune", "Type": "Movie", "ProductionYear": 2021, "ProviderIds": {"Tmdb": "438631"}, "UserData": {"PlayCount": 2}}]}))
    respx.get(f"{B}/movies").mock(return_value=httpx.Response(200, json={"data": [{"subtitles": [{"name": "English", "path": "/x.srt"}],
                                                                                    "missing_subtitles": [{"name": "Arabic"}]}]}))
    respx.get(f"{B}/providers").mock(return_value=httpx.Response(200, json={"data": [
        {"name": "podnapisi", "status": "Good", "retry": "-"}, {"name": "opensubtitlescom", "status": "DownloadLimitExceeded", "retry": "in 3 hours"}]}))
    r = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631})
    assert r.status_code == 200, r.text
    t = r.json()
    keys = [s["key"] for s in t["steps"]]
    assert keys[0] == "requested" and "grabbed" in keys and "imported" in keys and "available" in keys and "subtitles" in keys
    byk = {s["key"]: s for s in t["steps"]}
    assert byk["requested"]["state"] == "done" and "Mona" in byk["requested"]["detail"]
    assert byk["grabbed"]["title"] == "Grabbed from NZBgeek"
    dl = [s for s in t["steps"] if s["key"] == "downloading"]
    assert any(s["href"] == f"/app/{ids['qbit']}/queue?id=abc" for s in dl) and any(s["href"] == f"/app/{ids['radarr']}/queue?id=77" for s in dl)
    assert [s["download"] for s in dl if "download" in s] == [{"id": "abc", "name": "Dune.2021.2160p", "paused": False}]
    assert [s["queue"]["id"] for s in dl if "queue" in s] == [77] and "request_id" not in byk["requested"]  # already approved
    assert byk["available"]["detail"] == "Ready to play" and "plays" not in byk["available"] and byk["available"]["external"].startswith("http://10.0.0.8:8096/web/")
    # Arabic is missing but Bazarr isn't searching: outstanding, not "in progress"
    assert byk["subtitles"]["state"] == "waiting" and "Arabic" in byk["subtitles"]["detail"]
    assert [r["why"] for r in byk["subtitles"]["reasons"]] == ["Bazarr paused opensubtitlescom (retry in 3 hours). The daily limit of your account there is used up."]
    assert t["meta"]["poster"] == f"/api/integrations/{ids['seerr']}/image?path=/t/p/w342/abc.jpg" or t["meta"]["poster"].startswith(f"/api/integrations/{ids['seerr']}/image")
    assert t["errors"] == []


@respx.mock
def test_timeline_in_progress_only_while_apps_are_working(authed):
    setup_apps(authed)
    mock_radarr()
    respx.get(f"{SE}/movie/438631").mock(return_value=httpx.Response(200, json={"title": "Dune", "mediaInfo": {"requests": [
        {"id": 1, "status": 1, "requestedBy": {"displayName": "Mona"}, "createdAt": "2024-01-01T09:00:00Z"}]}}))
    respx.get(f"{R}/command").mock(return_value=httpx.Response(200, json=[
        {"id": 9, "name": "MoviesSearch", "status": "started", "body": {"movieIds": [4]}, "started": "2024-01-03T00:00:00Z"},
        {"id": 8, "name": "MoviesSearch", "status": "started", "body": {"movieIds": [5]}}]))
    respx.get(f"{B}/movies").mock(return_value=httpx.Response(200, json={"data": [{"subtitles": [], "missing_subtitles": [{"name": "Arabic"}]}]}))
    respx.get(f"{B}/system/jobs").mock(return_value=httpx.Response(200, json={"data": [
        {"job_id": 3, "job_name": "Searching subtitles", "status": "running", "progress_message": "Dune (2021)",
         "progress_value": 1, "progress_max": 4, "is_progress": True}]}))
    respx.get(f"{B}/system/tasks").mock(return_value=httpx.Response(200, json={"data": []}))
    respx.get(f"{B}/providers").mock(return_value=httpx.Response(500))  # a nicety: without it the step still works
    t = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()
    byk = {s["key"]: s for s in t["steps"]}
    assert byk["requested"]["state"] == "waiting"  # awaiting approval is not work in progress
    searching = [s for s in t["steps"] if s["key"] == "grabbed" and s["state"] == "active"]
    assert searching and searching[0]["title"] == "Searching indexers"
    assert byk["subtitles"]["state"] == "active" and byk["subtitles"]["progress"] == 25 and "Searching now" in byk["subtitles"]["detail"]
    # Bazarr finishes: the step drops back to waiting
    respx.get(f"{B}/system/jobs").mock(return_value=httpx.Response(200, json={"data": []}))
    t = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()
    assert {s["key"]: s for s in t["steps"]}["subtitles"]["state"] == "waiting"


@respx.mock
def test_timeline_degrades_per_app(authed):
    add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    add(authed, type="jellyfin", name="Jellyfin", host="10.0.0.8", port=8096, credentials={"api_key": "k"})
    mock_radarr()
    respx.get(f"{J}/Items").mock(return_value=httpx.Response(401))
    t = authed.get("/api/timeline", params={"type": "movie", "title": "Dune", "year": 2021}).json()
    assert [e["name"] for e in t["errors"]] == ["Jellyfin"]
    unknown = next(s for s in t["steps"] if s["key"] == "available" and s["state"] == "unknown")
    assert unknown["reasons"][0]["why"] == t["errors"][0]["reasons"][0]["why"] == "The login or API key was refused."
    assert any(s["key"] == "imported" and s["state"] == "done" for s in t["steps"])
    # No Seerr configured -> no "requested" step at all
    assert not any(s["key"] == "requested" for s in t["steps"])


def test_timeline_requires_identity(authed):
    assert authed.get("/api/timeline", params={"type": "movie"}).status_code == 422
    assert authed.get("/api/timeline", params={"type": "movie", "imdb": "nope"}).status_code == 422


@respx.mock
def test_search_grouped_with_links(authed):
    ids = setup_apps(authed)
    mock_radarr()
    respx.get(f"{SE}/search").mock(return_value=httpx.Response(200, json={"results": [
        {"mediaType": "movie", "id": 438631, "title": "Dune", "releaseDate": "2021-09-15"}, {"mediaType": "person", "id": 1}]}))
    respx.post(f"{Q}/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.get(f"{Q}/torrents/info").mock(return_value=httpx.Response(200, json=[{"hash": "abc", "name": "Dune.2021", "state": "uploading", "progress": 1}]))
    respx.get(f"{Q}/transfer/info").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
    respx.get(f"{Q}/torrents/categories").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{J}/Items").mock(side_effect=httpx.ConnectError("refused"))
    r = authed.get("/api/search", params={"q": "dune"}).json()
    groups = {g["app"]["type"]: g for g in r["groups"]}
    assert groups["radarr"]["items"][0]["href"] == f"/app/{ids['radarr']}/library?item=4"
    assert groups["radarr"]["items"][0]["timeline"]["tmdb"] == 438631
    assert groups["seerr"]["items"][0]["external"] == "http://10.0.0.6:5055/movie/438631" and len(groups["seerr"]["items"]) == 1
    assert groups["qbittorrent"]["items"][0]["href"] == f"/app/{ids['qbit']}/queue?id=abc"
    assert [e["name"] for e in r["errors"]] == ["Jellyfin"]
    assert authed.get("/api/search", params={"q": "d"}).status_code == 422


@respx.mock
def test_activity_merged_sorted(authed):
    crossapp.clear_activity_cache()
    add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    add(authed, type="jellyfin", name="Jellyfin", host="10.0.0.8", port=8096, credentials={"api_key": "k"})
    respx.get(f"{R}/history").mock(return_value=httpx.Response(200, json={"records": [
        {"eventType": "grabbed", "date": "2024-01-02T10:00:00Z", "movieId": 4, "movie": {"title": "Dune", "year": 2021, "tmdbId": 438631}, "data": {}},
        {"eventType": "downloadIgnored", "date": "2024-01-03T10:00:00Z", "movieId": 4}]}))
    respx.get(f"{J}/System/ActivityLog/Entries").mock(return_value=httpx.Response(200, json={"Items": [
        {"Type": "VideoPlayback", "Date": "2024-01-04T10:00:00Z", "Name": "Mona is playing Dune"},
        {"Type": "SessionStarted", "Date": "2024-01-05T10:00:00Z", "Name": "login"}]}))
    ev = authed.get("/api/activity").json()["events"]
    assert [(e["kind"], e["app"]["type"]) for e in ev] == [("playing", "jellyfin"), ("grabbed", "radarr")]
    assert ev[1]["timeline"]["tmdb"] == 438631 and ev[1]["href"].endswith("/library?item=4")


@respx.mock
def test_journeys_place_each_title_at_its_furthest_stage(authed):
    from datetime import datetime, timedelta, timezone
    from app.services.poller import poller
    crossapp.clear_activity_cache()
    poller.memo.clear()
    now = datetime.now(timezone.utc)
    ago = lambda h: (now - timedelta(hours=h)).isoformat()  # noqa: E731
    ids = {"radarr": add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"}),
           "seerr": add(authed, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"}),
           "jelly": add(authed, type="jellyfin", name="Jellyfin", host="10.0.0.8", port=8096, credentials={"api_key": "k"})}
    jelly_log = respx.get(f"{J}/System/ActivityLog/Entries").mock(return_value=httpx.Response(200, json={"Items": []}))
    dune = {"title": "Dune", "year": 2021, "tmdbId": 438631, "images": [{"coverType": "poster", "url": "/MediaCover/4/poster.jpg"}]}
    respx.get(f"{R}/history").mock(return_value=httpx.Response(200, json={"records": [
        {"eventType": "downloadFolderImported", "date": ago(3), "movieId": 4, "movie": dune, "data": {}},
        {"eventType": "grabbed", "date": ago(5), "movieId": 4, "movie": dune, "data": {"indexer": "NZBgeek"}},
        {"eventType": "grabbed", "date": ago(1), "movieId": 6, "movie": {"title": "Arrival", "year": 2016, "tmdbId": 329865}, "data": {}},
        {"eventType": "grabbed", "date": ago(24 * 60), "movieId": 7, "movie": {"title": "Old", "tmdbId": 1}, "data": {}}]}))
    respx.get(f"{R}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {"id": 9, "movieId": 6, "title": "Arrival.2016.1080p", "movie": {"title": "Arrival", "year": 2016, "tmdbId": 329865},
         "size": 100, "sizeleft": 25, "status": "downloading", "downloadClient": "qBit", "added": ago(1)}]}))
    respx.get(f"{SE}/request").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 1, "type": "movie", "status": 2, "createdAt": ago(6), "updatedAt": ago(5.5), "requestedBy": {"displayName": "Mona"},
         "modifiedBy": {"displayName": "admin"}, "media": {"tmdbId": 438631, "status": 5}},
        {"id": 2, "type": "tv", "status": 1, "createdAt": ago(2), "requestedBy": {"displayName": "Sam"}, "media": {"tmdbId": 1399, "tvdbId": 121361, "status": 2}}]}))
    respx.get(f"{SE}/movie/438631").mock(return_value=httpx.Response(200, json={"title": "Dune", "releaseDate": "2021-09-15", "posterPath": "/d.jpg"}))
    respx.get(f"{SE}/tv/1399").mock(return_value=httpx.Response(200, json={"name": "Game of Thrones", "firstAirDate": "2011-04-17"}))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    # Arrival's events carry no poster; the library has it, with a remote URL only, so the app's own cover is used
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[
        {"id": 6, "title": "Arrival", "year": 2016, "tmdbId": 329865, "images": [{"coverType": "poster", "remoteUrl": "https://image.tmdb.org/a.jpg",
                                                                                "url": "https://image.tmdb.org/a.jpg"}]}]))
    r = authed.get("/api/journeys").json()
    by = {i["title"]: i for i in r["items"]}
    assert set(by) == {"Dune", "Arrival", "Game of Thrones"}  # "Old" is outside the window
    # playback is per user, so it isn't part of a journey: Dune ends in the library and Jellyfin isn't even asked
    assert by["Dune"]["stage"] == "imported" and {"requested", "approved", "grabbed", "imported"} == set(by["Dune"]["reached"])
    assert not jelly_log.called and "watched" not in [s["key"] for s in r["stages"]]
    assert by["Dune"]["image"].startswith(f"/api/integrations/{ids['seerr']}/image") or by["Dune"]["image"].startswith(f"/api/integrations/{ids['radarr']}/image")
    assert by["Arrival"]["stage"] == "downloading" and by["Arrival"]["state"] == "active" and by["Arrival"]["progress"] == 75.0
    assert by["Arrival"]["href"] == f"/app/{ids['radarr']}/queue?id=9"
    assert by["Arrival"]["image"] == f"/api/integrations/{ids['radarr']}/image?path=/MediaCover/6/poster-250.jpg"
    assert by["Game of Thrones"]["stage"] == "requested" and by["Game of Thrones"]["state"] == "waiting" and by["Game of Thrones"]["ref"]["tvdb"] == 121361
    assert [s["key"] for s in r["stages"]][0] == "requested"


def test_steps_carry_what_can_be_done_about_them():
    from app.services.crossapp import _client_ref, _lingarr_step
    assert _client_ref({"id": "a", "name": "x", "state": "pausedDL", "group": "paused"}, "waiting") == {"download": {"id": "a", "name": "x", "paused": True}}
    assert _client_ref({"id": "a", "name": "x", "state": "uploading", "group": "seeding"}, "done") == {}
    assert _client_ref({"id": "a", "name": "x", "group": "error"}, "failed") == {}  # only in SABnzbd's history
    row = SimpleNamespace(id=6, name="Lingarr", type="lingarr")
    jobs = [{"id": 9, "status": "failed", "target": "ar"}, {"id": 8, "status": "failed", "target": "ar"}, {"id": 7, "status": "completed", "target": "fr"}]
    t = {"media": None, "jobs": jobs, "targets": [{"code": "ar", "name": "Arabic"}]}
    assert _lingarr_step(row, t, "Dune")["failed_jobs"] == [{"id": 9, "target": "Arabic"}]


def test_a_newer_request_settles_a_declined_one():
    from app.services.crossapp import _standing_requests
    old = {"id": 1, "status": "declined", "is4k": False, "created_at": "2026-11-05T09:00:00Z"}
    new = {"id": 2, "status": "approved", "is4k": False, "created_at": "2026-12-18T09:00:00Z"}
    uhd = {"id": 3, "status": "declined", "is4k": True, "created_at": "2026-11-06T09:00:00Z"}
    assert _standing_requests([new, old], "movie") == [(new, "declined")]
    assert _standing_requests([old, uhd, new], "movie") == [(uhd, None), (new, "declined")]  # 4K is asked for on its own
    assert [q for q, _ in _standing_requests([{**new, "created_at": "2026-10-01T09:00:00Z"}, old], "movie")][-1] == old  # declined last: that's the answer
    assert _standing_requests([old, new], "series") == [(old, None), (new, None)]  # may be for another season


@respx.mock
@pytest.mark.parametrize("media,state,says", [
    ({"Path": "/coming/Dune.mp4", "MediaSources": [{"Size": 5 * 1024**2}]}, "pending", "/coming/Dune.mp4 (5 MB)"),
    ({"LocationType": "Virtual"}, "pending", "isn't the real thing"),
    ({"Path": "/other/Dune.mkv", "MediaSources": [{"Size": 9000 * 1024**2}]}, "done", "/other/Dune.mkv (9,000 MB)"),
])
def test_listed_in_jellyfin_while_radarr_has_no_file(authed, media, state, says):
    from app.services.poller import poller
    setup_apps(authed)
    poller.memo.clear()  # Radarr's library is remembered for a minute, also from the test before
    mock_radarr()
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 4, "title": "Dune", "tmdbId": 438631, "year": 2021, "monitored": True, "hasFile": False}]))
    respx.get(f"{R}/history/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{SE}/movie/438631").mock(return_value=httpx.Response(200, json={"title": "Dune", "mediaInfo": {"requests": [
        {"id": 1, "status": 3, "modifiedBy": {"displayName": "admin"}, "createdAt": "2024-01-01T09:00:00Z"},
        {"id": 2, "status": 2, "modifiedBy": {"displayName": "admin"}, "createdAt": "2024-02-01T09:00:00Z"}]}}))
    respx.get(f"{J}/Items").mock(return_value=httpx.Response(200, json={"Items": [{"Id": "j1", "Name": "Dune", "Type": "Movie", "ProviderIds": {"Tmdb": "438631"}, **media}]}))
    steps = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()["steps"]
    asked = [s for s in steps if s["key"] == "requested"]
    assert [s["state"] for s in asked] == ["done"] and asked[0]["detail"].endswith("an earlier request was declined")
    here = next(s for s in steps if s["key"] == "available")
    assert here["state"] == state and says in here["detail"] and "Radarr has no file for it" in here["detail"]
    assert next(s for s in steps if s["key"] == "grabbed")["title"] == "Waiting for a release"


@pytest.mark.parametrize("d,state,says", [
    ({"progress": 0.0, "size": 52.7 * 1024**3, "seeds_total": 0, "peers_total": 88, "name": "Pack"}, "waiting", "0% of 52.7 GB · 0 seeders, 88 still downloading it"),
    ({"progress": 40.0, "size": 2 * 1024**3, "dl_speed": 5 * 1024**2, "eta": 5400, "seeds_total": 1, "peers_total": 0}, "active", "40% of 2.0 GB · 5.0 MB/s · 1 h 30 min left · 1 seeder, 0 still downloading it"),
    ({"progress": 40.0, "dl_speed": 0, "eta": 8640000, "seeds_total": -1, "peers_total": -1}, "active", "40%"),
    ({"progress": 10.0, "time_left": "0:12:33", "dl_speed": None}, "active", "10% · 0:12:33 left"),
    ({"progress": 100.0, "size": 1024**2, "seeds_total": 5, "peers_total": 5, "name": "x"}, "done", "100% of 1 MB"),
])
def test_how_a_download_is_doing(d, state, says):
    assert crossapp._client_says(d, state) == says


@respx.mock
@pytest.mark.parametrize("other,has_file,why,fix", [
    ("downloading", False, "Another copy is on its way.", "Remove this one once the other is in your library."),
    ("stalled", False, "", "Block this release"),
    ("stalled", True, "You already have a file for it.", "Remove this one if you're happy"),
])
def test_a_stuck_copy_says_what_to_do_with_it(authed, other, has_file, why, fix):
    from app.services.poller import poller

    class Client:
        async def aclose(self):
            pass

        async def find_download(self, did):
            if did == "GOOD":
                return {"id": "good", "group": other, "label": other.title(), "progress": 60.0, "size": 2 * 1024**3, "state": "x", "name": "Dune.B", "reasons": [], "in_line": []}
            return {"id": "bad", "group": "queued", "label": "Stuck", "stuck": True, "progress": 99.9, "size": 3 * 1024**3, "size_left": 3 * 1024**2, "seeds_total": 0, "peers_total": 129,
                    "state": "queuedDL", "name": "Dune.A", "reasons": [], "in_line": [{"why": "Nobody has it.", "fix": "Block this release", "said": None}]}

    setup_apps(authed)
    poller.memo.clear()
    mock_radarr([{"id": n, "movieId": 4, "title": f"Dune.{d}", "movie": {"title": "Dune", "hasFile": has_file}, "size": 100, "sizeleft": 1, "status": s, "downloadId": d, "protocol": "torrent"}
                 for n, d, s in ((1, "BAD", "queued"), (2, "GOOD", "downloading"))])
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 4, "title": "Dune", "tmdbId": 438631, "year": 2021, "monitored": True, "hasFile": has_file}]))
    real = crossapp._connector
    crossapp._connector = lambda row: Client() if row.type == "qbittorrent" else real(row)
    try:
        steps = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()["steps"]
    finally:
        crossapp._connector = real
    bad = next(s for s in steps if s.get("download_id") == "BAD" and not s.get("queue"))
    assert (bad["title"], bad["state"], bad["detail"]) == ("Stuck at 99.9% in qBit", "waiting", "3 MB of 3.0 GB missing · 0 seeders, 129 still downloading it")
    assert bad["reasons"][0]["why"] == f"Nobody has it. {why}".strip() and bad["reasons"][0]["fix"].startswith(fix)


@pytest.mark.parametrize("states,shown", [(["active", "waiting"], 0), (["waiting", "active"], 1), (["failed", "waiting"], 1), (["active", "failed"], 1), (["waiting", "waiting"], 0)])
def test_the_copy_that_moves_speaks_for_a_movie_grabbed_twice(states, shown):
    live = [{"stage": "downloading", "live": True, "state": s, "ts": f"2026-01-0{n + 1}T00:00:00Z", "n": n, "importing": n == 0} for n, s in enumerate(states)]
    _, cur, group = crossapp._unit_now(live, "2025-01-01T00:00:00Z")
    assert cur["n"] == shown and group == ("attention" if cur["state"] == "failed" else "moving")


@respx.mock
def test_a_season_pack_is_asked_about_once(authed):
    asked = []

    class Client:
        async def aclose(self):
            pass

        async def find_download(self, did):
            asked.append(did)
            return {"id": "abc", "group": "queued", "label": "Queued", "progress": 0, "state": "queuedDL", "name": "Pack", "reasons": [], "in_line": [{"why": "w", "fix": "f", "said": None}]}

    setup_apps(authed)
    from app.services.poller import poller
    poller.memo.clear()
    mock_radarr([{"id": n, "movieId": 4, "title": "Pack", "movie": {"title": "Dune"}, "size": 100, "sizeleft": 100, "status": "queued", "downloadId": "ABC", "protocol": "torrent"} for n in (1, 2, 3)])
    real = crossapp._connector
    crossapp._connector = lambda row: Client() if row.type == "qbittorrent" else real(row)
    try:
        steps = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()["steps"]
    finally:
        crossapp._connector = real
    mine = [s for s in steps if s["title"] == "Queued in qBit"]
    assert asked == ["ABC"] and len(mine) == 1 and mine[0]["state"] == "waiting" and mine[0]["reasons"][0]["why"] == "w"
