"""Choosing a release: a live search that runs by itself, what it found, and sending one of them to the download client."""
import asyncio
import json
import time

import httpx
import pytest
import respx

from app.services import releases
from app.services.poller import poller

R, S = "http://10.0.0.5:7878/api/v3", "http://10.0.0.4:8989/api/v3"
GUID = "https://indexer.example/download?id=1&apikey=0123456789abcdef0123456789abcdef"


def add(c, type_, host, port, options=None, name=None):
    r = c.post("/api/integrations", json={"type": type_, "name": name or type_.title(), "host": host, "port": port, "credentials": {"api_key": "k"}, "options": options or {}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def release(guid, title, rejections=(), **over):
    return {"guid": guid, "indexerId": 3, "indexer": "Nyaa", "title": title, "quality": {"quality": {"name": "WEBDL-1080p"}}, "size": 5_000_000_000, "age": 2, "ageHours": 51.23,
            "protocol": "torrent", "seeders": 12, "leechers": 1, "languages": [{"id": 1, "name": "English"}], "customFormats": [{"id": 1, "name": "HDR"}], "customFormatScore": 50,
            "rejected": bool(rejections), "approved": not rejections, "rejections": list(rejections), "downloadUrl": GUID, **over}


FOUND = [release(GUID, "Dune.2021.1080p", mappedMovieId=4),
         release("b", "Dune.2021.2160p", ["Bluray-2160p is not wanted in profile", "Not enough seeders: 0. Minimum seeders: 1"], seeders=0, mappedMovieId=4),
         release("c", "Dune.1984.1080p", ["Wrong movie"], mappedMovieId=9)]


@pytest.fixture
def apps(authed):
    releases._searches.clear()
    poller.memo.clear()
    with respx.mock(assert_all_called=False) as m:
        m.radarr, m.sonarr = add(authed, "radarr", "10.0.0.5", 7878), add(authed, "sonarr", "10.0.0.4", 8989)
        m.c, m.base, m.show = authed, f"/api/apps/{m.radarr}/library/4/releases", f"/api/apps/{m.sonarr}/library/7/releases"
        season(m, "standard", [1, 2])
        yield m


def season(m, kind, aired, coming=(), number=2):
    eps = [{"id": 20 + n, "seasonNumber": number, "episodeNumber": n, "title": f"Part {n}", "hasFile": n == 1, "airDateUtc": "2022-01-01T00:00:00Z" if n in aired else "2999-01-01T00:00:00Z"}
           for n in (*aired, *coming)]
    m.get(f"{S}/series/7").respond(json={"id": 7, "title": "Show", "seriesType": kind})
    m.get(f"{S}/episode").respond(json=eps)


def wait(c, base, body=None):
    """Start a search and ask for it until it's done, the way the page does."""
    s = c.post(base, json=body or {}).json()
    for _ in range(200):
        if s["state"] != "searching":
            return s
        time.sleep(0.01)
        s = c.get(f"{base}/{s['id']}").json()
    raise AssertionError("it never ended")


def audits(c, action):
    return [a for a in c.get("/api/audit").json() if a["action"] == action]


def test_a_movies_releases_with_the_apps_own_reasons(apps):
    get = apps.get(f"{R}/release").respond(json=FOUND)
    s = wait(apps.c, apps.base)
    assert s["state"] == "done" and dict(get.calls.last.request.url.params) == {"movieId": "4"}
    good, bad, other = s["items"]
    assert (good["title"], good["quality"], good["size"], good["age_hours"], good["indexer"], good["seeders"], good["languages"], good["score"], good["formats"]) == \
           ("Dune.2021.1080p", "WEBDL-1080p", 5_000_000_000, 51.2, "Nyaa", 12, ["English"], 50, ["HDR"])
    assert not good["rejected"] and good["rejections"] == [] and not good["other_title"]
    assert bad["rejected"] and bad["rejections"] == ["Bluray-2160p is not wanted in profile", "Not enough seeders: 0. Minimum seeders: 1"]
    assert other["other_title"]
    assert "apikey" not in json.dumps(s) and "guid" not in json.dumps(s)  # a link with the user's key in it stays here


def test_a_season_and_an_episode_are_searched_for_as_such(apps):
    base = f"/api/apps/{apps.sonarr}/library/7/releases"
    get = apps.get(f"{S}/release").respond(json=[
        release("p", "Show.S02", fullSeason=True, seasonNumber=2, mappedSeriesId=7, mappedSeasonNumber=2, mappedEpisodeNumbers=[1, 2]),
        release("e", "Show.S02E01-E02", seasonNumber=2, episodeNumbers=[1, 2], mappedSeriesId=7),
        release("u", "Shw 2x01", ["Unknown Series"], seasonNumber=0)])
    s = wait(apps.c, base, {"season": 2})
    assert dict(get.calls.last.request.url.params) == {"seriesId": "7", "seasonNumber": "2"}
    assert [(i["whole_season"], i["season"], i["episodes"], i["other_title"]) for i in s["items"]] == [(True, 2, [1, 2], False), (False, 2, [1, 2], False), (False, 0, [], False)]
    wait(apps.c, base, {"episode_id": 21})
    assert dict(get.calls.last.request.url.params) == {"episodeId": "21"} and get.call_count == 2
    assert apps.c.post(base, json={}).status_code == 400  # never the whole show by accident


@pytest.mark.parametrize("kind,number", [("anime", 2), ("anime", 0), ("standard", 0)])
def test_a_season_that_goes_episode_by_episode_is_never_searched_as_a_whole(apps, kind, number):
    season(apps, kind, [3, 1, 2, 4], number=number)
    get = apps.get(f"{S}/release").respond(json=[release("e", "Show - 21")])
    s = wait(apps.c, apps.show, {"season": number})
    assert s["state"] == "one_by_one" and s["items"] == [] and not get.called
    assert s["episodes"][0] == {"id": 21, "season": number, "episode": 1, "title": "Part 1", "has_file": True} and [e["episode"] for e in s["episodes"]] == [1, 2, 3, 4]
    assert wait(apps.c, apps.show, {"episode_id": 21})["state"] == "done" and dict(get.calls.last.request.url.params) == {"episodeId": "21"}


@pytest.mark.parametrize("kind,aired,coming", [("anime", [1, 2, 3], [4, 5, 6]), ("standard", range(1, 25), []), ("daily", range(1, 25), [])])
def test_other_seasons_are_searched_as_a_whole(apps, kind, aired, coming):
    season(apps, kind, aired, coming)  # an episode that isn't out yet isn't searched for
    get = apps.get(f"{S}/release").respond(json=[release("p", "Show.S02")])
    assert wait(apps.c, apps.show, {"season": 2})["state"] == "done" and get.call_count == 1


def test_a_season_isnt_searched_when_its_unknown_how_big_it_is(apps):
    apps.get(f"{S}/series/7").respond(500, json={"message": "database is locked"})
    get = apps.get(f"{S}/release").respond(json=[])
    r = apps.c.post(apps.show, json={"season": 2})
    assert r.status_code == 502 and "database is locked" in r.text and not get.called


def test_an_app_gets_one_search_at_a_time(apps):
    busy, most = [], []

    async def slow(request):
        busy.append(request.url)
        most.append(len(busy))
        await asyncio.sleep(0.2)
        busy.pop()
        return httpx.Response(200, json=[release("e", "Show.S02E01")])
    get = apps.get(f"{S}/release").mock(side_effect=slow)
    apps.get(f"{R}/release").respond(json=FOUND)
    first = apps.c.post(apps.show, json={"episode_id": 21}).json()
    second = apps.c.post(apps.show, json={"episode_id": 22}).json()
    assert first["state"] == "searching" and (second["state"], second["id"]) == ("waiting", "")
    season(apps, "anime", range(1, 9))
    assert apps.c.post(apps.show, json={"season": 2}).json()["state"] == "one_by_one"  # to be told that takes no turn
    assert wait(apps.c, apps.base)["state"] == "done"  # another app isn't held up
    assert wait(apps.c, apps.show, {"episode_id": 21})["id"] == first["id"] and get.call_count == 1  # the one that waited didn't begin by itself
    assert wait(apps.c, apps.show, {"episode_id": 22})["state"] == "done" and get.call_count == 2 and max(most) == 1


def test_old_results_stay_until_a_new_search_really_begins(apps):
    get = apps.get(f"{S}/release").respond(json=[release("e", "Show.S02E01")])
    old = wait(apps.c, apps.show, {"episode_id": 21})

    async def slow(_):
        await asyncio.sleep(0.2)
        return httpx.Response(200, json=[])
    get.mock(side_effect=slow)
    apps.c.post(apps.show, json={"episode_id": 22})
    assert apps.c.post(apps.show, json={"episode_id": 21, "again": True}).json()["state"] == "waiting"
    assert apps.c.get(f"{apps.show}/{old['id']}").json()["state"] == "done"


@pytest.mark.parametrize("error", [httpx.RemoteProtocolError("Server disconnected without sending a response."), httpx.ReadError("reset")])
def test_an_app_that_dies_while_it_searches_is_called_that(apps, error):
    apps.get(f"{R}/release").mock(side_effect=error)
    s = wait(apps.c, apps.base)
    assert s["state"] == "failed" and "stopped in the middle of the search" in s["reasons"][0]["why"] and "memory" in s["reasons"][0]["fix"]


def test_opening_it_again_doesnt_search_again(apps):
    get = apps.get(f"{R}/release").respond(json=FOUND)
    first = wait(apps.c, apps.base)
    assert wait(apps.c, apps.base)["id"] == first["id"] and get.call_count == 1
    assert wait(apps.c, apps.base, {"again": True})["id"] != first["id"] and get.call_count == 2
    assert apps.c.get(f"{apps.base}/{first['id']}").status_code == 404


def test_a_running_search_is_joined_and_says_how_long(apps):
    async def slow(_):
        await asyncio.sleep(0.2)
        return httpx.Response(200, json=FOUND)
    get = apps.get(f"{R}/release").mock(side_effect=slow)
    a, b = apps.c.post(apps.base, json={}).json(), apps.c.post(apps.base, json={"again": True}).json()
    assert a["state"] == b["state"] == "searching" and a["id"] == b["id"] and a["items"] == [] and a["seconds"] == 0
    assert wait(apps.c, apps.base)["id"] == a["id"] and get.call_count == 1


def test_a_failed_search_says_what_the_app_said_and_is_tried_once(apps):
    get = apps.get(f"{R}/release").respond(500, json={"message": "Search failed: no indexers", "description": "at NzbDrone.Core…"})
    s = wait(apps.c, apps.base)
    assert s["state"] == "failed" and s["error"] == "Search failed: no indexers" and s["reasons"][0]["said"] == s["error"] and get.call_count == 1
    get.mock(side_effect=httpx.ReadTimeout("slow"))
    assert wait(apps.c, apps.base)["state"] == "failed" and get.call_count == 2  # asked for again, sent once
    get.respond(json=[])
    s = wait(apps.c, apps.base)
    assert s["state"] == "done" and s["items"] == []


def test_a_release_is_sent_with_what_it_was_found_for(apps):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(json={})
    s = wait(apps.c, apps.base)
    assert apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 0, "label": "Dune (2021)"}).json() == {"ok": True}
    assert json.loads(post.calls.last.request.content) == {"guid": GUID, "indexerId": 3, "movieId": 4}
    entry = audits(apps.c, "library.grab_release")[0]
    assert entry["details"]["release"] == "Dune.2021.1080p" and entry["details"]["target"] == "Dune (2021)" and "rejected" not in entry["details"] and "apikey" not in json.dumps(entry)
    assert [i["sent"] for i in apps.c.get(f"{apps.base}/{s['id']}").json()["items"]] == [True, False, False]


def test_a_rejected_release_can_be_sent_and_is_written_down_as_one(apps):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(json={})
    s = wait(apps.c, apps.base)
    assert apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 1}).status_code == 200 and json.loads(post.calls.last.request.content)["guid"] == "b"
    assert audits(apps.c, "library.grab_release")[0]["details"]["rejected"] == FOUND[1]["rejections"]


def test_a_season_grab_names_the_season(apps):
    base = f"/api/apps/{apps.sonarr}/library/7/releases"
    apps.get(f"{S}/release").respond(json=[release("p", "Show.S02")])
    post = apps.post(f"{S}/release").respond(json={})
    s = wait(apps.c, base, {"season": 2})
    apps.c.post(f"{base}/grab", json={"search": s["id"], "release": 0})
    assert json.loads(post.calls.last.request.content) == {"guid": "p", "indexerId": 3, "seriesId": 7, "seasonNumber": 2}


def test_what_the_app_forgot_takes_a_new_search(apps):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(404, json={"message": "Couldn't find requested release in cache, try searching again"})
    s = wait(apps.c, apps.base)
    r = apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 0})
    assert r.status_code == 410 and "Search again" in r.json()["detail"] and not audits(apps.c, "library.grab_release")
    old = apps.c.get(f"{apps.base}/{s['id']}").json()
    assert old["state"] == "expired" and old["items"] == []
    assert apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 0}).status_code == 410 and post.call_count == 1  # it isn't asked twice
    assert wait(apps.c, apps.base)["id"] != s["id"]


def test_after_half_an_hour_the_app_isnt_even_asked(apps, monkeypatch):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(json={})
    s = wait(apps.c, apps.base)
    monkeypatch.setattr(releases, "VALID_S", -1)
    assert apps.c.get(f"{apps.base}/{s['id']}").json()["state"] == "expired"
    assert apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 0}).status_code == 410 and not post.called


def test_other_refusals_are_told_in_the_apps_words(apps):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(404, json={"message": "Unable to find matching movie, will need to be manually provided"})
    s = wait(apps.c, apps.base)
    grab = lambda: apps.c.post(f"{apps.base}/grab", json={"search": s["id"], "release": 0})  # noqa: E731
    assert grab().status_code == 502 and grab().json()["detail"]["message"].startswith("Unable to find matching movie")
    post.respond(500, json={"message": "Download client isn't configured yet", "description": "at …"})
    assert grab().json()["detail"]["message"] == "Download client isn't configured yet"
    post.mock(side_effect=httpx.ReadTimeout("slow"))
    assert "look at its queue" in grab().json()["detail"]["message"]
    assert not audits(apps.c, "library.grab_release") and apps.c.get(f"{apps.base}/{s['id']}").json()["state"] == "done"


def test_only_what_a_search_of_this_title_found_can_be_sent(apps):
    apps.get(f"{R}/release").respond(json=FOUND)
    post = apps.post(f"{R}/release").respond(json={})
    s = wait(apps.c, apps.base)
    for url, body in ((apps.base, {"search": s["id"], "release": 3}), (apps.base, {"search": "nope", "release": 0}),
                      (f"/api/apps/{apps.radarr}/library/5/releases", {"search": s["id"], "release": 0}), (f"/api/apps/{apps.sonarr}/library/4/releases", {"search": s["id"], "release": 0})):
        assert apps.c.post(f"{url}/grab", json=body).status_code == 410
    assert not post.called


def test_read_only_and_other_apps(apps):
    get = apps.get(f"{R}/release").respond(json=FOUND)
    ro = add(apps.c, "radarr", "10.0.0.5", 7878, {"read_only": True}, "Radarr 4K")
    base = f"/api/apps/{ro}/library/4/releases"
    assert apps.c.post(base, json={}).status_code == 403 and apps.c.post(f"{base}/grab", json={"search": "x", "release": 0}).status_code == 403
    assert not get.called
    apps.get("http://10.0.0.9:6767/api/system/status").respond(json={})
    other = add(apps.c, "bazarr", "10.0.0.9", 6767)
    assert apps.c.post(f"/api/apps/{other}/library/4/releases", json={}).status_code == 404
