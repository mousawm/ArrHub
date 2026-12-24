"""Statistics: the watch history ArrHub keeps, and the numbers made from it. All names are made up."""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.plex import PlexConnector
from app.db import Integration, Play, SessionLocal, User
from app.services import stats
from app.services.poller import StatusSnapshot, poller
from app.services.watching import unit_of, watching, when

J, X, S, R = "http://10.0.0.9:8096", "http://10.0.0.10:32400", "http://10.0.0.5:8989", "http://10.0.0.6:7878"
E, B = "http://10.0.0.7:5055", "http://10.0.0.8:6767"
NOW = datetime(2026, 3, 18, 20, 0, tzinfo=timezone.utc)  # a Wednesday
MIN = timedelta(minutes=1)


def add(c, type_, host, port, **kw):
    r = c.post("/api/integrations", json={"type": type_, "name": kw.pop("name", type_.title()), "host": host, "port": port,
                                          "credentials": {"token": "t"} if type_ == "plex" else {"api_key": "k"}, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def stream(user="u1", item="m1", pos=0, paused=False, name="Paper Moons", method="direct_play", **media):
    return {"id": "s1", "user": {"u1": "Ann", "u2": "Ben"}[user], "device": "Living room TV", "client": "Jellyfin TV", "position_ms": pos * 1000, "paused": paused, "method": method,
            "media": {"item_id": item, "user_id": user, "kind": "movie", "name": name, "series": None, "series_id": None, "season": None, "episode": None, "year": 2020,
                      "runtime": 6000, "image": None, "tmdb": "11", "tvdb": None, "imdb": None} | media}


def plays(**f):
    with SessionLocal() as db:
        return db.query(Play).filter_by(**f).order_by(Play.id).all()


def put(iid=1, source="server", user="u1", unit=None, kind="movie", title="Paper Moons", started=NOW - timedelta(hours=3), seconds=6000, runtime=6000, **kw):
    with SessionLocal() as db:
        p = Play(integration_id=iid, source=source, user_id=user, user_name={"u1": "Ann", "u2": "Ben"}[user], item_id=unit or title, title_id=title, unit=unit or f"{kind}:{title}",
                 kind=kind, title=title, started=started, ended=started + timedelta(seconds=seconds) if started else None, seconds=seconds, runtime=runtime, **kw)
        db.add(p)
        db.commit()
        return p.id


# ---- timing what plays ---------------------------------------------------------------------------------
def test_times_a_play_without_pauses_and_skips(client):
    watching.observe(1, [stream(pos=0)], NOW)
    watching.observe(1, [stream(pos=30)], NOW + timedelta(seconds=30))
    assert plays() == []  # half a minute is only looking
    watching.observe(1, [stream(pos=90)], NOW + timedelta(seconds=90))
    watching.observe(1, [stream(pos=100, paused=True)], NOW + 10 * MIN)       # paused after ten seconds
    watching.observe(1, [stream(pos=3000, method="transcode")], NOW + 11 * MIN)  # skipped ahead: only the minute counts
    watching.observe(1, [stream(pos=2000)], NOW + 12 * MIN)                      # went back: the minute counts
    p, = plays()
    assert (p.seconds, p.source, p.user_name, p.device, p.method) == (90 + 10 + 60 + 60, "seen", "Ann", "Living room TV", "transcode")
    watching.observe(1, [], NOW + 13 * MIN)
    watching.observe(1, [stream(pos=2000)], NOW + 20 * MIN)  # carries on after a break: still the same play
    watching.observe(1, [stream(pos=2060)], NOW + 21 * MIN)
    assert [x.seconds for x in plays()] == [280]
    watching.observe(1, [], NOW + 22 * MIN)
    watching.observe(1, [stream(pos=0)], NOW + timedelta(hours=9))  # hours later it's another one
    watching.observe(1, [stream(pos=120)], NOW + timedelta(hours=9) + 2 * MIN)
    assert [x.seconds for x in plays()] == [280, 120]


def test_a_gap_in_polling_only_counts_how_far_it_got(client):
    watching.observe(1, [stream(pos=0)], NOW)
    watching.observe(1, [stream(pos=600)], NOW + timedelta(hours=2))
    assert plays()[0].seconds == 600
    watching.observe(1, [stream(pos=0)], NOW + timedelta(hours=4))  # started over at some point: nobody knows how long it ran
    assert plays()[0].seconds == 600


async def test_poller_feeds_each_sample_once(authed, monkeypatch):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    monkeypatch.setattr(watching, "start_sync", lambda r, force=False: None)
    seen = []
    monkeypatch.setattr(watching, "observe", lambda i, s, now: seen.append((i, len(s))))
    poller.cache[iid] = StatusSnapshot(id=iid, state="online", checked_at=NOW)
    poller.summaries[iid] = {"streams": [stream()]}
    await watching.on_cycle()
    await watching.on_cycle()
    assert seen == [(iid, 1)]
    poller.cache[iid] = StatusSnapshot(id=iid, state="offline", checked_at=NOW + MIN)
    await watching.on_cycle()
    assert len(seen) == 1
    poller.forget(iid)


# ---- what the servers remember --------------------------------------------------------------------------
def jf_item(id_, name, at, series=None, s=None, e=None, minutes=50, **kw):
    d = {"Id": id_, "Name": name, "Type": "Episode" if series else "Movie", "RunTimeTicks": minutes * 600_000_000, "UserData": {"Played": True, "PlayCount": 1, "LastPlayedDate": at}}
    if series:
        d |= {"SeriesName": series, "SeriesId": f"id-{series}", "ParentIndexNumber": s, "IndexNumber": e, "ProviderIds": {"Tvdb": "999"}}
    else:
        d |= {"ProductionYear": 2020, "ProviderIds": {"Tmdb": "11"}}
    return d | kw


def jellyfin(history, titles=None, users=None):
    """A stand-in Jellyfin. `history` is per user and can be changed later on."""
    respx.get(f"{J}/Users").mock(return_value=httpx.Response(200, json=users or [
        {"Id": "u1", "Name": "Ann", "LastActivityDate": "2026-03-18T19:00:00.1234567Z"}, {"Id": "u2", "Name": "Ben"}]))
    lib = titles if titles is not None else [
        {"Id": "m1", "Type": "Movie", "Name": "Paper Moons", "ProductionYear": 2020, "ProviderIds": {"Tmdb": "11"}},
        {"Id": "id-Harbour Lights", "Type": "Series", "Name": "Harbour Lights", "ProductionYear": 2021, "ProviderIds": {"Tvdb": "22", "Tmdb": "33"}}]

    def items(req):
        q = req.url.params
        if "Ids" in q:
            got = [{"Id": i} for i in q["Ids"].split(",") if i in jellyfin.present]
        elif "userId" in q:
            assert q["Filters"] == "IsPlayed"
            got = history.get(q["userId"], [])
        else:
            got = lib
        return httpx.Response(200, json={"Items": got, "TotalRecordCount": len(got)})
    respx.get(f"{J}/Items").mock(side_effect=items)


@pytest.fixture(autouse=True)
def _present():
    jellyfin.present = set()
    poller.memo.clear()  # kept between tests, and ids start at 1 again in each
    yield
    poller.memo.clear()


def test_when_reads_both_kinds_of_time():
    assert when("2026-03-18T19:00:00.1234567Z").isoformat().startswith("2026-03-18T19:00:00.123456")
    assert when(1773860400) == when("1773860400") == datetime(2026, 3, 18, 19, 0, tzinfo=timezone.utc)
    assert when("0001-01-01T00:00:00") is None and when(None) is None and when("soon") is None


@respx.mock
async def test_jellyfin_history_is_read_and_never_counted_twice(authed):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    history = {"u1": [jf_item("m1", "Paper Moons", "2026-03-10T20:00:00Z"),
                      jf_item("m1-copy", "Paper Moons", "2026-03-10T20:00:00Z", RunTimeTicks=None),  # the same movie in a second library
                      jf_item("e1", "Pilot", "2026-03-11T20:00:00Z", "Harbour Lights", 1, 1)],
               "u2": [jf_item("e1", "Pilot", None, "Harbour Lights", 1, 1)]}
    jellyfin(history)
    with SessionLocal() as db:
        row = db.get(Integration, iid)
    await watching.start_sync(row, force=True)
    assert not watching.errors
    a, b, c = sorted(plays(), key=lambda p: (p.user_id, p.kind == "movie"))
    assert (a.title, a.episode, a.tvdb, a.tmdb, a.year, a.seconds, a.source) == ("Harbour Lights", "S01E01 · Pilot", "22", "33", 2021, 3000, "server")
    assert (b.title, b.tmdb, b.seconds, b.user_name) == ("Paper Moons", "11", 3000, "Ann")
    assert c.user_name == "Ben" and c.started is None
    await watching.start_sync(row, force=True)
    assert len(plays()) == 3

    # watched again: Jellyfin only knows the new time, ArrHub keeps both
    history["u1"][0]["UserData"]["LastPlayedDate"] = history["u1"][1]["UserData"]["LastPlayedDate"] = "2026-03-15T20:00:00Z"
    history["u2"][0]["UserData"]["LastPlayedDate"] = "2026-03-01T20:00:00Z"  # and now it knows when Ben did
    await watching.start_sync(row, force=True)
    assert len(plays(unit="movie:paper moons:2020")) == 2
    ben, = plays(user_id="u2")
    assert ben.started is not None

    # a play ArrHub timed itself isn't added again
    watching.observe(iid, [stream(user="u2", pos=0)], NOW)
    watching.observe(iid, [stream(user="u2", pos=600)], NOW + 10 * MIN)
    history["u2"].append(jf_item("m1", "Paper Moons", (NOW - timedelta(seconds=20)).isoformat()))
    await watching.start_sync(row, force=True)
    assert [p.source for p in plays(user_id="u2", kind="movie")] == ["seen"]


@respx.mock
async def test_marked_as_not_watched_goes_but_deleted_titles_stay(authed):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    history = {"u1": [jf_item("m1", "Paper Moons", "2026-03-10T20:00:00Z"), jf_item("e1", "Pilot", "2026-03-11T20:00:00Z", "Harbour Lights", 1, 1)]}
    jellyfin(history)
    with SessionLocal() as db:
        row = db.get(Integration, iid)
    await watching.start_sync(row, force=True)
    history["u1"] = []
    jellyfin.present = {"e1"}  # the episode is still there, so it was marked as not watched; the movie was deleted
    await watching.start_sync(row, force=True)
    assert [p.title for p in plays()] == ["Paper Moons"]


@respx.mock
async def test_plex_history_keeps_every_play(client):
    respx.get(f"{X}/accounts").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Account": [{"id": 0, "name": ""}, {"id": 1, "name": "Ann"}]}}))
    at = int(NOW.timestamp())
    respx.get(f"{X}/status/sessions/history/all").mock(return_value=httpx.Response(200, json={"MediaContainer": {"totalSize": 4, "Metadata": [
        {"ratingKey": "7", "type": "movie", "title": "Paper Moons", "year": 2020, "accountID": 1, "viewedAt": at},
        {"ratingKey": "7", "type": "movie", "title": "Paper Moons", "year": 2020, "accountID": 1, "viewedAt": at - 86400 * 9},
        {"ratingKey": "8", "type": "episode", "title": "Pilot", "grandparentTitle": "Harbour Lights", "grandparentKey": "/library/metadata/5", "parentIndex": 1, "index": 1, "accountID": 1, "viewedAt": at},
        {"ratingKey": "9", "type": "track", "title": "Song", "accountID": 1, "viewedAt": at}]}}))
    meta = respx.get(url__startswith=f"{X}/library/metadata/").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Metadata": [
        {"ratingKey": "7", "duration": 6_000_000}, {"ratingKey": "8", "duration": 1_800_000}]}}))
    c = PlexConnector(ConnectionConfig(host="10.0.0.10", port=32400, credentials={"token": "t"}), memo={})
    hist = await c.watch_history()
    assert [(h["user"], h["media"]["kind"], h["media"]["runtime"]) for h in hist] == [("Ann", "movie", 6000), ("Ann", "movie", 6000), ("Ann", "episode", 1800)]
    assert hist[2]["media"]["series_id"] == "5"
    assert watching.store(1, hist, {"5": {"kind": "series", "title": "Harbour Lights", "year": 2021, "tvdb": "22"}}, c.HISTORY_KEEPS) == 3
    assert watching.store(1, hist, {}, c.HISTORY_KEEPS) == 0
    assert plays(kind="episode")[0].tvdb == "22"
    await c.watch_history()
    assert meta.call_count == 1  # how long titles are is remembered


@respx.mock
async def test_streams_carry_what_the_history_needs():
    respx.get(f"{J}/Sessions").mock(return_value=httpx.Response(200, json=[
        {"Id": "a", "UserId": "u1", "UserName": "Ann", "NowPlayingItem": {"Id": "e1", "Type": "Episode", "Name": "Pilot", "SeriesName": "Harbour Lights", "SeriesId": "s1", "ParentIndexNumber": 1,
                                                                        "IndexNumber": 1, "RunTimeTicks": 18_000_000_000}, "PlayState": {}},
        {"Id": "b", "UserId": "u1", "UserName": "Ann", "NowPlayingItem": {"Id": "t1", "Type": "Audio", "Name": "Song"}, "PlayState": {}}]))
    c = JellyfinConnector(ConnectionConfig(host="10.0.0.9", port=8096, credentials={"api_key": "k"}), memo={})
    ep, song = await c.sessions()
    assert (ep["media"]["user_id"], ep["media"]["series_id"], ep["media"]["runtime"], unit_of(ep["media"])) == ("u1", "s1", 1800, "episode:harbour lights:1:1")
    assert song["media"] is None


# ---- the numbers ------------------------------------------------------------------------------------------
@pytest.fixture
def quiet(monkeypatch):
    """No media server is asked; what's in the table is what there is."""
    async def ensure(rows, timeout):
        return None
    monkeypatch.setattr(watching, "ensure", ensure)


def numbers(authed, days=30, person=None, people=True, tz="UTC"):
    with SessionLocal() as db:
        rows = db.query(Integration).filter(Integration.enabled.is_(True)).all()
        return asyncio.run(stats.watched(db, rows, days, tz, person, people, now=NOW))


def test_watching_numbers(authed, quiet):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    watching.viewers[iid] = [{"id": "u1", "name": "Ann", "last_seen": "2026-03-18T19:00:00Z"}, {"id": "u2", "name": "Ben", "last_seen": None}, {"id": "u3", "name": "Cat", "last_seen": None}]
    put(iid, tmdb="11", year=2020)                                                                                     # 17:00 to 18:40
    put(iid, "seen", "u2", kind="episode", title="Harbour Lights", unit="e:1", seconds=1800, runtime=1800, method="transcode", client="Web", device="Laptop", started=NOW - timedelta(days=2))
    put(iid, "seen", "u2", kind="episode", title="Harbour Lights", unit="e:2", seconds=300, runtime=1800, method="direct_play", client="Web", device="Laptop", started=NOW - timedelta(days=1))
    put(iid, "seen", "u2", title="Tin Harvest", seconds=30)                                                            # only looked
    put(iid, "server", "u1", title="Old One", started=NOW - timedelta(days=200))
    put(iid, "server", "u1", title="No Date", started=None)
    for n in range(5):  # a season marked as watched in one go
        put(iid, "server", "u1", kind="episode", title="Glass Orchard", unit=f"g:{n}", started=NOW - timedelta(days=3, seconds=n))
    d = numbers(authed)
    t = d["totals"]
    assert (t["seconds"], t["timed_seconds"], t["plays"], t["people"], t["accounts"]) == (6000 + 2100, 2100, 3, 2, 3)
    assert (t["movies"], t["episodes"], t["shows"], t["undated"]) == (1, 1, 1, 0)  # the second episode was barely started
    assert t["kinds"] == {"movie": 6000, "episode": 2100, "other": 0}
    assert [(x["title"], x["seconds"], x["people"]) for x in d["titles"]] == [("Paper Moons", 6000, ["Ann"]), ("Harbour Lights", 2100, ["Ben"])]
    assert d["titles"][0]["ref"]["tmdb"] == 11
    assert d["over_time"]["unit"] == "day" and len(d["over_time"]["points"]) == 30 and d["over_time"]["points"][-1]["movie"] == 6000
    assert d["hours"][2][17] == 3600 and d["hours"][2][18] == 2400  # Wednesday, spread over the hours it ran through
    assert [(m["key"], m["plays"]) for m in d["streams"]["methods"]] == [("transcode", 1), ("direct_play", 1)]
    assert [(p["name"], p["seconds"], p["plays"]) for p in d["people"]] == [("Ann", 6000, 1), ("Ben", 2100, 2), ("Cat", 0, 0)]
    assert d["people"][2]["last"] is None and d["people"][0]["last"]["title"] == "Paper Moons"

    every = numbers(authed, days=None)
    assert every["totals"]["undated"] == 6 and every["totals"]["seconds"] == 8100 + 6000  # counted as watched, but not as time
    assert "Glass Orchard" not in [x["title"] for x in every["titles"]]  # ticked off, so nobody spent time on it
    assert (every["totals"]["movies"], every["totals"]["episodes"], every["over_time"]["unit"]) == (3, 6, "month")
    assert sum(sum(x[k] for k in ("movie", "episode", "other")) for x in every["over_time"]["points"]) == every["totals"]["seconds"]

    one = numbers(authed, person=f"{iid}:u2", people=False)
    assert one["totals"]["seconds"] == 2100 and "people" not in one and one["titles"][0]["people"] is None
    assert numbers(authed, tz="Asia/Tokyo")["hours"][3][2] == 3600  # 17:00 UTC is Thursday 02:00 there


def test_no_player_and_nothing_watched(authed, quiet):
    assert authed.get("/api/stats/watching").json() == {"servers": []}
    add(authed, "jellyfin", "10.0.0.9", 8096)
    d = authed.get("/api/stats/watching?days=7&tz=Europe/Berlin").json()
    assert d["history"] is False and d["hours"] is None and d["streams"] is None and d["titles"] == []
    assert authed.get("/api/stats/watching?days=8").status_code == 422
    assert authed.get("/api/stats/watching?tz=Not/AZone").status_code == 200


def test_only_admins_see_who_watched(authed, quiet):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    put(iid, started=datetime.now(timezone.utc) - timedelta(hours=5))
    assert authed.get("/api/auth/state").json()["user"]["is_admin"] is True
    d = authed.get("/api/stats/watching").json()
    assert d["people"][0]["name"] == "Ann" and d["titles"][0]["people"] == ["Ann"]
    assert authed.get(f"/api/stats/person?key={iid}:u1").json()["totals"]["plays"] == 1
    assert authed.get("/api/stats/person?key=99:u1").status_code == 404
    with SessionLocal() as db:
        db.query(User).update({User.is_admin: False})
        db.commit()
    d = authed.get("/api/stats/watching")
    assert "people" not in d.json() and d.json()["titles"][0]["people"] is None and "Ann" not in d.text
    assert authed.get(f"/api/stats/person?key={iid}:u1").status_code == 403


def test_history_goes_with_the_app(authed, quiet):
    iid = add(authed, "jellyfin", "10.0.0.9", 8096)
    watching.observe(iid, [stream(pos=0)], NOW)
    watching.observe(iid, [stream(pos=600)], NOW + 10 * MIN)
    assert len(plays()) == 1 and authed.get("/api/stats/watching").json()["servers"][0]["recording_since"]
    assert authed.delete(f"/api/integrations/{iid}").status_code == 200
    assert plays() == []
    again = add(authed, "jellyfin", "10.0.0.9", 8096)
    assert authed.get("/api/stats/watching").json()["servers"][0]["recording_since"] is None and again


# ---- the library --------------------------------------------------------------------------------------------
def arr_apps(authed):
    add(authed, "radarr", "10.0.0.6", 7878)
    add(authed, "sonarr", "10.0.0.5", 8989)
    q = lambda res, size: {"size": size, "quality": {"quality": {"name": "x", "resolution": res}}}  # noqa: E731
    respx.get(url__regex=rf"({R}|{S})/api/v3/qualityprofile").mock(return_value=httpx.Response(200, json=[]))
    this_month = datetime.now(timezone.utc).isoformat()
    respx.get(f"{R}/api/v3/movie").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "title": "Paper Moons", "year": 2020, "tmdbId": 11, "hasFile": True, "sizeOnDisk": 500, "path": "/movies/Paper Moons", "added": this_month, "movieFile": q(2160, 500)},
        {"id": 2, "title": "Tin Harvest", "year": 2019, "tmdbId": 12, "hasFile": True, "sizeOnDisk": 900, "path": "/movies/Tin Harvest", "added": "2001-01-01T00:00:00Z", "movieFile": q(1080, 900)},
        {"id": 3, "title": "Not On Server", "year": 2018, "tmdbId": 13, "hasFile": True, "sizeOnDisk": 100, "path": "/movies/Not On Server", "movieFile": q(0, 100)},
        {"id": 4, "title": "Wanted", "year": 2025, "tmdbId": 14, "hasFile": False, "path": "/movies/Wanted"}]))
    respx.get(f"{S}/api/v3/series").mock(return_value=httpx.Response(200, json=[
        {"id": 5, "title": "Harbour Lights", "year": 2021, "tvdbId": 22, "path": "/tv/Harbour Lights", "added": this_month, "statistics": {"episodeFileCount": 2, "episodeCount": 3, "sizeOnDisk": 700}},
        {"id": 6, "title": "Empty", "tvdbId": 23, "path": "/tv/Empty", "statistics": {"episodeFileCount": 0, "episodeCount": 3}}]))
    files = respx.get(f"{S}/api/v3/episodefile").mock(return_value=httpx.Response(200, json=[q(1080, 300), q(480, 400)]))
    ev = lambda *kinds: httpx.Response(200, json=[{"eventType": k, "date": this_month} for k in kinds])  # noqa: E731
    respx.get(f"{R}/api/v3/history/since").mock(return_value=ev("downloadFolderImported"))
    respx.get(f"{S}/api/v3/history/since").mock(return_value=ev("downloadFolderImported", "downloadFolderImported", "grabbed"))
    return files


@respx.mock
def test_library_numbers(authed):
    files = arr_apps(authed)
    add(authed, "bazarr", "10.0.0.8", 6767)
    respx.get(f"{B}/api/badges").mock(return_value=httpx.Response(200, json={"episodes": 4, "movies": 0}))
    d = authed.get("/api/stats/library").json()
    k = d["disk"]
    assert (k["movies"], k["shows"], k["episodes"], k["size"]) == (3, 1, 2, 2200)
    assert [(f["folder"], f["titles"], f["size"]) for f in k["folders"]] == [("/movies", 3, 1500), ("/tv", 1, 700)]
    assert len(d["added"]) == 12 and (d["added"][-1]["movies"], d["added"][-1]["shows"]) == (1, 1) and d["added"][0]["movies"] == 0
    assert (d["downloads"][-1]["movies"], d["downloads"][-1]["episodes"]) == (1, 2)
    assert (d["subtitles"][0]["episodes"], d["subtitles"][0]["movies"]) == (4, 0)
    assert d["unwatched"] is None and d["requests"] is None and d["players"] == [] and d["errors"] == []
    q = authed.get("/api/stats/quality").json()["qualities"]
    assert [(x["label"], x["movies"], x["episodes"], x["size"]) for x in q] == [("4K", 1, 0, 500), ("1080p", 1, 1, 1200), ("Below 720p", 0, 1, 400), ("Unknown", 1, 0, 100)]
    authed.get("/api/stats/quality")
    assert files.call_count == 1  # the show without files isn't asked, and nothing is asked twice


@respx.mock
def test_never_watched_and_requests(authed):
    arr_apps(authed)
    add(authed, "jellyfin", "10.0.0.9", 8096)
    add(authed, "seerr", "10.0.0.7", 5055)
    lib = [{"Id": "m1", "Type": "Movie", "Name": "Paper Moons", "ProductionYear": 2020, "ProviderIds": {"Tmdb": "11"}},
           {"Id": "m2", "Type": "Movie", "Name": "Tin Harvest", "ProductionYear": 2019, "ProviderIds": {"Tmdb": "12"}},
           {"Id": "id-Harbour Lights", "Type": "Series", "Name": "Harbour Lights", "ProductionYear": 2021, "ProviderIds": {"Tvdb": "22"}}]
    jellyfin({"u2": [jf_item("e1", "Pilot", "2026-03-11T20:00:00Z", "Harbour Lights", 1, 1)]}, lib)
    req = lambda i, kind, tmdb, tvdb=None, status=5: {"id": i, "type": kind, "status": 2, "createdAt": f"2026-01-0{i}T00:00:00Z", "media": {"tmdbId": tmdb, "tvdbId": tvdb, "status": status}}  # noqa: E731
    respx.get(f"{E}/api/v1/request").mock(return_value=httpx.Response(200, json={"results": [
        req(1, "movie", 12), req(2, "movie", 12), req(3, "tv", 33, 22, 4), req(4, "movie", 14, status=3)]}))
    respx.get(f"{E}/api/v1/movie/12").mock(return_value=httpx.Response(200, json={"title": "Tin Harvest", "releaseDate": "2019-05-05", "posterPath": "/p.jpg"}))
    d = authed.get("/api/stats/library").json()
    u = d["unwatched"]
    assert [i["title"] for i in u["items"]] == ["Tin Harvest", "Paper Moons"]  # biggest first
    assert (u["count"], u["size"], u["titles"], u["not_on_server"]) == (2, 1400, 4, 1)
    assert (d["requests"]["arrived"], d["requests"]["watched"], [w["title"] for w in d["requests"]["waiting"]]) == (2, 1, ["Tin Harvest"])


@respx.mock
def test_an_app_that_fails_is_named_and_never_shown_as_zero(authed):
    arr_apps(authed)
    respx.get(f"{S}/api/v3/series").mock(return_value=httpx.Response(500, text="boom"))
    add(authed, "jellyfin", "10.0.0.9", 8096)
    respx.get(f"{J}/Users").mock(return_value=httpx.Response(401))
    d = authed.get("/api/stats/library").json()
    assert (d["disk"]["shows"], d["disk"]["episodes"], d["disk"]["movies"]) == (None, None, 3)
    assert d["added"][-1]["shows"] is None and d["downloads"][-1]["episodes"] is None
    assert d["unwatched"] is None  # without the watch history that would be a guess
    assert {e["name"] for e in d["errors"]} == {"Sonarr", "Jellyfin"}
    q = authed.get("/api/stats/quality").json()
    assert q["qualities"][0]["episodes"] is None and [e["name"] for e in q["errors"]] == ["Sonarr"]
    w = authed.get("/api/stats/watching").json()
    assert "401" in w["servers"][0]["error"] and w["history"] is False
