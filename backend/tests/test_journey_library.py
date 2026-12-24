"""Media journey → Movies / Shows: the whole library, what each title has and misses, and asking for the missing pieces."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import respx

from app.reasons import explain_all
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


B = "http://10.0.0.9:6767/api"
L = "http://10.0.0.10:9876/api"


@respx.mock
def test_coverage_lays_subtitles_and_translations_over_episodes(authed):
    iid = sonarr(authed)
    add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    ling = add(authed, type="lingarr", name="Lingarr", host="10.0.0.10", port=9876, credentials={"api_key": "k"})
    respx.get(f"{S}/series/1").mock(return_value=httpx.Response(200, json=SERIES))
    respx.get(f"{B}/episodes").mock(return_value=httpx.Response(200, json={"data": [
        {"sonarrEpisodeId": 10, "season": 1, "episode": 1,
         "subtitles": [{"name": "English", "code2": "en", "path": "/tv/s01e01.en.srt"}, {"name": "Arabic", "code2": "ar", "path": None}],
         "missing_subtitles": []},
        {"sonarrEpisodeId": 11, "season": 1, "episode": 2, "subtitles": [{"name": "English", "code2": "en", "path": "/tv/s01e02.en.srt"}],
         "missing_subtitles": [{"name": "Arabic", "code2": "ar", "forced": False, "hi": False}]}]}))
    respx.get(f"{L}/Media/shows").mock(return_value=httpx.Response(200, json={"items": [
        {"id": 7, "sonarrId": 1, "title": "Severance", "seasons": [{"seasonNumber": 1, "episodes": [{"id": 70, "episodeNumber": 1}, {"id": 71, "episodeNumber": 2}]}]}]}))
    respx.get(f"{L}/TranslationRequest/requests").mock(return_value=httpx.Response(200, json={"items": [
        {"id": 3, "mediaId": 71, "mediaType": "Episode", "title": "Severance S01E02", "sourceLanguage": "en", "targetLanguage": "ar",
         "status": "Failed", "errorMessage": "Rate limited", "createdAt": "2026-12-01T10:00:00Z"},
        {"id": 2, "mediaId": 71, "mediaType": "Episode", "title": "Severance S01E02", "sourceLanguage": "en", "targetLanguage": "ar",
         "status": "Completed", "createdAt": "2026-11-01T10:00:00Z"},
        {"id": 1, "mediaId": 4, "mediaType": "Movie", "title": "Dune", "targetLanguage": "ar", "status": "Completed", "createdAt": "2026-11-01T10:00:00Z"}]}))
    respx.get(f"{L}/Setting/target_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "Arabic", "code": "ar"}])))
    respx.get(f"{L}/Setting/source_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "English", "code": "en"}])))

    r = authed.get("/api/journeys/coverage", params={"type": "series", "app": iid, "item": 1})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [x["code"] for x in d["languages"]] == ["ar", "en"]
    e1, e2 = d["items"]["1:1"], d["items"]["1:2"]
    assert {s["code"]: s["state"] for s in e1["subs"]} == {"en": "have", "ar": "embedded"}
    assert {s["code"]: s["state"] for s in e2["subs"]} == {"en": "have", "ar": "missing"}
    assert e1["has"] == ["ar", "ar:hi", "en", "en:hi"] and e1["files"] == ["en"] and e2["has"] == ["en", "en:hi"]
    assert e2["bazarr_id"] == 11 and e2["lingarr_id"] == 71
    assert e2["translations"] == [{"job_id": 3, "target": "ar", "source": "en", "status": "failed", "progress": None,
                                   "error": "Rate limited", "reasons": explain_all(["Rate limited"], "Lingarr"), "updated": None}]  # only the newest job per language
    assert e1["translations"] == []
    assert d["lingarr"]["id"] == ling and d["lingarr"]["media_id"] == 7 and d["lingarr"]["targets"] == ["ar"] and d["lingarr"]["sources"] == ["en"]

    assert authed.get("/api/journeys/coverage", params={"type": "movie", "app": iid, "item": 1}).status_code == 400  # Sonarr isn't Radarr
