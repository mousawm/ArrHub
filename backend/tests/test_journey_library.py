"""Media journey → Movies / Shows: the whole library, what each title has and misses, and asking for the missing pieces."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import respx

from app.services import crossapp
from app.services.poller import poller

S = "http://10.0.0.4:8989/api/v3"
R = "http://10.0.0.5:7878/api/v3"
PAST = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
FUTURE = (datetime.now(timezone.utc) + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")


def add(c, **kw):
    r = c.post("/api/integrations", json=kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def sonarr(c, name="Sonarr", host="10.0.0.4", **kw):
    return add(c, type="sonarr", name=name, host=host, port=8989, credentials={"api_key": "k"}, **kw)


SERIES = {"id": 1, "title": "Severance", "sortTitle": "severance", "year": 2022, "tvdbId": 371980, "monitored": False,
          "images": [{"coverType": "poster", "url": "/MediaCover/1/poster.jpg"}],
          "statistics": {"episodeFileCount": 1, "episodeCount": 3, "totalEpisodeCount": 4, "seasonCount": 2, "percentOfEpisodes": 33.3}}
EPISODES = [
    {"id": 10, "seriesId": 1, "seasonNumber": 1, "episodeNumber": 1, "title": "Good News About Hell", "hasFile": True, "episodeFileId": 100,
     "monitored": True, "airDateUtc": PAST},
    {"id": 11, "seriesId": 1, "seasonNumber": 1, "episodeNumber": 2, "title": "Half Loop", "hasFile": False, "monitored": False, "airDateUtc": PAST},
    {"id": 12, "seriesId": 1, "seasonNumber": 2, "episodeNumber": 1, "title": "Hello, Ms. Cobel", "hasFile": False, "monitored": True, "airDateUtc": PAST},
    {"id": 13, "seriesId": 1, "seasonNumber": 2, "episodeNumber": 2, "title": "Goodbye", "hasFile": False, "monitored": False, "airDateUtc": FUTURE},
    {"id": 14, "seriesId": 1, "seasonNumber": 0, "episodeNumber": 1, "title": "Special", "hasFile": False, "monitored": False, "airDateUtc": PAST},
]


@respx.mock
def test_library_lists_every_title_once_with_its_journey(authed):
    crossapp.clear_journey_cache()
    poller.memo.clear()  # connectors cache their library per integration id
    a, b = sonarr(authed), sonarr(authed, name="Sonarr 4K", host="10.0.0.14")
    other = {"id": 2, "title": "Andor", "sortTitle": "andor", "year": 2022, "tvdbId": 393189, "monitored": True,
             "statistics": {"episodeFileCount": 12, "episodeCount": 12}}
    for base, rows in ((S, [SERIES, other]), ("http://10.0.0.14:8989/api/v3", [SERIES])):
        respx.get(f"{base}/series").mock(return_value=httpx.Response(200, json=rows))
        respx.get(f"{base}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
        respx.get(f"{base}/history").mock(return_value=httpx.Response(200, json={"records": []}))
    respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {"id": 5, "seriesId": 1, "episodeId": 11, "title": "Severance.S01E02", "size": 100, "sizeleft": 50, "status": "downloading",
         "series": {"title": "Severance", "year": 2022, "tvdbId": 371980}, "episode": {"seasonNumber": 1, "episodeNumber": 2}}]}))
    respx.get("http://10.0.0.14:8989/api/v3/queue").mock(return_value=httpx.Response(200, json={"records": []}))
    r = authed.get("/api/journeys/library", params={"type": "series"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [i["title"] for i in d["items"]] == ["Andor", "Severance"]  # sorted, and Severance only once
    sev = d["items"][1]
    assert [c["app"]["id"] for c in sev["copies"]] == [a, b]
    assert sev["copies"][0]["missing"] == 2 and sev["copies"][0]["have"] == 1
    assert sev["journey"]["stage"] == "downloading" and sev["journey"]["progress"] == 50.0
    assert sev["image"].startswith(f"/api/integrations/{a}/image")
    assert d["items"][0]["journey"] is None
    assert "watched" not in [s["key"] for s in d["stages"]]
    assert authed.get("/api/journeys/library", params={"type": "tv"}).status_code == 422


@respx.mock
def test_episodes_show_what_is_there_downloading_and_missing(authed):
    iid = sonarr(authed)
    respx.get(f"{S}/episode").mock(return_value=httpx.Response(200, json=EPISODES))
    respx.get(f"{S}/episodefile").mock(return_value=httpx.Response(200, json=[
        {"id": 100, "relativePath": "Season 1/S01E01.mkv", "size": 2_000_000_000, "quality": {"quality": {"name": "WEBDL-1080p"}}}]))
    respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {"id": 5, "seriesId": 1, "episodeId": 12, "size": 100, "sizeleft": 25, "status": "downloading"}]}))
    eps = {e["id"]: e for e in authed.get(f"/api/apps/{iid}/library/1/episodes").json()}
    assert eps[10]["quality"] == "WEBDL-1080p" and eps[10]["size"] == 2_000_000_000 and eps[10]["file"] == "Season 1/S01E01.mkv"
    assert eps[11]["has_file"] is False and eps[11]["aired"] is True and eps[11]["monitored"] is False and eps[11]["download"] is None
    assert eps[12]["download"]["progress"] == 75.0
    assert eps[13]["aired"] is False


@respx.mock
def test_get_missing_monitors_and_searches_what_has_aired(authed):
    iid = sonarr(authed)
    respx.get(f"{S}/episode").mock(return_value=httpx.Response(200, json=EPISODES))
    respx.get(f"{S}/series/1").mock(return_value=httpx.Response(200, json=SERIES))
    editor = respx.put(f"{S}/series/editor").mock(return_value=httpx.Response(202, json={}))
    monitor = respx.put(f"{S}/episode/monitor").mock(return_value=httpx.Response(202, json={}))
    cmd = respx.post(f"{S}/command").mock(return_value=httpx.Response(201, json={"id": 9, "name": "EpisodeSearch", "status": "queued"}))

    # the whole series: regular seasons only (no specials); the unaired episode is monitored but can't be searched yet
    r = authed.post(f"/api/apps/{iid}/library/1/missing", json={"label": "Severance"})
    assert r.status_code == 200, r.text
    assert r.json() | {"command": None} == {"episodes": 3, "searching": 2, "upcoming": 1, "monitored": 2, "series_monitored": True, "command": None}
    assert r.json()["command"]["id"] == 9
    assert json.loads(editor.calls.last.request.content) == {"seriesIds": [1], "monitored": True}
    assert json.loads(monitor.calls.last.request.content) == {"episodeIds": [11, 13], "monitored": True}
    assert json.loads(cmd.calls.last.request.content) == {"name": "EpisodeSearch", "episodeIds": [11, 12]}

    # one season, then one episode
    authed.post(f"/api/apps/{iid}/library/1/missing", json={"season": 2})
    assert json.loads(cmd.calls.last.request.content)["episodeIds"] == [12]
    authed.post(f"/api/apps/{iid}/library/1/missing", json={"episode_ids": [14]})
    assert json.loads(cmd.calls.last.request.content)["episodeIds"] == [14]

    # nothing missing → a clear refusal
    r = authed.post(f"/api/apps/{iid}/library/1/missing", json={"episode_ids": [10]})
    assert r.status_code == 400 and "Nothing is missing" in r.text

    audit = authed.get("/api/audit").json()
    rows = audit["items"] if isinstance(audit, dict) else audit
    assert any(a.get("action") == "library.get_missing" for a in rows)


@respx.mock
def test_get_missing_movie_and_read_only(authed):
    iid = add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    respx.get(f"{R}/movie/4").mock(return_value=httpx.Response(200, json={"id": 4, "title": "Dune", "hasFile": False, "monitored": False, "isAvailable": True}))
    respx.get(f"{R}/movie/5").mock(return_value=httpx.Response(200, json={"id": 5, "title": "Arrival", "hasFile": True}))
    respx.get(f"{R}/movie/6").mock(return_value=httpx.Response(200, json={"id": 6, "title": "Future", "hasFile": False, "monitored": True, "isAvailable": False}))
    editor = respx.put(f"{R}/movie/editor").mock(return_value=httpx.Response(202, json={}))
    cmd = respx.post(f"{R}/command").mock(return_value=httpx.Response(201, json={"id": 3, "name": "MoviesSearch", "status": "queued"}))
    r = authed.post(f"/api/apps/{iid}/library/4/missing", json={"label": "Dune"}).json()
    assert r["searching"] == 1 and r["monitored"] == 1
    assert json.loads(editor.calls.last.request.content) == {"movieIds": [4], "monitored": True}
    assert json.loads(cmd.calls.last.request.content) == {"name": "MoviesSearch", "movieIds": [4]}
    assert authed.post(f"/api/apps/{iid}/library/5/missing", json={}).status_code == 400
    r = authed.post(f"/api/apps/{iid}/library/6/missing", json={}).json()
    assert r["searching"] == 0 and r["upcoming"] == 1 and cmd.call_count == 1  # not released yet: monitored, no search

    ro = add(authed, type="radarr", name="RO", host="10.0.0.15", port=7878, credentials={"api_key": "k"}, options={"read_only": True})
    assert authed.post(f"/api/apps/{ro}/library/4/missing", json={}).status_code == 403
