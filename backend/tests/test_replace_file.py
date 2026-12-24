"""Replacing a bad file: delete it, block the release it came from, and have the app search for another, once."""
import json
import time

import httpx
import pytest
import respx

from app.connectors.radarr import RadarrConnector
from app.services import releases
from test_delete_files import R, S, World, add, ok

PACK, MOVIE = "b" * 40, "c" * 40


def grabbed(i, did, name, **over):
    return {"id": i, "eventType": "grabbed", "date": f"2026-01-01T00:00:{i:02d}Z", "downloadId": did.upper(), "sourceTitle": name, "data": {"indexer": "Nyaa"}, **over}


def imported(i, did, file_id, **over):
    return {"id": i, "eventType": "downloadFolderImported", "date": f"2026-01-02T00:00:{i:02d}Z", "downloadId": did and did.upper(), "sourceTitle": "whatever", "data": {"fileId": str(file_id)}, **over}


class Bad(World):
    """The same apps, with a history that says where the files came from, a blocklist and commands."""
    def __init__(self, m):
        super().__init__(m)
        self.history = [grabbed(11, "a" * 40, "Severance.S01E01", episodeId=1), imported(12, "a" * 40, 71, episodeId=1),
                        *(grabbed(20 + e, PACK, "Severance.S01.PACK", episodeId=e) for e in (1, 2, 3)), imported(29, PACK, 72, episodeId=2), imported(30, PACK, 72, episodeId=3),
                        imported(31, None, 73, episodeId=4)]  # season 2 was put there by hand
        self.movie_history = [grabbed(41, MOVIE, "Dune.CAM", movieId=4), imported(42, MOVIE, 40, movieId=4)]
        self.movie["isAvailable"] = True
        self.blocklist, self.commands, self.own, self.block_works = [], [{"id": 1, "name": "RssSync", "status": "completed", "body": {}}], None, True
        m.get(f"{R}/history/movie").mock(side_effect=lambda q: ok(self.movie_history))
        for u, key, one in ((S, "seriesId", 7), (R, "movieId", 4)):
            m.post(url__regex=rf"{u}/history/failed/\d+$").mock(side_effect=lambda q, key=key, one=one: self._fail(q, key, one))
            m.get(f"{u}/blocklist").mock(side_effect=lambda q: ok({"totalRecords": len(self.blocklist), "records": self.blocklist}))
            m.get(f"{u}/command").mock(side_effect=lambda q: ok(self.commands))
            m.post(f"{u}/command").mock(side_effect=self._command)

    def _fail(self, q, key, one):
        i = int(q.url.path.split("/")[-1])
        self.log.append(f"block {i}")
        if self.block_works:
            self.blocklist.append({"id": 1, key: one, "sourceTitle": next(h for h in [*self.history, *self.movie_history] if h["id"] == i)["sourceTitle"]})
        if self.own:
            self.commands.append({"id": 50, "status": "queued", "trigger": "unspecified", **self.own})
        return ok()

    def _command(self, q):
        if "command" in self.fail:
            return httpx.Response(500, json={"message": "Busy"})
        b = json.loads(q.content)
        self.log.append(f"{b.pop('name')} {b}")
        return ok({"id": 60, "name": "Search", "status": "queued"})


@pytest.fixture
def world(authed):
    releases._searches.clear()
    with respx.mock(assert_all_called=False) as m:
        w = Bad(m)
        w.m = m
        w.c = authed
        w.radarr, w.sonarr = add(authed, "radarr", "10.0.0.5", 7878), add(authed, "sonarr", "10.0.0.4", 8989)
        base = {"movie": f"/api/apps/{w.radarr}/library/4/files", "show": f"/api/apps/{w.sonarr}/library/7/files"}
        w.plan = lambda what="show", **k: authed.post(f"{base[what]}/plan", json=k).json()
        w.run = lambda what="show", block=True, key=None, **k: authed.post(f"{base[what]}/replace", json={**k, "key": key or w.plan(what, **k)["key"], "block": block, "label": "x"})
        w.audit = lambda: next((a for a in authed.get("/api/audit").json() if a["action"].startswith("library.replace_file")), None)
        yield w


def test_the_plan_names_the_release_and_what_else_it_brought(world):
    assert world.plan("movie")["files"][0]["release"] == {"name": "Dune.CAM", "indexer": "Nyaa", "others": 0}
    assert world.plan(episode_ids=[2])["files"][0]["release"] == {"name": "Severance.S01.PACK", "indexer": "Nyaa", "others": 1}
    assert world.plan(episode_ids=[4])["files"][0]["release"] is None and world.log == []


def test_a_movie_file_goes_then_its_release_is_blocked_then_its_searched_for(world):
    out = world.run("movie").json()
    assert world.log == ["delete 40", "monitor [4] True", "block 41", "MoviesSearch {'movieIds': [4]}"]
    assert out["ok"] and out["deleted"] and out["blocked"] and out["release"] == "Dune.CAM" and out["searching"] and out["errors"] == []
    a = world.audit()
    assert a["action"] == "library.replace_file" and a["details"]["release"] == "Dune.CAM" and a["details"]["blocked"] and a["details"]["searching"]


@pytest.mark.parametrize("how", ["replace", "delete"])
def test_what_was_found_before_isnt_offered_once_the_file_is_gone(world, how):
    """The app compared those releases with the file that was there, so the next one who asks gets a new search."""
    get = world.m.get(f"{R}/release").respond(json=[])
    base = f"/api/apps/{world.radarr}/library/4"
    before = world.c.post(f"{base}/releases", json={}).json()["id"]
    key = world.plan("movie")["key"]
    out = world.run("movie", key=key) if how == "replace" else world.c.post(f"{base}/files/delete", json={"key": key, "unmonitor": False, "label": "x"})
    assert out.status_code == 200 and out.json()["deleted"]
    assert world.c.get(f"{base}/releases/{before}").status_code == 200  # a window that's open keeps what it shows
    after = world.c.post(f"{base}/releases", json={}).json()["id"]
    assert after != before and world.c.post(f"{base}/releases", json={}).json()["id"] == after
    for _ in range(200):
        if world.c.get(f"{base}/releases/{after}").json()["state"] == "done":
            break
        time.sleep(0.01)
    assert get.call_count == 2


def test_a_file_with_two_episodes_is_searched_for_as_both(world):
    assert world.run(episode_ids=[2]).json()["ok"]
    assert world.log[-4:] == ["delete 72", "monitor [2, 3] True", "block 23", "EpisodeSearch {'episodeIds': [2, 3]}"]  # the grab of one of its own episodes


@pytest.mark.parametrize("own", [{"name": "EpisodeSearch", "body": {"episodeIds": [1, 2, 3]}}, {"name": "SeasonSearch", "body": {"seriesId": 7, "seasonNumber": 1}}])
def test_a_search_the_app_starts_itself_isnt_asked_for_again(world, own):
    world.own = own
    out = world.run(episode_ids=[2]).json()
    assert out["ok"] and out["searching"]["id"] == 50 and not any("Search" in x for x in world.log)


@pytest.mark.parametrize("own", [{"name": "EpisodeSearch", "body": {"episodeIds": [2]}}, {"name": "SeasonSearch", "body": {"seriesId": 7, "seasonNumber": 2}},
                                 {"name": "SeasonSearch", "body": {"seriesId": 8, "seasonNumber": 1}}, {"name": "RssSync", "body": {}}])
def test_a_search_for_something_else_doesnt_count(world, own):
    world.own = own
    assert world.run(episode_ids=[2]).json()["searching"]["id"] == 60 and world.log[-1].startswith("EpisodeSearch")


def test_a_season_search_passes_over_a_show_that_isnt_monitored(world):
    world.show["monitored"], world.own = False, {"name": "SeasonSearch", "body": {"seriesId": 7, "seasonNumber": 1}}
    assert world.plan(episode_ids=[1])["title_monitored"] is False
    assert world.run(episode_ids=[1]).json()["searching"]["id"] == 60


def test_a_search_that_was_there_before_doesnt_count(world):
    world.commands.append({"id": 2, "name": "EpisodeSearch", "status": "completed", "body": {"episodeIds": [1]}})
    assert world.run(episode_ids=[1]).json()["searching"]["id"] == 60


def test_radarrs_own_search_ends_before_one_that_finds_more(world, monkeypatch):
    monkeypatch.setattr(RadarrConnector, "OWN_SEARCH_WAIT_S", 0)
    monkeypatch.setattr(RadarrConnector, "OWN_SEARCH_CHECKS", 3)
    world.movie["isAvailable"], world.own = False, {"name": "MoviesSearch", "body": {"movieIds": [4]}}
    assert world.run("movie").json()["searching"]["id"] == 60 and world.log[-1].startswith("MoviesSearch")


def test_an_unknown_release_is_only_deleted_and_searched_for(world):
    p = world.plan(episode_ids=[4])
    assert world.run(episode_ids=[4], key=p["key"], block=True).status_code == 409 and world.log == []  # that isn't what the plan said
    out = world.run(episode_ids=[4], block=False).json()
    assert out["ok"] and out["release"] is None and not out["blocked"]
    assert world.log == ["delete 73", "monitor [4] True", "EpisodeSearch {'episodeIds': [4]}"]


@pytest.mark.parametrize("history", [
    [imported(12, "a" * 40, 71, episodeId=1)],  # the grab isn't in its history any more
    [grabbed(11, "a" * 40, "Severance.S01E01", episodeId=1)],  # never imported from it, as far as is known
    [grabbed(11, "a" * 40, "Severance.S01E01", episodeId=1), imported(12, "a" * 40, 99, episodeId=1)],  # that was another file
])
def test_a_release_is_never_guessed(world, history):
    world.history = history
    assert world.plan(episode_ids=[1])["files"][0]["release"] is None


def test_a_file_whose_id_changed_is_known_by_its_path_and_size(world):
    world.movie_history = [grabbed(41, MOVIE, "Dune.CAM"), imported(42, MOVIE, 39, data={"FileId": "39", "importedPath": "/movies/Dune/Dune.mkv", "size": "1040"})]
    files = world._files
    world._files = lambda *ids: [f | {"path": "/movies/Dune/Dune.mkv"} for f in files(*ids)]
    assert world.plan("movie")["files"][0]["release"]["name"] == "Dune.CAM"


def test_nothing_is_blocked_or_searched_when_the_file_stays(world):
    world.fail = {40}
    out = world.run("movie").json()
    assert not out["ok"] and not out["deleted"] and out["errors"][0]["step"] == "delete" and world.log == []
    assert world.audit()["action"] == "library.replace_file_partly"


def test_a_release_that_couldnt_be_blocked_isnt_searched_for(world):
    world.block_works = False  # the app says it's fine, and its blocklist says it isn't
    out = world.run("movie").json()
    assert not out["ok"] and out["deleted"] and not out["blocked"] and out["searching"] is None
    assert [e["step"] for e in out["errors"]] == ["block"] and "blocklist" in out["errors"][0]["error"] and world.log[-1] == "block 41"
    assert world.audit()["details"]["failed"][0].startswith("block:")


def test_a_search_that_didnt_start_is_told(world):
    world.fail = {"command"}
    out = world.run("movie").json()
    assert not out["ok"] and out["deleted"] and out["blocked"] and [e["step"] for e in out["errors"]] == ["search"]


def test_only_what_was_agreed_to_and_one_file_at_a_time(world):
    assert world.run(episode_ids=[1, 2]).status_code == 409 and world.run().status_code == 409
    key = world.plan(episode_ids=[1])["key"]
    world.eps[0]["episodeFileId"] = 72  # another file took its place
    assert world.run(key=key, episode_ids=[1]).status_code == 409 and world.log == []


def test_read_only_apps_are_left_alone(world):
    ro = add(world.c, "radarr", "10.0.0.5", 7878, {"read_only": True}, "Radarr 4K")
    p = world.c.post(f"/api/apps/{ro}/library/4/files/plan", json={}).json()
    assert "read-only" in p["blocked"]
    assert world.c.post(f"/api/apps/{ro}/library/4/files/replace", json={"key": p["key"], "block": True}).status_code == 403 and world.log == []
