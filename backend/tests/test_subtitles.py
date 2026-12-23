"""Stage 10: Bazarr + Lingarr. Payloads mirror the shapes in each app's source (see plan.md §4)."""
import json

import httpx
import respx

from app.db import AuditLog, SessionLocal

B = "http://10.0.0.9:6767/api"
L = "http://10.0.0.10:9876/api"
R = "http://10.0.0.5:7878/api/v3"


def add(c, **kw):
    r = c.post("/api/integrations", json=kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def bazarr(c, **kw):
    return add(c, **{"type": "bazarr", "name": "Bazarr", "host": "10.0.0.9", "port": 6767, "credentials": {"api_key": "k"}, **kw})


def lingarr(c, **kw):
    return add(c, **{"type": "lingarr", "name": "Lingarr", "host": "10.0.0.10", "port": 9876, "credentials": {"api_key": "k"}, **kw})


def audits(action):
    with SessionLocal() as db:
        return db.query(AuditLog).filter(AuditLog.action == action).all()


# ---- Bazarr ---------------------------------------------------------------------
@respx.mock
def test_bazarr_wanted_and_search(authed):
    iid = bazarr(authed)
    respx.get(f"{B}/episodes/wanted").mock(return_value=httpx.Response(200, json={"total": 1, "data": [
        {"seriesTitle": "Severance", "episode_number": "2x03", "episodeTitle": "Who Is Alive?", "sonarrSeriesId": 7, "sonarrEpisodeId": 70,
         "missing_subtitles": [{"name": "Arabic", "code2": "ar", "code3": "ara", "forced": False, "hi": False}], "tags": [], "sceneName": None}]}))
    respx.get(f"{B}/system/jobs").mock(return_value=httpx.Response(200, json={"data": [
        {"job_id": 3, "job_name": "Searching subtitles", "status": "running", "is_progress": True, "progress_value": 1, "progress_max": 4},
        {"job_id": 2, "job_name": "Old", "status": "completed"}]}))
    w = authed.get(f"/api/apps/{iid}/wanted", params={"kind": "episodes"}).json()
    it = w["items"][0]
    assert it["kind"] == "episode" and it["id"] == 70 and it["series_id"] == 7 and it["missing"][0]["code"] == "ar"
    assert w["jobs"] == [{"id": 3, "name": "Searching subtitles", "status": "running", "message": None, "progress": 25}]

    route = respx.patch(f"{B}/episodes/subtitles").mock(return_value=httpx.Response(204))
    r = authed.post(f"/api/apps/{iid}/subtitles/search", json={"kind": "episode", "id": 70, "series_id": 7, "language": "ar", "title": "Severance 2x03"})
    assert r.status_code == 200, r.text
    q = route.calls[0].request.url.params
    assert q["seriesid"] == "7" and q["episodeid"] == "70" and q["language"] == "ar" and q["forced"] == "false" and q["hi"] == "false"
    assert audits("subtitles.search")[0].details["title"] == "Severance 2x03"
    # validation: bad language → 400 from the connector; episode without series → 400
    assert authed.post(f"/api/apps/{iid}/subtitles/search", json={"kind": "episode", "id": 70, "series_id": 7, "language": "a r"}).status_code == 400
    assert authed.post(f"/api/apps/{iid}/subtitles/search", json={"kind": "episode", "id": 70, "language": "ar"}).status_code == 400


@respx.mock
def test_bazarr_search_all_reset_and_read_only(authed):
    iid = bazarr(authed)
    sw = respx.patch(f"{B}/movies").mock(return_value=httpx.Response(204))
    assert authed.post(f"/api/apps/{iid}/subtitles/search-all", json={"kind": "movies"}).status_code == 200
    assert sw.calls[0].request.content == b"action=search-wanted"
    reset = respx.post(f"{B}/providers").mock(return_value=httpx.Response(204))
    assert authed.post(f"/api/apps/{iid}/providers/reset").status_code == 200
    assert reset.calls[0].request.url.params["action"] == "reset"
    assert audits("subtitles.search_all") and audits("subtitles.providers_reset")
    ro = bazarr(authed, name="Bazarr RO", options={"read_only": True})
    assert authed.post(f"/api/apps/{ro}/subtitles/search-all", json={"kind": "movies"}).status_code == 403
    assert authed.post(f"/api/apps/{ro}/providers/reset").status_code == 403


@respx.mock
def test_bazarr_history_activity_tasks_logs(authed):
    iid = bazarr(authed)
    respx.get(f"{B}/movies/history").mock(return_value=httpx.Response(200, json={"total": 2, "data": [
        {"action": 1, "title": "Dune", "radarrId": 4, "parsed_timestamp": "2024-01-03T10:00:00", "provider": "opensubtitlescom",
         "language": {"name": "Arabic", "code2": "ar"}, "score": "92%", "description": "Arabic subtitles downloaded"},
        {"action": 6, "title": "Dune", "radarrId": 4, "parsed_timestamp": "2024-01-03T11:00:00", "language": {"name": "French", "code2": "fr"}}]}))
    respx.get(f"{B}/episodes/history").mock(return_value=httpx.Response(200, json={"total": 0, "data": []}))
    h = authed.get(f"/api/apps/{iid}/subtitle-history", params={"kind": "movies"}).json()
    assert [x["action"] for x in h["items"]] == ["downloaded", "translated"] and h["items"][0]["language"]["name"] == "Arabic"
    from app.connectors.bazarr import BazarrConnector
    from app.services.integrations import connection_config
    with SessionLocal() as db:
        from app.db import Integration
        cfg = connection_config(db.get(Integration, iid))
    import asyncio
    ev = asyncio.run(BazarrConnector(cfg).activity())
    assert {e["kind"] for e in ev} == {"subtitle", "translated"} and ev[0]["path"] == "history"

    respx.get(f"{B}/system/tasks").mock(return_value=httpx.Response(200, json={"data": [
        {"job_id": "wanted_search_missing_subtitles_movies", "name": "Search for missing movies subtitles", "interval": "every 3 hours",
         "job_running": False, "next_run_in": "2 hours", "next_run_time": "2024-01-03T13:00:00"}]}))
    t = authed.get(f"/api/apps/{iid}/tasks").json()[0]
    assert t["id"] == "wanted_search_missing_subtitles_movies" and t["state"] == "idle" and t["next_run_in"] == "2 hours"
    run = respx.post(f"{B}/system/tasks").mock(return_value=httpx.Response(204))
    assert authed.post(f"/api/apps/{iid}/tasks/wanted_search_missing_subtitles_movies/run").status_code == 200
    assert run.calls[0].request.url.params["taskid"] == "wanted_search_missing_subtitles_movies"

    respx.get(f"{B}/system/logs").mock(return_value=httpx.Response(200, json={"data": [
        {"timestamp": "2024-01-03 10:00:00", "type": "INFO", "message": "old"}, {"timestamp": "2024-01-03 11:00:00", "type": "WARNING", "message": "new"}]}))
    logs = authed.get(f"/api/apps/{iid}/logs").json()
    assert logs[0]["message"] == "new" and logs[0]["level"] == "warn"


# ---- Lingarr --------------------------------------------------------------------
REQ = {"id": 11, "jobId": "j11", "mediaId": 4, "title": "Dune", "sourceLanguage": "en", "targetLanguage": "ar", "mediaType": "Movie",
       "status": "InProgress", "createdAt": "2024-01-04T10:00:00Z", "updatedAt": "2024-01-04T10:05:00Z"}
DONE = {**REQ, "id": 10, "targetLanguage": "fr", "status": "Completed", "completedAt": "2024-01-03T10:00:00Z", "createdAt": "2024-01-03T09:00:00Z"}


@respx.mock
def test_lingarr_jobs_and_actions(authed):
    iid = lingarr(authed)
    lst = respx.get(f"{L}/TranslationRequest/requests").mock(return_value=httpx.Response(200, json={
        "items": [REQ, DONE], "totalCount": 2, "pageNumber": 1, "pageSize": 50}))
    respx.get(f"{L}/TranslationRequest/11").mock(return_value=httpx.Response(200, json={**REQ, "progress": 42, "events": [
        {"createdAt": "2024-01-04T10:00:00Z", "status": "Pending", "message": "Queued"}], "lines": []}))
    j = authed.get(f"/api/apps/{iid}/jobs").json()
    assert lst.calls[0].request.url.params["ascending"] == "true"  # Lingarr: ascending=true is newest first
    assert j["total"] == 2 and j["items"][0]["status"] == "in_progress" and j["items"][0]["progress"] == 42
    assert j["items"][1]["status"] == "completed" and j["items"][1]["target"] == "fr"
    d = authed.get(f"/api/apps/{iid}/jobs/11").json()
    assert d["events"][0]["status"] == "pending"

    cancel = respx.post(f"{L}/TranslationRequest/cancel").mock(return_value=httpx.Response(200, text='"Translation request with id 11 has been cancelled"'))
    r = authed.post(f"/api/apps/{iid}/jobs/11/cancel")
    assert r.status_code == 200 and "cancelled" in r.json()["message"]
    body = json.loads(cancel.calls[0].request.content)
    assert body["id"] == 11 and body["title"] == "Dune" and body["mediaType"] == "Movie" and body["status"] == "InProgress"
    assert audits("translation.cancel")[0].details == {"job": 11, "title": "Dune"}
    assert authed.post(f"/api/apps/{iid}/jobs/11/delete").status_code == 422
    ro = lingarr(authed, name="Lingarr RO", options={"read_only": True})
    assert authed.post(f"/api/apps/{ro}/jobs/11/retry").status_code == 403


@respx.mock
def test_lingarr_translate_validates_target(authed):
    iid = lingarr(authed)
    respx.get(f"{L}/Setting/target_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "Arabic", "code": "ar"}])))
    respx.get(f"{L}/Setting/source_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "English", "code": "en"}])))
    bulk = respx.post(f"{L}/Translate/bulk").mock(return_value=httpx.Response(200))
    r = authed.post(f"/api/apps/{iid}/translate", json={"media_type": "Movie", "media_ids": [4], "target": "de"})
    assert r.status_code == 400 and "target languages" in r.json()["detail"]["message"] and not bulk.called
    r = authed.post(f"/api/apps/{iid}/translate", json={"media_type": "Movie", "media_ids": [4], "target": "ar", "title": "Dune"})
    assert r.status_code == 200
    assert json.loads(bulk.calls[0].request.content) == {"mediaIds": [4], "targetLanguage": "ar", "mediaType": "Movie"}
    assert audits("translation.start")[0].details["title"] == "Dune"
    assert authed.post(f"/api/apps/{iid}/translate", json={"media_type": "Album", "media_ids": [4], "target": "ar"}).status_code == 422
    langs = authed.get(f"/api/apps/{iid}/languages").json()
    assert langs == {"source": [{"code": "en", "name": "English"}], "target": [{"code": "ar", "name": "Arabic"}]}



@respx.mock
def test_lingarr_translates_episodes_file_by_file(authed):
    """Lingarr's bulk endpoint ignores episodes, so each one goes to /Translate/file with its best source subtitle."""
    iid = lingarr(authed)
    respx.get(f"{L}/Setting/target_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "Arabic", "code": "ar"}])))
    respx.get(f"{L}/Setting/source_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "English", "code": "en"}])))
    bulk = respx.post(f"{L}/Translate/bulk").mock(return_value=httpx.Response(200))
    shows = respx.get(f"{L}/Media/shows").mock(return_value=httpx.Response(200, json={"items": [
        {"id": 7, "title": "Frieren", "sonarrId": 3, "seasons": [{"id": 70, "seasonNumber": 2, "path": "/tv/Frieren/Season 2", "episodes": [
            {"id": 701, "episodeNumber": 3, "fileName": "Frieren.S02E03", "path": "/tv/Frieren/Season 2/Frieren.S02E03.mkv"},
            {"id": 702, "episodeNumber": 4, "fileName": "Frieren.S02E04", "path": "/tv/Frieren/Season 2/Frieren.S02E04.mkv"},
            {"id": 703, "episodeNumber": 5, "fileName": "Frieren.S02E05", "path": "/tv/Frieren/Season 2/Frieren.S02E05.mkv"},
            {"id": 704, "episodeNumber": 6, "fileName": None, "path": None}]}]}], "totalCount": 1}))
    season = respx.post(f"{L}/Subtitle/season").mock(return_value=httpx.Response(200, json=[
        {"path": "/tv/Frieren/Season 2/Frieren.S02E03.en.sdh.srt", "fileName": "Frieren.S02E03.en.sdh", "language": "en", "caption": "sdh", "format": ".srt"},
        {"path": "/tv/Frieren/Season 2/Frieren.S02E03.en.srt", "fileName": "Frieren.S02E03.en", "language": "en", "caption": "", "format": ".srt"},
        {"path": "/tv/Frieren/Season 2/Frieren.S02E04.en.srt", "fileName": "Frieren.S02E04.en", "language": "en", "caption": "", "format": ".srt"},
        {"path": "/tv/Frieren/Season 2/Frieren.S02E04.ar.srt", "fileName": "Frieren.S02E04.ar", "language": "ar", "caption": "", "format": ".srt"}]))
    file = respx.post(f"{L}/Translate/file").mock(return_value=httpx.Response(200, json={"jobId": "j1"}))
    r = authed.post(f"/api/apps/{iid}/translate", json={"media_type": "Episode", "media_ids": [701, 702, 703, 704, 799], "target": "ar",
                                                        "title": "Frieren S02E03", "show_id": 7, "show_title": "Frieren"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["queued"] == 1 and not bulk.called
    assert out["skipped"] == {"already translated": [702], "no subtitle in a source language": [703], "no video file in Lingarr": [704],
                              "not found in Lingarr": [799]}
    assert shows.calls[0].request.url.params["searchQuery"] == "Frieren"
    assert json.loads(season.calls[0].request.content) == {"seasonId": 70} and season.call_count == 1
    assert json.loads(file.calls[0].request.content) == {"mediaId": 701, "mediaType": "Episode", "subtitlePath": "/tv/Frieren/Season 2/Frieren.S02E03.en.srt",
                                                         "targetLanguage": "ar", "sourceLanguage": "en", "subtitleFormat": ".srt"}
    assert audits("translation.start")[0].details["queued"] == 1

    respx.get(f"{L}/Setting/source_languages").mock(return_value=httpx.Response(200, json=json.dumps([])))
    r = authed.post(f"/api/apps/{iid}/translate", json={"media_type": "Episode", "media_ids": [701], "target": "ar", "show_id": 7})
    assert r.status_code == 400 and "source languages" in r.json()["detail"]["message"]

@respx.mock
def test_lingarr_schedule_stats_media(authed):
    iid = lingarr(authed)
    respx.get(f"{L}/Schedule/jobs").mock(return_value=httpx.Response(200, json=[
        {"id": "AutomatedTranslationJob", "cron": "0 4 * * *", "lastJobState": "Succeeded", "lastExecution": "2024-01-04T04:00:00Z",
         "nextExecution": "2024-01-05T04:00:00Z", "isCurrentlyRunning": False}]))
    t = authed.get(f"/api/apps/{iid}/tasks").json()[0]
    assert t["name"] == "Automated translation" and t["last"]["status"] == "completed" and t["next_run"].startswith("2024-01-05")
    start = respx.post(f"{L}/Schedule/job/start").mock(return_value=httpx.Response(200))
    assert authed.post(f"/api/apps/{iid}/tasks/AutomatedTranslationJob/run").status_code == 200
    assert json.loads(start.calls[0].request.content) == {"jobName": "AutomatedTranslationJob"}

    respx.get(f"{L}/Statistics").mock(return_value=httpx.Response(200, json={"totalFilesTranslated": 12, "totalLinesTranslated": 900,
                                                                            "translationsByService": {"deepl": 9, "openai": 3}}))
    respx.get(f"{L}/Statistics/daily/7").mock(return_value=httpx.Response(200, json=[{"date": "2024-01-04", "translationCount": 3}]))
    s = authed.get(f"/api/apps/{iid}/translation-stats", params={"days": 7}).json()
    assert s["totals"]["files"] == 12 and s["by_service"][0] == {"name": "deepl", "count": 9} and s["daily"] == [{"date": "2024-01-04", "count": 3}]

    respx.get(f"{L}/Media/movies").mock(return_value=httpx.Response(200, json={"items": [
        {"id": 4, "radarrId": 40, "title": "Dune", "subtitles": [{"language": "en", "caption": "", "format": "srt", "fileName": "Dune.en.srt"}]}],
        "totalCount": 1, "pageNumber": 1, "pageSize": 30}))
    m = authed.get(f"/api/apps/{iid}/media", params={"kind": "movies"}).json()
    assert m["items"][0]["arr_id"] == 40 and m["items"][0]["subtitles"][0]["language"] == "en"


@respx.mock
def test_lingarr_log_stream_relay(authed):
    iid = lingarr(authed)
    sse = ("data: " + json.dumps({"LogLevel": 2, "LogLevelString": "Information", "Message": "Started", "Timestamp": "2024-01-04T10:00:00Z",
                                  "Category": "Lingarr.Server.Jobs.SyncMovieJob", "FormattedSource": "SyncMovieJob"}) + "\n\n"
           "data: " + json.dumps({"LogLevelString": "Warning", "Message": "Slow"}) + "\n\n"
           "data: not-json\n\n")
    respx.get(f"{L}/Logs/stream").mock(return_value=httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"}))
    with authed.stream("GET", f"/api/apps/{iid}/logs/stream") as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    data = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: {") and "message" in line and "kind" not in line]
    assert data[0] == {"time": "2024-01-04T10:00:00Z", "level": "info", "logger": "SyncMovieJob", "message": "Started"}
    assert data[1]["level"] == "warn"
    assert "event: end" in body
    # Bazarr has no stream → 404 "not supported"
    assert authed.get(f"/api/apps/{bazarr(authed)}/logs/stream").status_code == 404


@respx.mock
def test_timeline_lingarr_step(authed):
    rid = add(authed, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
    iid = lingarr(authed)
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(200, json=[{"id": 40, "title": "Dune", "year": 2021, "tmdbId": 438631, "hasFile": True}]))
    respx.get(f"{R}/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{R}/history/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{R}/queue").mock(return_value=httpx.Response(200, json={"totalRecords": 0, "records": []}))
    respx.get(f"{L}/Media/movies").mock(return_value=httpx.Response(200, json={"items": [{"id": 4, "radarrId": 40, "title": "Dune"}], "totalCount": 1}))
    respx.get(f"{L}/TranslationRequest/requests").mock(return_value=httpx.Response(200, json={"items": [REQ, DONE], "totalCount": 2}))
    respx.get(f"{L}/TranslationRequest/11").mock(return_value=httpx.Response(200, json={**REQ, "progress": 42}))
    respx.get(f"{L}/Setting/target_languages").mock(return_value=httpx.Response(200, json=json.dumps([{"name": "Arabic", "code": "ar"}, {"name": "French", "code": "fr"}])))
    respx.get(f"{L}/Setting/source_languages").mock(return_value=httpx.Response(200, json="[]"))
    t = authed.get("/api/timeline", params={"type": "movie", "tmdb": 438631}).json()
    step = next(s for s in t["steps"] if s["key"] == "translated")
    assert step["state"] == "active" and "Translated to French" in step["detail"] and "Translating to Arabic (42%)" in step["detail"]
    assert step["translate"]["integration_id"] == iid and step["translate"]["media_id"] == 4 and step["translate"]["media_type"] == "Movie"
    assert step["translate"]["done"] == ["fr"] and step["href"].startswith(f"/app/{iid}/jobs")
    assert rid


@respx.mock
def test_bazarr_says_when_it_started_as_a_date(authed):
    iid = add(authed, type="bazarr", name="Bazarr", host="10.0.0.77", port=6767, credentials={"api_key": "k"})
    b = "http://10.0.0.77:6767/api"
    respx.get(f"{b}/system/status").respond(json={"data": {"bazarr_version": "1.5", "start_time": 1767225600.91}})
    respx.get(f"{b}/system/health").respond(json={"data": []})
    respx.get(f"{b}/badges").respond(json={})
    rows = authed.get(f"/api/apps/{iid}/status").json()["sections"][0]["rows"]
    assert {"label": "Started", "value": "2026-01-01T00:00:00+00:00", "tone": None} in rows
