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


def _show(sid, title, tvdb, total, want, have, monitored=True):
    return {"id": sid, "title": title, "sortTitle": title.lower(), "year": 2004, "tvdbId": tvdb, "monitored": monitored,
            "statistics": {"episodeFileCount": have, "episodeCount": want, "totalEpisodeCount": total}}


def _off(sid, season, monitored=False):
    return {"seriesId": sid, "seasonNumber": season, "monitored": monitored}


@respx.mock
def test_library_says_what_sonarr_and_bazarr_are_missing(authed):
    crossapp.clear_journey_cache()
    poller.memo.clear()
    iid = sonarr(authed)
    add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    rows = [_show(1, "Bleach", 74796, 424, 50, 50), _show(2, "Andor", 393189, 24, 24, 24), _show(3, "Lost", 73739, 10, 10, 4, monitored=False),
            _show(4, "Severance", 371980, 19, 19, 16)]
    series = respx.get(f"{S}/series").mock(return_value=httpx.Response(200, json=rows))
    respx.get(f"{S}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{S}/history").mock(return_value=httpx.Response(200, json={"records": []}))
    ep = {"series": {"title": "Severance", "year": 2022, "tvdbId": 371980}, "seriesId": 4, "size": 100, "sizeleft": 50}
    respx.get(f"{S}/queue").mock(return_value=httpx.Response(200, json={"records": [
        {**ep, "id": 5, "episodeId": 41, "title": "Severance.S02E01", "status": "downloading", "episode": {"seasonNumber": 2, "episodeNumber": 1}},
        {**ep, "id": 6, "episodeId": 42, "title": "Severance.S02E02", "status": "downloading", "trackedDownloadStatus": "error", "episode": {"seasonNumber": 2, "episodeNumber": 2}},
        {**ep, "id": 7, "episodeId": 40, "title": "Severance.S01E09", "status": "downloading", "episode": {"seasonNumber": 1, "episodeNumber": 9, "hasFile": True}}]}))
    pages = {"1": [_off(1, 1)] * 366 + [_off(1, 0)] * 8, "2": [_off(3, 1, monitored=True)] * 6 + [_off(4, 2, monitored=True)] * 3}
    off = respx.get(f"{S}/wanted/missing", params={"monitored": "false"}).mock(
        side_effect=lambda q: httpx.Response(200, json={"totalRecords": 383, "records": pages[q.url.params["page"]]}))
    lang = lambda *names: {"missing_subtitles": [{"name": n, "code2": n[:2].lower()} for n in names]}
    subs = respx.get(f"{B}/episodes/wanted").mock(return_value=httpx.Response(200, json={"total": 3, "data": [
        {"sonarrSeriesId": 1, "seriesTitle": "Bleach", **lang("English")}, {"sonarrSeriesId": 1, "seriesTitle": "Bleach", **lang("English", "Arabic")},
        {"sonarrSeriesId": 2, "seriesTitle": "Andor", **lang()}]}))

    def lib():
        d = authed.get("/api/journeys/library", params={"type": "series"}).json()
        return d, {i["title"]: i["copies"][0] for i in d["items"]}

    d, c = lib()
    assert d["unchecked"] == [] and d["errors"] == []
    assert c["Bleach"]["not_monitored"] == 366 and c["Bleach"]["missing"] == 0  # specials aren't counted
    assert c["Bleach"]["no_subtitles"] == {"count": 2, "languages": ["Arabic", "English"]}
    assert c["Andor"]["not_monitored"] == 0 and c["Andor"]["no_subtitles"] is None
    assert c["Lost"]["not_monitored"] == 6  # the show is off, so its monitored episodes aren't looked for either
    assert c["Severance"]["missing"] == 3 and c["Severance"]["not_monitored"] == 0  # what Sonarr does look for isn't counted, whatever it answers
    assert c["Severance"]["coming"] == 1  # not the download that failed, nor the upgrade
    assert subs.calls.last.request.url.params["length"] == "-1"

    lib()
    assert off.call_count == 2  # both pages, once: Sonarr's counts haven't changed
    rows[0] = _show(1, "Bleach", 74796, 424, 70, 50)
    series.mock(return_value=httpx.Response(200, json=rows))
    poller.memo[iid].pop("library")
    lib()
    assert off.call_count == 4  # someone turned a season on


@respx.mock
def test_library_still_loads_when_the_gaps_cannot_be_checked(authed):
    crossapp.clear_journey_cache()
    poller.memo.clear()
    a = sonarr(authed)
    sonarr(authed, name="Sonarr 4K", host="10.0.0.14")
    baz = add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    for base, rows in ((S, [_show(1, "Bleach", 74796, 424, 50, 50)]), ("http://10.0.0.14:8989/api/v3", [_show(1, "Andor", 393189, 12, 12, 12)])):
        respx.get(f"{base}/series").mock(return_value=httpx.Response(200, json=rows))
        respx.get(f"{base}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
        respx.get(f"{base}/history").mock(return_value=httpx.Response(200, json={"records": []}))
        respx.get(f"{base}/queue").mock(return_value=httpx.Response(200, json={"records": []}))
    respx.get(f"{S}/wanted/missing").mock(return_value=httpx.Response(500))
    subs = respx.get(f"{B}/episodes/wanted").mock(return_value=httpx.Response(200, json={"data": [
        {"sonarrSeriesId": 1, "seriesTitle": "Bleach", "missing_subtitles": [{"name": "English", "code2": "en"}]}]}))
    d = authed.get("/api/journeys/library", params={"type": "series"}).json()
    c = {i["title"]: i["copies"][0] for i in d["items"]}
    assert c["Bleach"]["not_monitored"] is None and [e["id"] for e in d["unchecked"]] == [a]
    assert c["Andor"]["not_monitored"] == 0  # nothing to ask about: no request
    assert c["Bleach"]["no_subtitles"]["count"] == 1 and c["Andor"]["no_subtitles"] is None  # another show with the same number, in the other Sonarr

    poller.memo.clear()
    subs.mock(return_value=httpx.Response(500))
    d = authed.get("/api/journeys/library", params={"type": "series"}).json()
    assert len(d["items"]) == 2 and [e["name"] for e in d["unchecked"]] == ["Bazarr", "Sonarr"]

    assert authed.patch(f"/api/integrations/{baz}", json={"enabled": False}).status_code == 200
    d = authed.get("/api/journeys/library", params={"type": "series"}).json()
    assert [e["name"] for e in d["unchecked"]] == ["Sonarr"]  # someone turned Bazarr off: nothing to warn about


@respx.mock
def test_library_marks_movies_without_subtitles(authed):
    crossapp.clear_journey_cache()
    poller.memo.clear()
    add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 70, "title": "Ice Twister", "sortTitle": "ice twister", "tmdbId": 5, "hasFile": True, "monitored": True}]))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{R}/history").mock(return_value=httpx.Response(200, json={"records": []}))
    respx.get(f"{R}/queue").mock(return_value=httpx.Response(200, json={"records": []}))
    respx.get(f"{B}/movies/wanted").mock(return_value=httpx.Response(200, json={"data": [
        {"radarrId": 70, "title": "Ice Twister", "missing_subtitles": [{"name": "Arabic", "code2": "ar"}]}]}))
    d = authed.get("/api/journeys/library", params={"type": "movie"}).json()
    c = d["items"][0]["copies"][0]
    assert c["no_subtitles"] == {"count": 1, "languages": ["Arabic"]} and c["coming"] == 0 and c["not_monitored"] is None and d["unchecked"] == []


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
def test_get_missing_takes_a_season_numbered_by_year(authed):
    iid = sonarr(authed)
    respx.get(f"{S}/episode").mock(return_value=httpx.Response(200, json=[e | {"seasonNumber": 2023} if e["id"] == 12 else e for e in EPISODES]))
    respx.get(f"{S}/series/1").mock(return_value=httpx.Response(200, json=SERIES))
    respx.put(f"{S}/series/editor").mock(return_value=httpx.Response(202, json={}))
    cmd = respx.post(f"{S}/command").mock(return_value=httpx.Response(201, json={"id": 9, "name": "EpisodeSearch", "status": "queued"}))
    for body in ({"season": 2023}, {"season": 2023, "episode_ids": [12]}):  # the page sends both
        r = authed.post(f"/api/apps/{iid}/library/1/missing", json=body)
        assert r.status_code == 200, r.text
        assert json.loads(cmd.calls.last.request.content)["episodeIds"] == [12]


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
