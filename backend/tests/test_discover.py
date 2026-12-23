"""Discover and synced lists (D42, D43)."""
import json

import httpx
import pytest
import respx

from app.services import lists, sources
from app.services.poller import poller

from test_crossapp import MOVIE, R, SE, add

T = "https://api.themoviedb.org/3"
TR = "https://api.trakt.tv"
S = "http://10.0.0.4:8989/api/v3"
KEY = "0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def fresh():
    sources.clear_cache()
    poller.memo.clear()
    lists.syncing.clear()


def ok(body, **kw):
    return httpx.Response(200, json=body, **kw)


def tmdb_key(c):
    respx.get(f"{T}/configuration").mock(return_value=ok({}))
    assert c.put("/api/discover/keys/tmdb", json={"value": KEY}).json() == {"set": True}


def radarr(c, movies=(MOVIE,), **kw):
    iid = add(c, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"}, **kw)
    poller.cache.clear()
    respx.get(f"{R}/movie").mock(return_value=ok(list(movies)))
    respx.get(f"{R}/queue").mock(return_value=ok({"totalRecords": 0, "records": []}))
    respx.get(f"{R}/qualityprofile").mock(return_value=ok([{"id": 1, "name": "Any"}, {"id": 6, "name": "HD-1080p"}]))
    respx.get(f"{R}/rootfolder").mock(return_value=ok([{"path": "/movies", "freeSpace": 100, "accessible": True}, {"path": "/new", "freeSpace": 900, "accessible": True}]))
    return iid


def movie(i, title, **kw):
    return {"id": i, "media_type": "movie", "title": title, "release_date": "2021-09-15", "poster_path": f"/p{i}.jpg", "genre_ids": [878], "vote_average": 7.81, "overview": "…", **kw}


@respx.mock
def test_key_is_checked_encrypted_and_never_returned(authed):
    respx.get(f"{T}/configuration").mock(return_value=httpx.Response(401, json={}))
    r = authed.put("/api/discover/keys/tmdb", json={"value": KEY})
    assert r.status_code == 400 and KEY not in r.text
    tmdb_key(authed)
    from app.db import KeyValue, SessionLocal
    with SessionLocal() as db:
        assert KEY not in json.dumps(db.get(KeyValue, sources.KEYS_KEY).value)
    st = authed.get("/api/discover/state")
    assert st.json()["keys"] == {"tmdb": True, "trakt": False} and st.json()["provider"] == "tmdb" and KEY not in st.text
    # and it survives an export and import
    exp = authed.post("/api/backup/export", json={"passphrase": "a long passphrase"})
    if exp.status_code == 200:
        assert KEY not in exp.text


@respx.mock
def test_chart_knows_what_you_have(authed):
    tmdb_key(authed)
    radarr(authed)
    respx.get(f"{T}/trending/all/week").mock(return_value=ok({"results": [movie(438631, "Dune"), movie(9, "New one"), {"id": 3, "media_type": "person", "name": "Someone"}], "total_pages": 3}))
    d = authed.get("/api/discover/chart/trending").json()
    assert [x["title"] for x in d["items"]] == ["Dune", "New one"]
    assert d["items"][0]["status"]["state"] == "available" and d["items"][1]["status"] is None
    assert d["items"][0]["poster"] == "/api/discover/image?path=/t/p/w342/p438631.jpg" and d["items"][0]["rating"] == 7.8
    assert authed.get("/api/discover/chart/nope").status_code == 404


@respx.mock
def test_request_goes_straight_to_radarr_with_sensible_defaults(authed):
    used = [{**MOVIE, "id": i, "tmdbId": i, "qualityProfileId": 6, "rootFolderPath": "/movies"} for i in range(3)]
    radarr(authed, used)
    respx.get(f"{R}/movie/lookup/tmdb").mock(return_value=ok({"title": "Arrival", "year": 2016, "tmdbId": 329865, "titleSlug": "329865", "images": []}))
    post = respx.post(f"{R}/movie").mock(return_value=httpx.Response(201, json={"id": 99}))
    r = authed.post("/api/discover/request", json={"type": "movie", "title": "Arrival", "tmdb": 329865})
    assert r.status_code == 200, r.text
    body = json.loads(post.calls[0].request.content)
    assert (body["qualityProfileId"], body["rootFolderPath"], body["monitored"]) == (6, "/movies", True)
    assert body["addOptions"] == {"monitor": "movieOnly", "searchForMovie": True}
    assert r.json()["message"] == "Added to Radarr in HD-1080p, searching now"


@respx.mock
def test_radarr_says_why_it_refuses(authed):
    radarr(authed)
    respx.get(f"{R}/movie/lookup/tmdb").mock(return_value=ok({"title": "Arrival", "tmdbId": 329865}))
    respx.post(f"{R}/movie").mock(return_value=httpx.Response(400, json=[{"propertyName": "Path", "errorMessage": "Path is already configured"}]))
    r = authed.post("/api/discover/request", json={"type": "movie", "title": "Arrival", "tmdb": 329865})
    assert r.status_code == 400 and "already configured" in r.json()["detail"]


@respx.mock
def test_read_only_radarr_gets_no_requests(authed):
    radarr(authed, options={"read_only": True})
    r = authed.post("/api/discover/request", json={"type": "movie", "title": "Arrival", "tmdb": 329865})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]


@respx.mock
def test_show_is_found_by_tvdb_then_by_name(authed):
    add(authed, type="sonarr", name="Sonarr", host="10.0.0.4", port=8989, credentials={"api_key": "k"})
    poller.cache.clear()
    respx.get(f"{S}/series").mock(return_value=ok([]))
    respx.get(f"{S}/qualityprofile").mock(return_value=ok([{"id": 1, "name": "Any"}]))
    respx.get(f"{S}/rootfolder").mock(return_value=ok([{"path": "/tv", "freeSpace": 1}]))
    show = {"title": "Severance", "year": 2022, "tvdbId": 371980, "seasons": [{"seasonNumber": 0}, {"seasonNumber": 1}, {"seasonNumber": 2}]}
    look = respx.get(f"{S}/series/lookup").mock(side_effect=lambda r: ok([show, {**show, "tvdbId": 1, "year": 1999}]))
    post = respx.post(f"{S}/series").mock(return_value=httpx.Response(201, json={"id": 5}))
    assert authed.post("/api/discover/request", json={"type": "series", "title": "Severance", "tvdb": 371980, "seasons": [2]}).status_code == 200
    assert look.calls[0].request.url.params["term"] == "tvdb:371980"
    body = json.loads(post.calls[0].request.content)
    assert [s["monitored"] for s in body["seasons"]] == [False, False, True] and "monitor" not in body["addOptions"]
    assert authed.post("/api/discover/request", json={"type": "series", "title": "Severance", "year": 2022, "tmdb": 95396}).status_code == 200
    assert json.loads(post.calls[1].request.content)["tvdbId"] == 371980 and json.loads(post.calls[1].request.content)["addOptions"]["monitor"] == "all"
    # an ambiguous name is refused rather than guessed
    r = authed.post("/api/discover/request", json={"type": "series", "title": "Severance", "tmdb": 95396})
    assert r.status_code == 400 and post.call_count == 2


@respx.mock
def test_seerr_is_used_when_there_is_one(authed):
    radarr(authed)
    add(authed, type="seerr", name="Seerr", host="10.0.0.6", port=5055, credentials={"api_key": "k"})
    poller.cache.clear()
    respx.get(f"{SE}/request").mock(return_value=ok({"results": [], "pageInfo": {"results": 0}}))
    respx.get(f"{SE}/discover/movies").mock(return_value=ok({"page": 1, "totalPages": 2, "results": [{"id": 9, "mediaType": "movie", "title": "New", "releaseDate": "2024-01-01", "posterPath": "/a.jpg"}]}))
    d = authed.get("/api/discover/chart/movies_popular").json()
    assert d["items"][0]["year"] == 2024 and d["items"][0]["poster"].endswith("/a.jpg")
    post = respx.post(f"{SE}/request").mock(return_value=httpx.Response(201, json={"id": 4, "status": 1}))
    r = authed.post("/api/discover/request", json={"type": "series", "title": "Severance", "tmdb": 95396}).json()
    assert r["state"] == "pending" and json.loads(post.calls[0].request.content) == {"mediaType": "tv", "mediaId": 95396, "seasons": "all"}


@respx.mock
def test_search_works_without_any_key(authed):
    radarr(authed)
    respx.get(f"{R}/movie/lookup").mock(return_value=ok([{"title": "Dune", "year": 2021, "tmdbId": 438631, "images": [
        {"coverType": "poster", "remoteUrl": "https://image.tmdb.org/t/p/original/x.jpg"}]}]))
    d = authed.get("/api/discover/search", params={"q": "dune"}).json()
    assert d["source"] == "arr" and d["items"][0]["poster"] == "/api/discover/image?path=/t/p/w342/x.jpg" and d["items"][0]["status"]["state"] == "available"


def test_image_proxy_only_serves_posters(authed):
    for p in ("/t/p/w342/../../etc/passwd", "http://evil/x.jpg", "/3/movie/1", "/banners/../x.jpg", "/t/p/w9999/a.jpg"):
        assert authed.get("/api/discover/image", params={"path": p}).status_code == 404


# ---- lists --------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,want", [
    ("https://trakt.tv/users/mona/lists/best-sci-fi?sort=rank", ("trakt_list", "mona/best-sci-fi")),
    ("https://app.trakt.tv/users/mona/lists/best-sci-fi", ("trakt_list", "mona/best-sci-fi")),
    ("trakt.tv/users/mona/watchlist", ("trakt_watchlist", "mona")),
    ("https://trakt.tv/lists/official/james-bond", ("trakt_list", "james-bond")),
    ("https://trakt.tv/movies/trending", ("trakt_chart", "movies_trending")),
    ("https://www.themoviedb.org/list/8512-arabic-films", ("tmdb_list", "8512")),
    ("tmdb-chart:shows_popular", ("tmdb_chart", "shows_popular")),
])
def test_links_are_recognised(text, want):
    p = lists.parse(text)
    assert (p["kind"], p["value"]) == want


@pytest.mark.parametrize("text", ["https://evil.example/trakt.tv/users/a/lists/b", "tmdb-chart:nope", "hello", "https://trakt.tv/users/../lists/x"])
def test_other_links_are_refused(text):
    with pytest.raises(sources.SourceError):
        lists.parse(text)


def trakt_key(c):
    respx.get(f"{TR}/movies/trending").mock(return_value=ok([]))
    assert c.put("/api/discover/keys/trakt", json={"value": "client-id"}).status_code == 200


def tk(i, title, **kw):
    return {"type": "movie", "movie": {"title": title, "year": 2020, "ids": {"tmdb": i}, "rating": 7.0, **kw}}


@respx.mock
def test_list_sync_requests_a_few_at_a_time_and_never_brings_back_what_was_removed(authed):
    trakt_key(authed)
    radarr(authed)
    get = respx.get(f"{TR}/users/mona/lists/best/items").mock(return_value=ok([tk(438631, "Dune"), tk(1, "A"), tk(2, "B"), tk(3, "Bad", rating=3.0)], headers={"X-Pagination-Page-Count": "1"}))
    respx.get(f"{R}/movie/lookup/tmdb").mock(side_effect=lambda r: ok({"title": "x", "tmdbId": int(r.url.params["tmdbId"])}))
    post = respx.post(f"{R}/movie").mock(return_value=httpx.Response(201, json={"id": 99}))
    src = {"source": "https://trakt.tv/users/mona/lists/best", "limit": 1, "min_rating": 5}
    p = authed.post("/api/lists/preview", json=src).json()
    assert [x["verdict"] for x in p["items"]] == ["have", "next", "later", "skip"] and p["items"][3]["note"] == "Rated 3.0"
    assert get.calls[0].request.headers["trakt-api-key"] == "client-id" and get.calls[0].request.headers["trakt-api-version"] == "2"
    assert not post.called
    row = authed.post("/api/lists", json={**src, "enabled": False}).json()
    assert row["name"] == "Best"
    assert authed.post("/api/lists", json={**src, "enabled": False}).status_code == 400  # same list twice
    assert authed.post(f"/api/lists/{row['id']}/sync").json()["requested"] == ["A"]
    # Radarr still doesn't list "A" (it was removed again): the list moves on to "B" and leaves "A" alone
    poller.memo.clear()
    assert authed.post(f"/api/lists/{row['id']}/sync").json()["requested"] == ["B"]
    assert authed.post(f"/api/lists/{row['id']}/sync").json()["requested"] == []
    assert post.call_count == 2
    assert {x["state"] for x in authed.get(f"/api/lists/{row['id']}/items").json()} == {"exists", "requested"}
    assert authed.get("/api/brain/log").json()["items"][0]["rule"] == "lists"


@respx.mock
def test_list_waits_when_the_library_is_unreachable(authed):
    trakt_key(authed)
    radarr(authed)
    respx.get(f"{TR}/users/mona/watchlist").mock(return_value=ok([tk(1, "A")]))
    row = authed.post("/api/lists", json={"source": "trakt.tv/users/mona/watchlist", "enabled": False}).json()
    respx.get(f"{R}/movie").mock(return_value=httpx.Response(503))
    poller.memo.clear()
    res = authed.post(f"/api/lists/{row['id']}/sync").json()
    assert not res["ok"] and "can't tell what you already have" in res["error"]


@respx.mock
def test_a_manual_list_shows_its_titles_and_requests_nothing(authed):
    trakt_key(authed)
    radarr(authed)
    respx.get(f"{TR}/users/mona/lists/best/items").mock(return_value=ok([tk(5, "First"), tk(438631, "Dune"), tk(5, "First"), tk(3, "Bad", rating=3.0), tk(None, "No id"), tk(6, "Last")]))
    post = respx.post(f"{R}/movie").mock(return_value=httpx.Response(201, json={"id": 99}))
    row = authed.post("/api/lists", json={"source": "https://trakt.tv/users/mona/lists/best", "mode": "manual", "min_rating": 5}).json()
    assert row["mode"] == "manual" and row["enabled"]
    assert lists.due() == [] and not lists.syncing
    res = authed.post(f"/api/lists/{row['id']}/sync")
    assert res.status_code == 409 and "pick the titles" in res.json()["detail"]
    p = authed.get(f"/api/lists/{row['id']}/titles").json()
    assert [t["title"] for t in p["items"]] == ["First", "Dune", "Last"]
    assert [bool(t["status"]) for t in p["items"]] == [False, True, False]
    assert (p["page"], p["pages"], p["total"]) == (1, 1, 3)
    assert not post.called
    assert authed.get("/api/lists/nope/titles").status_code == 404


@respx.mock
def test_a_long_list_comes_in_pages(authed, monkeypatch):
    monkeypatch.setattr(lists, "PAGE", 2)
    trakt_key(authed)
    radarr(authed)
    respx.get(f"{TR}/users/mona/watchlist").mock(return_value=ok([tk(i, str(i)) for i in range(1, 6)]))
    lid = authed.post("/api/lists", json={"source": "trakt.tv/users/mona/watchlist", "mode": "manual"}).json()["id"]
    pages = [authed.get(f"/api/lists/{lid}/titles?page={n}").json() for n in (1, 2, 3)]
    assert [[t["title"] for t in p["items"]] for p in pages] == [["1", "2"], ["3", "4"], ["5"]]
    assert {p["pages"] for p in pages} == {3}


@respx.mock
def test_a_list_can_switch_between_automatic_and_manual(authed):
    trakt_key(authed)
    lists._save([{"id": "old", "kind": "trakt_watchlist", "value": "mona", "name": "Old", "enabled": True, "limit": 10, "every_hours": 12}])  # from before lists had a mode
    assert authed.get("/api/lists").json()["lists"][0]["mode"] == "auto" and lists.due() == ["old"]
    assert authed.put("/api/lists/old", json={"name": "Old", "mode": "manual"}).json()["mode"] == "manual"
    assert lists.due() == []
    assert authed.put("/api/lists/old", json={"name": "Renamed"}).json()["mode"] == "manual"  # not mentioned: not changed
    assert authed.put("/api/lists/old", json={"name": "Old", "mode": "auto"}).json()["mode"] == "auto"
    assert lists.due() == ["old"]


@respx.mock
@pytest.mark.parametrize("change", ["manual", "pause", "remove"])
def test_a_running_sync_stops_when_the_list_changes(authed, change):
    trakt_key(authed)
    radarr(authed)
    respx.get(f"{TR}/users/mona/watchlist").mock(return_value=ok([tk(i, str(i)) for i in range(1, 6)]))
    respx.get(f"{R}/movie/lookup/tmdb").mock(side_effect=lambda r: ok({"title": "x", "tmdbId": int(r.url.params["tmdbId"])}))
    lists._save([{"id": "a", "kind": "trakt_watchlist", "value": "mona", "name": "A", "mode": "auto", "enabled": True, "limit": 10}])

    def add_movie(_):
        if change == "remove":
            lists.delete("a")
        else:
            lists.update("a", {"mode": "manual"} if change == "manual" else {"enabled": False})
        return httpx.Response(201, json={"id": 99})
    post = respx.post(f"{R}/movie").mock(side_effect=add_movie)
    assert authed.post("/api/lists/a/sync").json()["requested"] == ["1"]
    assert post.call_count == 1
    assert ("a" in lists.state()) == (change != "remove")


@respx.mock
def test_a_paused_list_can_still_be_synced_by_hand(authed):
    trakt_key(authed)
    radarr(authed)
    respx.get(f"{TR}/users/mona/watchlist").mock(return_value=ok([tk(1, "A"), tk(2, "B")]))
    respx.get(f"{R}/movie/lookup/tmdb").mock(side_effect=lambda r: ok({"title": "x", "tmdbId": int(r.url.params["tmdbId"])}))
    respx.post(f"{R}/movie").mock(return_value=httpx.Response(201, json={"id": 99}))
    lists._save([{"id": "a", "kind": "trakt_watchlist", "value": "mona", "name": "A", "enabled": False, "limit": 10}])
    assert authed.post("/api/lists/a/sync").json()["requested"] == ["A", "B"]


def test_a_manual_list_raises_no_sync_alert(authed):
    from app.services import alerts
    lists._save([{"id": "a", "kind": "trakt_watchlist", "value": "mona", "name": "A", "mode": "auto", "enabled": True}])
    lists._set_state("a", {"at": "2026-01-01T00:00:00+00:00", "ok": False, "error": "nope", "requested": [], "failed": []})
    assert "can't sync" in str(alerts.brain_candidates(set()))
    lists.update("a", {"mode": "manual"})
    assert "can't sync" not in str(alerts.brain_candidates(set()))


@respx.mock
def test_backup_carries_keys_and_list_memory(authed):
    from app.db import ListItem, SessionLocal, User
    from app.services import backup
    tmdb_key(authed)
    with SessionLocal() as db:
        db.add(ListItem(list_id="a", key="movie:1", title="A", state="requested"))
        db.commit()
        uid = db.query(User).first().id
        data = backup.collect(db, uid)
        assert data["settings"]["catalog:keys"] == {"tmdb": KEY}
        sources.set_key("tmdb", "")
        db.expire_all()
        backup.plan(db, uid, data)
        backup.apply(db, uid, data)
        assert db.query(ListItem).one().key == "movie:1"
    assert sources.keys() == {"tmdb": KEY}
