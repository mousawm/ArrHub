"""Deleting only the files of a movie, an episode or a season: the title stays, and nothing else goes."""
import json

import httpx
import pytest
import respx

R, S = "http://10.0.0.5:7878/api/v3", "http://10.0.0.4:8989/api/v3"
Q, J = "http://10.0.0.7:8080/api/v2", "http://10.0.0.8:8096"
A = "a" * 40


def add(c, type_, host, port, options=None, name=None, **creds):
    r = c.post("/api/integrations", json={"type": type_, "name": name or {"qbittorrent": "qBittorrent"}.get(type_, type_.title()), "host": host, "port": port, "credentials": creds or {"api_key": "k"}, "options": options or {}})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def ok(data=None):
    return httpx.Response(200, json=data if data is not None else {})


class World:
    """A show with four episodes in three files and a movie, in made-up apps that remember what was asked of them."""
    def __init__(self, m):
        self.log, self.fail, self.silent, self.queue = [], set(), set(), []
        self.movie = {"id": 4, "title": "Dune", "year": 2021, "tmdbId": 438631, "hasFile": True, "monitored": True, "path": "/movies/Dune (2021)"}
        self.show = {"id": 7, "title": "Severance", "year": 2022, "tvdbId": 371980, "monitored": True, "path": "/tv/Severance"}
        self.files = {40: "Dune.mkv", 71: "Season 1/S01E01.mkv", 72: "Season 1/S01E02-E03.mkv", 73: "Season 2/S02E01.mkv"}
        self.eps = [{"id": i, "seasonNumber": s, "episodeNumber": e, "episodeFileId": f, "monitored": mon} for i, s, e, f, mon in
                    ((1, 1, 1, 71, True), (2, 1, 2, 72, True), (3, 1, 3, 72, True), (4, 2, 1, 73, False), (5, 2, 2, 0, True))]
        self.history = [{"episodeId": 1, "downloadId": A.upper()}, {"episodeId": 4, "downloadId": "gone"}]
        m.get(f"{R}/movie/4").mock(side_effect=lambda q: ok(self.movie))
        m.get(f"{R}/moviefile").mock(side_effect=lambda q: ok(self._files(40)))
        m.get(f"{R}/history/movie").respond(json=[])
        m.put(f"{R}/movie/editor").mock(side_effect=lambda q: self._monitor(q, "movieIds"))
        m.get(f"{S}/series/7").mock(side_effect=lambda q: ok(self.show))
        m.get(f"{S}/episodefile").mock(side_effect=lambda q: ok(self._files(71, 72, 73)))
        m.get(f"{S}/episode").mock(side_effect=lambda q: ok([e | {"hasFile": e["episodeFileId"] in self.files} for e in self.eps]))
        m.get(f"{S}/history/series").mock(side_effect=lambda q: ok(self.history))
        m.put(f"{S}/episode/monitor").mock(side_effect=lambda q: self._monitor(q, "episodeIds"))
        for u in (R, S):
            m.get(f"{u}/config/mediamanagement").respond(json={"recycleBin": ""})
            m.get(f"{u}/queue").mock(side_effect=lambda q: ok({"totalRecords": len(self.queue), "records": self.queue}))
            m.delete(url__regex=rf"{u}/(movie|episode)file/\d+$").mock(side_effect=self._delete)
        m.post(f"{Q}/auth/login").respond(text="Ok.")
        m.get(f"{Q}/transfer/info").respond(json={})
        m.get(f"{Q}/app/webapiVersion").respond(text="2.11.4")
        m.get(f"{Q}/transfer/speedLimitsMode").respond(text="0")
        m.get(f"{Q}/torrents/categories").respond(json={})
        m.get(f"{Q}/torrents/info").mock(side_effect=lambda q: ok([{"hash": A, "name": "Severance.S01E01", "state": "stalledUP", "progress": 1, "size": 1, "save_path": "/dl", "content_path": "/dl/x"}]))
        m.get(f"{J}/Items").mock(side_effect=lambda q: ok({"Items": [] if "ParentId" in q.url.params else [{"Id": "j1", "Name": "Severance", "ProviderIds": {"Tvdb": "371980"}, "Path": "/media/tv/Severance"}]}))
        m.post(f"{J}/Library/Media/Updated").mock(side_effect=lambda q: self._note(f"jellyfin {json.loads(q.content)['Updates'][0]['Path']}"))

    def _files(self, *ids):
        return [{"id": i, "relativePath": self.files[i], "size": 1000 + i} for i in ids if i in self.files]

    def _note(self, what):
        self.log.append(what)
        return ok()

    def _monitor(self, q, key):
        b = json.loads(q.content)
        for e in self.eps:
            if key == "episodeIds" and e["id"] in b[key]:
                e["monitored"] = b["monitored"]
        return self._note(f"monitor {b[key]} {b['monitored']}")

    def _delete(self, q):
        i = int(q.url.path.split("/")[-1])
        if i in self.fail:
            return httpx.Response(500, text="Access denied")
        self.files.pop(i, None)
        self.log.append(f"delete {i}")
        return httpx.Response(500, text="no answer") if i in self.silent else ok()


@pytest.fixture
def world(authed):
    with respx.mock(assert_all_called=False) as m:
        w = World(m)
        w.c = authed
        w.radarr, w.sonarr = add(authed, "radarr", "10.0.0.5", 7878), add(authed, "sonarr", "10.0.0.4", 8989)
        add(authed, "qbittorrent", "10.0.0.7", 8080, username="u", password="p"), add(authed, "jellyfin", "10.0.0.8", 8096)
        base = {"movie": f"/api/apps/{w.radarr}/library/4/files", "show": f"/api/apps/{w.sonarr}/library/7/files"}
        w.plan = lambda what="show", **k: authed.post(f"{base[what]}/plan", json=k).json()
        w.run = lambda what="show", key=None, unmonitor=True, **k: authed.post(f"{base[what]}/delete", json={**k, "key": key or w.plan(what, **k)["key"], "unmonitor": unmonitor})
        yield w


def test_the_plan_names_the_files_and_changes_nothing(world):
    p = world.plan(episode_ids=[1])
    assert [(f["name"], f["episodes"], f["size"]) for f in p["files"]] == [("Season 1/S01E01.mkv", ["S01E01"], 1071)]
    assert p["blocked"] is None and p["monitored"] == 1 and not p["coming"]
    assert [(d["app"]["name"], d["title"]) for d in p["downloads"]] == [("qBittorrent", "Severance.S01E01")]
    assert world.plan("movie")["files"][0]["name"] == "Dune.mkv" and world.plan("movie")["files"][0]["episodes"] == []
    assert len(world.plan()["files"]) == 3 and world.log == []


def test_a_movie_loses_its_file_and_stays(world):
    out = world.run("movie").json()
    assert out["ok"] and out["deleted"] == ["Dune.mkv"]
    assert world.log[:2] == ["monitor [4] False", "delete 40"]  # monitoring first, or it could be fetched again in between
    entry = next(a for a in world.c.get("/api/audit").json() if a["action"] == "library.delete_files")
    assert entry["details"]["deleted"] == ["Dune.mkv"]


def test_an_episode_goes_alone_and_jellyfin_is_told(world):
    assert world.run(episode_ids=[1]).json()["ok"]
    assert world.log == ["monitor [1] False", "delete 71", "jellyfin /media/tv/Severance"]
    assert set(world.files) == {40, 72, 73}


def test_a_file_with_two_episodes_says_so_and_both_stop(world):
    assert world.plan(episode_ids=[2])["files"][0]["episodes"] == ["S01E02", "S01E03"]
    assert world.run(episode_ids=[2]).json()["unmonitored"] == 2 and world.log[0] == "monitor [2, 3] False"


def test_monitoring_can_stay_on(world):
    assert world.run(episode_ids=[1, 2, 3], unmonitor=False).json()["ok"]
    assert [x for x in world.log if x[:3] in ("mon", "del")] == ["delete 71", "delete 72"]


def test_what_was_not_monitored_is_left_as_it_is(world):
    out = world.run(episode_ids=[4]).json()
    assert out["ok"] and out["unmonitored"] == 0 and not any(x.startswith("monitor") for x in world.log)


def test_a_file_that_stays_is_named_and_monitored_again(world):
    world.fail = {72}
    out = world.run(episode_ids=[1, 2, 3]).json()
    assert not out["ok"] and out["deleted"] == ["Season 1/S01E01.mkv"] and out["unmonitored"] == 1
    assert out["failed"][0]["name"] == "Season 1/S01E02-E03.mkv" and "Access denied" in out["failed"][0]["error"]
    assert [e["monitored"] for e in world.eps[:3]] == [False, True, True]
    assert any(a["action"] == "library.delete_files_partly" for a in world.c.get("/api/audit").json())


def test_a_file_that_went_without_an_answer_counts_as_deleted(world):
    world.silent = {71}
    out = world.run(episode_ids=[1]).json()
    assert out["ok"] and out["unmonitored"] == 1 and world.eps[0]["monitored"] is False


def test_only_what_was_shown_is_deleted(world):
    key = world.plan(episode_ids=[1])["key"]
    world.files[75] = world.files.pop(71)
    world.eps[0]["episodeFileId"] = 75
    assert world.run(key=key, episode_ids=[1]).status_code == 409 and world.run(key=key).status_code == 409
    assert world.log == []


def test_it_waits_for_an_import_and_tells_of_a_new_file(world):
    row = {"id": 1, "seriesId": 7, "episodeId": 1, "downloadId": A, "status": "downloading", "trackedDownloadState": "downloading", "size": 1, "sizeleft": 1}
    world.queue = [row]
    p = world.plan(episode_ids=[1])
    assert p["coming"] and p["downloads"] == []  # that one is the new file, not where this one came from
    assert not world.plan(episode_ids=[4])["coming"]
    world.queue = [row | {"trackedDownloadState": "importing"}]
    p = world.plan(episode_ids=[1])
    assert "importing" in p["blocked"] and world.run(key=p["key"], episode_ids=[1]).status_code == 409 and world.log == []


def test_nothing_left_read_only_and_other_apps(world):
    world.files.clear()
    assert "no file" in world.plan(episode_ids=[1])["blocked"]
    ro = add(world.c, "radarr", "10.0.0.5", 7878, {"read_only": True}, "Radarr 4K")
    world.files[40] = "Dune.mkv"
    p = world.c.post(f"/api/apps/{ro}/library/4/files/plan", json={}).json()
    assert "read-only" in p["blocked"]
    assert world.c.post(f"/api/apps/{ro}/library/4/files/delete", json={"key": p["key"]}).status_code == 409
    assert world.c.post(f"/api/apps/{world.sonarr}/library/7/files/plan", json={"episode_ids": []}).status_code == 422  # never "all" by accident
    assert world.log == []
