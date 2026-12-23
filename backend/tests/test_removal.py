"""Deleting a title everywhere: what it finds, what it leaves alone, and in which order things go."""
import httpx
import pytest
import respx

from app.connectors.base import same_title
from app.connectors.media_arr import TimelineMixin
from app.db import Integration, SessionLocal

R, S = "http://10.0.0.5:7878/api/v3", "http://10.0.0.4:8989/api/v3"
SE, Q, J = "http://10.0.0.6:5055/api/v1", "http://10.0.0.7:8080/api/v2", "http://10.0.0.8:8096"
A, B, C = "a" * 40, "b" * 40, "c" * 40
DUNE = {"type": "movie", "tmdb": 438631, "title": "Dune", "year": 2021}


def add(c, type_, host, port, options=None, **creds):
    r = c.post("/api/integrations", json={"type": type_, "name": {"qbittorrent": "qBittorrent"}.get(type_, type_.title()), "host": host, "port": port, "credentials": creds or {"api_key": "k"}, "options": options or {}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def ok(data=None, **kw):
    return httpx.Response(200, json=data if data is not None else {}, **kw)


class World:
    """Made-up apps that lose what gets deleted, and remember in which order."""
    def __init__(self, m):
        self.m = m
        self.log, self.movies = [], [
            {"id": 4, "title": "Dune", "year": 2021, "tmdbId": 438631, "imdbId": "tt1160419", "hasFile": True, "sizeOnDisk": 5000, "path": "/movies/Dune (2021)"},
            {"id": 5, "title": "Dune", "year": 1984, "tmdbId": 841, "hasFile": True, "sizeOnDisk": 4000, "path": "/movies/Dune (1984)"}]
        self.torrents = [{"hash": A, "name": "Dune.2021.1080p", "state": "stalledUP", "progress": 1, "size": 5000, "save_path": "/dl", "content_path": "/dl/Dune.2021.1080p"},
                         {"hash": B, "name": "Dune.1984.1080p", "state": "stalledUP", "progress": 1, "size": 4000, "save_path": "/dl", "content_path": "/dl/Dune.1984.1080p"}]
        self.history = [{"movieId": 4, "eventType": "grabbed", "downloadId": A.upper()}, {"movieId": 5, "eventType": "grabbed", "downloadId": B.upper()}]
        self.episodes = []
        self.queue, self.folder_stays, self.fail = [], False, set()
        self.jelly = [{"Id": "j1", "Name": "Dune", "ProviderIds": {"Tmdb": "438631"}, "Path": "/media/movies/Dune (2021)/Dune.mkv", "MediaSources": [{"Size": 5000}]},
                      {"Id": "j2", "Name": "Dune", "ProviderIds": {"Tmdb": "841"}, "Path": "/media/movies/Dune (1984)/Dune.mkv"}]
        m.get(f"{R}/movie").mock(side_effect=lambda q: ok(self.movies))
        m.get(url__regex=rf"{R}/movie/\d+$").mock(side_effect=lambda q: ok(next(x for x in self.movies if str(x["id"]) == q.url.path.split("/")[-1])))
        m.delete(url__regex=rf"{R}/movie/\d+").mock(side_effect=self._movie)
        m.get(f"{R}/qualityprofile").respond(json=[])
        m.get(f"{R}/config/mediamanagement").respond(json={"recycleBin": ""})
        m.get(f"{R}/filesystem").mock(side_effect=lambda q: ok({"directories": [{"path": x["path"] + "/"} for x in self.movies] + ([{"path": "/movies/Dune (2021)/"}] if self.folder_stays else [])}))
        m.get(f"{R}/history/movie").mock(side_effect=lambda q: ok([h for h in self.history if str(h["movieId"]) == q.url.params["movieId"]]))
        m.get(f"{R}/history").mock(side_effect=lambda q: ok({"records": [h for h in self.history if h["downloadId"] == q.url.params.get("downloadId", h["downloadId"])]}))
        m.get(f"{R}/queue").mock(side_effect=lambda q: ok({"totalRecords": len(self.queue), "records": self.queue}))
        m.get(url__regex=rf"{SE}/movie/\d+$").mock(side_effect=lambda q: ok({"externalIds": {"imdbId": "tt1160419"}, "mediaInfo": {"id": 31, "status": 5, "requests": [{"id": 1, "requestedBy": {"displayName": "Mona"}}]}}))
        m.delete(f"{SE}/media/31").mock(side_effect=lambda q: self._do("seerr", 204))
        m.post(f"{Q}/auth/login").respond(text="Ok.")
        m.get(f"{Q}/transfer/info").respond(json={})
        m.get(f"{Q}/app/webapiVersion").respond(text="2.11.4")
        m.get(f"{Q}/transfer/speedLimitsMode").respond(text="0")
        m.get(f"{Q}/torrents/categories").respond(json={})
        m.get(f"{Q}/torrents/info").mock(side_effect=lambda q: ok(self.torrents))
        m.post(f"{Q}/torrents/delete").mock(side_effect=self._torrent)
        m.get(f"{J}/Items").mock(side_effect=self._items)
        m.delete(url__regex=rf"{J}/Items/\w+$").mock(side_effect=lambda q: self._do("jellyfin " + q.url.path.split("/")[-1], 204))
        m.post(f"{J}/Library/Media/Updated").mock(side_effect=lambda q: self._do("jellyfin told", 204))

    def _do(self, what, code=200):
        if what.split()[0] in self.fail:
            return httpx.Response(500, text="nope")
        self.log.append(what)
        return httpx.Response(code)

    def _items(self, q):
        """Like the real one: a title in a collection is only listed when it's asked not to list the collection instead."""
        p = q.url.params
        apart = "Ids" in p or p.get("CollapseBoxSetItems") == "false"
        if "ParentId" in p:
            return ok({"Items": self.episodes})
        return ok({"Items": [x for x in self.jelly if x["Id"] in p.get("Ids", x["Id"]).split(",") and (apart or not x.get("in_collection"))]})

    def _movie(self, q):
        i = int(q.url.path.split("/")[-1])
        r = self._do(f"radarr {i} files={q.url.params['deleteFiles']} exclude={q.url.params['addImportExclusion']}")
        if r.status_code == 200:
            self.movies = [x for x in self.movies if x["id"] != i]
        return r

    def _torrent(self, q):
        form = dict(x.split("=") for x in q.content.decode().split("&"))
        r = self._do(f"qbit {form['hashes']} files={form['deleteFiles']}")
        if r.status_code == 200:
            self.torrents = [t for t in self.torrents if t["hash"] != form["hashes"]]
        return r


@pytest.fixture
def world(authed, monkeypatch):
    monkeypatch.setattr(TimelineMixin, "FOLDER_CHECKS", 1)
    with respx.mock(assert_all_called=False) as m:
        w = World(m)
        w.ids = {"radarr": add(authed, "radarr", "10.0.0.5", 7878), "seerr": add(authed, "seerr", "10.0.0.6", 5055),
                 "qbit": add(authed, "qbittorrent", "10.0.0.7", 8080, username="u", password="p"), "jelly": add(authed, "jellyfin", "10.0.0.8", 8096)}
        w.c = authed
        w.plan = lambda **k: authed.post("/api/titles/removal", json={**DUNE, **k}).json()
        w.run = lambda key=None, **k: authed.post("/api/titles/remove", json={**DUNE, "key": key or w.plan()["key"], **k})
        yield w


def test_the_plan_lists_only_this_title_and_changes_nothing(world):
    p = world.plan()
    assert p["blocked"] is None and world.log == []
    assert [(i["what"], i["title"], i["size"]) for i in p["items"]] == [("download", "Dune.2021.1080p", 5000), ("library", "Files and library entry", 5000), ("request", "1 request", None)]
    assert p["items"][1]["detail"] == "/movies/Dune (2021)" and "Mona" in p["items"][2]["detail"]
    assert [f["app"]["type"] for f in p["follows"]] == ["jellyfin"]  # its entry goes with the files
    assert not any(k.startswith("_") for x in [p, *p["items"], *p["follows"]] for k in x)


def test_jellyfin_is_found_when_the_title_is_in_a_collection(world):
    world.jelly[0]["in_collection"] = True
    assert [f["app"]["type"] for f in world.plan()["follows"]] == ["jellyfin"]
    assert world.run().json()["ok"] and "jellyfin told" in world.log


def test_everything_goes_in_order_and_the_other_dune_stays(world):
    r = world.run(exclude=True)
    assert r.status_code == 200 and r.json()["ok"], r.text
    assert world.log == [f"qbit {A} files=true", "radarr 4 files=true exclude=true", "seerr", "jellyfin told"]
    assert [m["id"] for m in world.movies] == [5] and [t["hash"] for t in world.torrents] == [B]
    entry = next(a for a in world.c.get("/api/audit").json() if a["action"] == "title.delete")
    assert entry["target"] == "Dune (2021)" and len(entry["details"]["deleted"]) == 3


def test_a_name_is_never_enough(world):
    assert world.c.post("/api/titles/removal", json={"type": "movie", "title": "Dune"}).status_code == 422
    assert world.c.post("/api/titles/remove", json={"type": "movie", "title": "Dune", "key": "0" * 16}).status_code == 422
    assert not [i for i in world.plan(tmdb=999)["items"] if i["what"] in ("library", "download", "media")]
    assert world.log == []


def test_a_download_with_another_title_in_it_stays(world):
    world.history.append({"movieId": 5, "eventType": "grabbed", "downloadId": A.upper()})
    d = world.plan()["items"][0]
    assert "other titles" in d["keep"]
    assert world.run().json()["ok"] and not any(x.startswith("qbit") for x in world.log)


def test_the_same_files_for_another_tracker_go_too(world):
    world.torrents.append({**world.torrents[0], "hash": C})
    assert world.run().json()["ok"]
    assert [x for x in world.log if x.startswith("qbit")] == [f"qbit {A} files=true", f"qbit {C} files=true"]


def test_nothing_is_deleted_when_it_changed_in_the_meantime(world):
    key = world.plan()["key"]
    world.history[1]["movieId"] = 4  # another download turned up
    r = world.run(key)
    assert r.status_code == 409 and "nothing was deleted" in r.json()["detail"] and world.log == []


def test_a_download_that_wont_go_leaves_the_rest_for_another_try(world):
    world.fail = {"qbit"}
    r = world.run().json()
    assert not r["ok"] and world.log == [] and [x["ok"] for x in r["results"]] == [False] * 3
    world.fail = set()
    assert world.run().json()["ok"] and len(world.log) == 4


def test_files_that_stay_on_the_disk_are_reported(world):
    world.folder_stays = True
    r = world.run().json()
    lib = next(x for x in r["results"] if x["what"] == "library")
    assert not r["ok"] and "still on the disk" in lib["error"] and "jellyfin told" not in world.log


def test_it_waits_for_an_import(world):
    world.queue = [{"id": 1, "movieId": 4, "title": "x", "status": "completed", "trackedDownloadState": "importing", "downloadId": A.upper(), "size": 1, "sizeleft": 0}]
    p = world.plan()
    assert "importing" in p["blocked"] and world.run(p["key"]).status_code == 409 and world.log == []


def test_read_only_apps_are_left_alone(world):
    def lock(name, on):
        with SessionLocal() as db:
            db.get(Integration, world.ids[name]).options = {"read_only": on}
            db.commit()
    lock("qbit", True)
    p = world.plan()
    assert "read-only" in p["items"][0]["keep"] and p["blocked"] is None
    lock("radarr", True)
    p = world.plan()
    assert "read-only" in p["blocked"] and world.run(p["key"]).status_code == 409 and world.log == []


def test_a_copy_only_the_media_server_has(world):
    world.jelly.append({"Id": "j3", "Name": "Duna", "ProviderIds": {"Tmdb": "438631"}, "Path": "/media/old/Duna.mkv", "MediaSources": [{"Size": 7 * 10**9}]})
    p = world.plan()
    assert [(i["title"], i["detail"], i["size"]) for i in p["items"] if i["what"] == "media"] == [("Another copy of it", "/media/old/Duna.mkv", 7 * 10**9)]
    assert world.run(p["key"]).json()["ok"] and "jellyfin j3" in world.log and "jellyfin j1" not in world.log


@pytest.mark.parametrize("file,size", [("Dune.strm", 42), ("Dune.mp4", 900_000)])
def test_a_placeholder_is_called_one(world, file, size):
    world.jelly.append({"Id": "j3", "Name": "Dune", "ProviderIds": {"Tmdb": "438631"}, "Path": f"/config/missing/Dune/{file}", "MediaSources": [{"Size": size}]})
    p = world.plan()
    assert [i["title"] for i in p["items"] if i["what"] == "media"] == ["Placeholder file, not the movie"]
    assert world.run(p["key"]).json()["ok"] and "jellyfin j3" in world.log


def test_a_placeholder_in_a_folder_of_the_same_name_isnt_radarrs(world):
    world.movies[0].update(hasFile=False, sizeOnDisk=0)
    world.jelly = [{"Id": "j3", "Name": "Dune", "ProviderIds": {"Tmdb": "438631"}, "Path": "/config/missing/Dune (2021)/Dune.strm"}]
    p = world.plan()
    assert [i["what"] for i in p["items"]].count("media") == 1 and not p["follows"]  # Radarr has nothing there to delete


@pytest.mark.parametrize("episodes,label", [
    (["/config/missing/Harbor/S01E01.strm"], "Placeholder files, not the show"),
    (["/config/missing/Harbor/S01E01.strm", None], "Placeholder files, not the show"),
    (["/tv2/Harbor/S01E01.strm", "/tv2/Harbor/S01E02.mkv"], "Its files"), ([], "Its files")])
def test_a_series_is_only_a_placeholder_when_every_episode_is(world, episodes, label):
    world.jelly = [{"Id": "s1", "Name": "Harbor", "ProviderIds": {"Tvdb": "70"}, "Path": "/config/missing/Harbor"}]
    world.episodes = [{"Id": f"e{n}", "Path": p} for n, p in enumerate(episodes)]
    p = world.c.post("/api/titles/removal", json={"type": "series", "tvdb": 70}).json()
    assert [i["title"] for i in p["items"] if i["what"] == "media"] == [label]


@pytest.mark.parametrize("want,have,kind,same", [
    ({"tmdb": 1}, {"tmdb": 1}, "movie", True), ({"tmdb": 1, "imdb": "tt9"}, {"tmdb": 2, "imdb": "tt9"}, "movie", False),
    ({"tmdb": 1}, {"imdb": "tt9"}, "movie", False), ({"imdb": "tt9"}, {"tmdb": 2, "imdb": "tt9"}, "movie", True),
    ({"tmdb": 1, "tvdb": 7}, {"tmdb": 2, "tvdb": "7"}, "series", True), ({}, {}, "movie", False)])
def test_ids_decide(want, have, kind, same):
    assert same_title(want, have, kind) is same


def test_a_series_goes_with_all_its_downloads(authed, monkeypatch):
    monkeypatch.setattr(TimelineMixin, "FOLDER_CHECKS", 1)
    log = []
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{S}/series").mock(side_effect=lambda q: ok([{"id": 9, "title": "Copper Harbor", "tvdbId": 70, "path": "/tv/Copper Harbor", "statistics": {"sizeOnDisk": 9, "episodeFileCount": 2}}]))
        m.get(f"{S}/series/9").respond(json={"id": 9, "path": "/tv/Copper Harbor"})
        m.delete(f"{S}/series/9").mock(side_effect=lambda q: (log.append(dict(q.url.params)), ok())[1])
        m.get(f"{S}/history/series").respond(json=[{"seriesId": 9, "downloadId": x.upper()} for x in (A, A, B)] + [{"seriesId": 9, "downloadId": "SABnzbd_nzo_Ab1"}])
        m.get(f"{S}/history").mock(side_effect=lambda q: ok({"records": [{"seriesId": 9, "downloadId": q.url.params["downloadId"]}]}))
        m.get(f"{S}/queue").respond(json={"totalRecords": 0, "records": []})
        m.get(f"{S}/qualityprofile").respond(json=[])
        m.get(f"{S}/filesystem").respond(json={"directories": []})
        m.post(f"{Q}/auth/login").respond(text="Ok.")
        m.get(f"{Q}/app/webapiVersion").respond(text="2.11.4")
        m.get(f"{Q}/torrents/info").mock(side_effect=lambda q: ok([{"hash": h, "name": h[:3], "state": "stalledUP", "progress": 1} for h in (A, B, C)]))
        m.post(f"{Q}/torrents/delete").mock(side_effect=lambda q: (log.append(q.content.decode()[7:10]), ok())[1])
        m.route().mock(return_value=httpx.Response(404))
        add(authed, "sonarr", "10.0.0.4", 8989)
        add(authed, "qbittorrent", "10.0.0.7", 8080, username="u", password="p")
        body = {"type": "series", "tvdb": 70}
        p = authed.post("/api/titles/removal", json=body).json()
        assert [i["title"] for i in p["items"]] == ["aaa", "bbb", "Files and library entry"]
        assert authed.post("/api/titles/remove", json={**body, "key": p["key"]}).json()["ok"]
    assert log == ["aaa", "bbb", {"deleteFiles": "true", "addImportListExclusion": "false"}]


@pytest.mark.parametrize("known", [True, False])
def test_seerr_is_found_through_sonarrs_ids(authed, known):
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{S}/series").respond(json=[{"id": 9, "title": "Copper Harbor", "tvdbId": 70, "path": "/tv/Copper Harbor", **({"tmdbId": 71} if known else {})}])
        m.get(f"{S}/history/series").respond(json=[])
        m.get(f"{S}/queue").respond(json={"totalRecords": 0, "records": []})
        m.get(f"{S}/qualityprofile").respond(json=[])
        m.get(f"{SE}/tv/71").respond(json={"mediaInfo": {"id": 31, "status": 4, "requests": [{"id": 1}]}})
        m.route().mock(return_value=httpx.Response(404))
        add(authed, "sonarr", "10.0.0.4", 8989)
        add(authed, "seerr", "10.0.0.6", 5055)
        item = authed.post("/api/titles/removal", json={"type": "series", "tvdb": 70}).json()["items"][-1]
    assert item["what"] == "request" and bool(item["keep"]) is not known  # never left out without a word


def test_sabnzbd_jobs_go_from_the_queue_and_the_history(world):
    sab, there = "http://10.0.0.9:8085/api", {"q": ["SABnzbd_nzo_Ab1", "SABnzbd_nzo_Zz9"], "h": ["SABnzbd_nzo_Cd2"]}
    for did in ("SABnzbd_nzo_Ab1", "SABnzbd_nzo_Cd2"):
        world.history.append({"movieId": 4, "eventType": "grabbed", "downloadId": did})

    def answer(q):
        p = q.url.params
        if p.get("name") == "delete":
            world.log.append(f"sab {p['mode']} {p['value']} files={p['del_files']}")
            there[p["mode"][0]].remove(p["value"])
            return ok({"status": True})
        slots = [{"nzo_id": i, "filename": i, "name": i, "status": "Downloading" if p["mode"] == "queue" else "Failed", "percentage": "40", "mb": "10", "mbleft": "6"} for i in there.get(p["mode"][0], [])]
        return ok({p["mode"]: {"slots": slots}} if p["mode"] in ("queue", "history") else {})
    world.m.get(sab).mock(side_effect=answer)
    add(world.c, "sabnzbd", "10.0.0.9", 8085)
    assert world.run().json()["ok"]
    assert [x for x in world.log if x.startswith("sab")] == ["sab queue SABnzbd_nzo_Ab1 files=1", "sab history SABnzbd_nzo_Cd2 files=1"]
    assert there == {"q": ["SABnzbd_nzo_Zz9"], "h": []}  # somebody else's job stays
