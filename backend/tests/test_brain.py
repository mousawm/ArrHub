"""The Brain (D41). Mostly: what it must never do."""
import json
from datetime import timedelta

import httpx
import pytest
import respx

from app.db import BrainAction, BrainMemory, SessionLocal, utcnow
from app.services import owners
from app.services.brain import engine as brain
from app.services.brain.rules import Imports
from app.services.poller import poller

from test_crossapp import add

R = "http://10.0.0.5:7878/api/v3"
Q = "http://10.0.0.7:8080/api/v2"
H = "a" * 40


def ok(body):
    return httpx.Response(200, json=body)


def torrent(h=H, **kw):
    return {"hash": h, "name": f"Dune.2021.{h[:3]}", "state": "stalledUP", "progress": 1, "size": 9 * 1024**3, "ratio": 2.0, "category": "radarr", "tags": "", "seeding_time": 9 * 86400,
            "content_path": f"/dl/{h[:3]}", "completion_on": 1700000000, "added_on": 1690000000, "private": False, "downloaded": 5, "tracker": "https://tracker.example/ann", **kw}


def imported(h=H, path="/movies/Dune/Dune.mkv", event="downloadFolderImported", **data):
    return {"eventType": event, "downloadId": h.upper(), "date": "2024-01-02T10:00:00Z", "movieId": 4, "movie": {"id": 4, "title": "Dune", "year": 2021, "tmdbId": 438631, "images": []},
            "data": {"importedPath": path, "droppedPath": "/dl/x/Dune.mkv", **data}}


class World:
    """A Radarr and a qBittorrent that behave like the real ones, as far as the Brain can tell."""

    def __init__(self, c, read_only=False):
        owners_cache = getattr(owners, "_cache", None)
        if isinstance(owners_cache, dict):
            owners_cache.clear()
        poller.memo.clear()
        poller.cache.clear()
        self.radarr = add(c, type="radarr", name="Radarr", host="10.0.0.5", port=7878, credentials={"api_key": "k"})
        self.qbit = add(c, type="qbittorrent", name="qBit", host="10.0.0.7", port=8080, credentials={"username": "u", "password": "p"}, options={"read_only": read_only})
        poller.cache.clear()
        self.torrents, self.history, self.queue, self.missing, self.connection = [torrent()], [imported()], [], [], "connected"
        self.queue_down = False
        respx.post(f"{Q}/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
        respx.get(f"{Q}/app/webapiVersion").mock(return_value=httpx.Response(200, text="2.11.4"))
        respx.get(f"{Q}/transfer/info").mock(side_effect=lambda r: ok({"connection_status": self.connection}))
        respx.get(f"{Q}/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
        respx.get(f"{Q}/torrents/categories").mock(return_value=ok({"radarr": {}}))
        respx.get(f"{Q}/torrents/info").mock(side_effect=lambda r: ok(self.torrents))
        respx.get(f"{Q}/torrents/trackers").mock(side_effect=lambda r: ok([{"url": "** [DHT] **", "msg": "Dieser Torrent ist privat"}]))
        respx.get(f"{Q}/sync/maindata").mock(return_value=ok({"server_state": {"free_space_on_disk": 5 * 1024**3}}))
        self.delete = respx.post(f"{Q}/torrents/delete").mock(return_value=httpx.Response(200, text=""))
        self.stop = respx.post(url__regex=rf"{Q}/torrents/(stop|pause)").mock(return_value=httpx.Response(200, text=""))
        self.start = respx.post(url__regex=rf"{Q}/torrents/(start|resume)").mock(return_value=httpx.Response(200, text=""))
        respx.get(f"{R}/downloadclient").mock(return_value=ok([{"name": "qb", "implementation": "QBittorrent", "enable": True, "fields": [
            {"name": "host", "value": "10.0.0.7"}, {"name": "port", "value": 8080}, {"name": "movieCategory", "value": "radarr"}]}]))
        respx.get(f"{R}/queue").mock(side_effect=lambda r: httpx.Response(503) if self.queue_down else ok({"totalRecords": len(self.queue), "records": self.queue}))
        respx.get(f"{R}/history").mock(side_effect=lambda r: ok({"records": self.history}))
        respx.get(f"{R}/wanted/missing").mock(side_effect=lambda r: ok({"records": self.missing}))
        self.command = respx.post(f"{R}/command").mock(return_value=httpx.Response(201, json={"id": 1}))
        self.remove = respx.delete(url__regex=rf"{R}/queue.*").mock(return_value=ok({}))

    def run(self, c, rule="cleanup", mode="auto", **params):
        poller.memo.clear()
        for r in brain.RULES:
            brain.update_rule(r, mode if r == rule else "off", params if r == rule else None)
        r = c.post("/api/brain/run")
        assert r.status_code == 200, r.text
        return c.get("/api/brain").json()

    def why(self, c):
        return {t["id"][:3]: (t["state"], t["why"]) for t in c.get("/api/brain/seeding").json()["items"]}


@respx.mock
def test_cleanup_removes_an_imported_seeded_torrent_with_its_files(authed):
    w = World(authed)
    d = w.run(authed)
    assert w.delete.call_count == 1
    body = w.delete.calls[0].request.content.decode()
    assert H in body and "deleteFiles=true" in body
    log = authed.get("/api/brain/log").json()["items"]
    assert log[0]["status"] == "done" and log[0]["automatic"] and log[0]["title"] == "Dune" and log[0]["timeline"]["tmdb"] == 438631
    assert d["totals"]["freed"] == 9 * 1024**3
    assert w.why(authed) == {}  # removed, so it isn't listed as seeding any more
    from app.db import AuditLog
    with SessionLocal() as db:
        assert db.query(AuditLog).order_by(AuditLog.id.desc()).first().action == "brain.cleanup"


@respx.mock
@pytest.mark.parametrize("change,state", [
    (dict(torrents=[torrent(ratio=0.2, seeding_time=3600)]), "seeding"),
    (dict(history=[]), "not_imported"),                                             # nobody says they imported it
    (dict(history=[imported(event="grabbed")]), "not_imported"),                    # grabbed isn't imported
    (dict(history=[imported(h="b" * 40)]), "not_imported"),                          # someone else's import
    (dict(torrents=[torrent(private=True)]), "protected"),
    (dict(torrents=[torrent(private=None)]), "protected"),                           # older qBittorrent: DHT says private
    (dict(torrents=[torrent(tags="tv, Keep")]), "protected"),
    (dict(queue=[{"id": 9, "movieId": 4, "movie": {"title": "Dune"}, "downloadId": H.upper(), "trackedDownloadState": "importPending", "status": "completed"}]), "importing"),
    (dict(queue_down=True), "unknown"),                                              # can't confirm → leave it
])
def test_cleanup_leaves_these_alone(authed, change, state):
    w = World(authed)
    for k, v in change.items():
        setattr(w, k, v)
    w.run(authed)
    assert not w.delete.called
    assert w.why(authed)["aaa"][0] == state


@respx.mock
def test_cleanup_never_touches_an_unfinished_torrent(authed):
    w = World(authed)
    w.torrents = [torrent(progress=0.99, state="downloading")]
    w.run(authed)
    assert not w.delete.called and w.why(authed) == {}


@respx.mock
def test_cleanup_keeps_files_something_else_uses(authed):
    w = World(authed)
    w.torrents = [torrent(), torrent("b" * 40, content_path="/dl/aaa", ratio=0.1, seeding_time=60)]  # cross-seed of the same files
    w.history = [imported(), imported("b" * 40)]
    w.run(authed)
    assert w.delete.call_count == 1 and "deleteFiles=false" in w.delete.calls[0].request.content.decode()
    # the library file lives inside the torrent's own folder
    w.torrents, w.history = [torrent("c" * 40)], [imported("c" * 40, path="/dl/ccc/Dune.mkv")]
    w.run(authed)
    assert "deleteFiles=false" in w.delete.calls[1].request.content.decode()


@respx.mock
def test_cleanup_both_needs_ratio_and_time(authed):
    w = World(authed)
    w.torrents = [torrent(ratio=3, seeding_time=3600)]
    w.run(authed, match="both")
    assert not w.delete.called
    w.run(authed, match="any")
    assert w.delete.call_count == 1


@respx.mock
def test_read_only_client_is_never_written_to(authed):
    w = World(authed, read_only=True)
    w.run(authed)
    assert not w.delete.called and w.why(authed)["aaa"] == ("ready", "qBit is read-only")


@respx.mock
def test_ask_mode_suggests_first_and_rechecks_before_acting(authed):
    w = World(authed)
    d = w.run(authed, mode="ask")
    assert not w.delete.called and len(d["suggestions"]) == 1
    sid = d["suggestions"][0]["id"]
    # meanwhile it was tagged "keep": approving the old suggestion must not remove it
    w.torrents = [torrent(tags="keep")]
    assert authed.post("/api/brain/approve", json={"ids": [sid]}).json() == {"done": 0, "failed": 0, "gone": 1}
    assert not w.delete.called
    w.torrents = [torrent()]
    sid = w.run(authed, mode="ask")["suggestions"][0]["id"]
    assert authed.post("/api/brain/approve", json={"ids": [sid]}).json()["done"] == 1
    assert w.delete.call_count == 1 and authed.get("/api/brain").json()["suggestions"] == []


@respx.mock
def test_dismissed_stays_dismissed_even_on_automatic(authed):
    w = World(authed)
    sid = w.run(authed, mode="ask")["suggestions"][0]["id"]
    assert authed.post("/api/brain/dismiss", json={"ids": [sid]}).json() == {"dismissed": 1}
    assert w.run(authed, mode="ask")["suggestions"] == []
    w.run(authed, mode="auto")
    assert not w.delete.called
    authed.post("/api/brain/restore", json={"ids": [sid]})
    w.run(authed, mode="auto")
    assert w.delete.call_count == 1


@respx.mock
def test_a_failure_is_reported_and_not_hammered(authed):
    w = World(authed)
    w.delete.mock(return_value=httpx.Response(500, text="boom"))
    w.run(authed)
    n = w.delete.call_count
    w.run(authed)
    assert w.delete.call_count == n
    items = authed.get("/api/brain/log", params={"status": "failed"}).json()["items"]
    assert len(items) == 1 and items[0]["error"]
    from app.services.alerts import brain_candidates
    assert brain_candidates({w.radarr, w.qbit})[0].fingerprint == "brain-failed"


def age(prefix, **kw):
    with SessionLocal() as db:
        for m in db.query(BrainMemory).filter(BrainMemory.key.startswith(prefix)).all():
            m.first, m.last = m.first - timedelta(**kw), m.last - timedelta(**kw)
        db.commit()


@respx.mock
def test_stuck_downloads_are_replaced_only_after_no_progress(authed):
    w = World(authed)
    w.torrents = [torrent(state="stalledDL", progress=0.4, downloaded=100)]
    w.queue = [{"id": 9, "movieId": 4, "movie": {"title": "Dune"}, "downloadId": H.upper(), "status": "downloading", "size": 10, "sizeleft": 6}]
    w.run(authed, "stuck")
    age("stuck:", hours=11)
    w.run(authed, "stuck")
    assert not w.remove.called
    w.torrents = [torrent(state="stalledDL", progress=0.5, downloaded=200)]  # it moved: start over
    w.run(authed, "stuck")
    age("stuck:", hours=11)
    w.run(authed, "stuck")
    assert not w.remove.called
    age("stuck:", hours=2)
    w.run(authed, "stuck")
    assert w.remove.call_count == 1
    q = w.remove.calls[0].request.url.params
    assert (q["removeFromClient"], q["blocklist"], q["skipRedownload"]) == ("true", "true", "false")


@respx.mock
def test_a_network_outage_isnt_the_torrents_fault(authed):
    w = World(authed)
    w.torrents = [torrent(c * 40, state="stalledDL", progress=0.4) for c in "abcd"]
    w.queue = [{"id": i, "movieId": 4, "movie": {"title": "Dune"}, "downloadId": (c * 40).upper(), "status": "downloading"} for i, c in enumerate("abcd")]
    w.run(authed, "stuck")
    age("stuck:", hours=50)
    d = w.run(authed, "stuck")
    assert not w.remove.called and "network problem" in d["notes"][0]["text"]
    w.torrents, w.connection = w.torrents[:1], "disconnected"
    assert "no connection" in w.run(authed, "stuck")["notes"][0]["text"] and not w.remove.called


def test_import_messages_are_judged_carefully():
    assert Imports.judge(["Caution: Found potentially dangerous file with extension: .exe"]) == "dangerous"
    assert Imports.judge(["No files found are eligible for import in /dl/x"]) == "empty"
    assert Imports.judge(["Not an upgrade for existing movie file. Existing quality: Bluray-1080p."]) == "not_better"
    assert Imports.judge(["Found matching series via grab history, but release was matched to series by ID. Automatic import is not possible."]) is None
    assert Imports.judge(["Not an upgrade for existing movie file.", "Unable to parse file"]) is None
    assert Imports.judge([]) is None


@respx.mock
def test_dead_imports(authed):
    w = World(authed)

    def item(i, h, msg):
        return {"id": i, "movieId": 4, "movie": {"title": "Dune"}, "downloadId": h * 40, "status": "completed", "trackedDownloadStatus": "warning", "trackedDownloadState": "importPending",
                "title": "x", "statusMessages": [{"title": "x", "messages": [msg]}]}
    w.queue = [item(1, "A", "Caution: Found executable file with extension: .exe"), item(2, "B", "Not an upgrade for existing movie file."), item(3, "C", "Movie title mismatch")]
    w.run(authed, "imports")
    assert w.remove.call_count == 1 and w.remove.calls[0].request.url.params["blocklist"] == "true"
    age("import:", hours=4)
    w.queue = w.queue[1:]
    w.run(authed, "imports")
    p = w.remove.calls[1].request.url.params
    assert w.remove.call_count == 2 and (p["removeFromClient"], p["blocklist"], p["skipRedownload"]) == ("false", "false", "true")


@respx.mock
def test_missing_titles_are_searched_in_small_batches(authed):
    w = World(authed)
    w.missing = [{"id": i, "title": f"M{i}", "year": 2000, "tmdbId": i, "isAvailable": i != 3} for i in range(1, 6)]
    w.run(authed, "search", batch=2)
    assert w.command.call_count == 2
    assert [json.loads(c.request.content)["movieIds"] for c in w.command.calls] == [[1], [2]]
    w.run(authed, "search", batch=2)  # same six hours: nothing
    assert w.command.call_count == 2
    age("search-run:", hours=7)
    w.run(authed, "search", batch=5)  # not 1 and 2 again, and 3 isn't out yet
    assert [json.loads(c.request.content)["movieIds"] for c in w.command.calls][2:] == [[4], [5]]


@respx.mock
def test_storage_pauses_and_resumes_only_its_own(authed):
    w = World(authed)
    w.torrents = [torrent(state="downloading", progress=0.5), torrent("b" * 40, state="pausedDL", progress=0.5)]
    w.run(authed, "storage", min_free_gb=10)
    assert w.stop.call_count == 1 and "b" * 40 not in w.stop.calls[0].request.content.decode()
    w.torrents = [torrent(state="pausedDL", progress=0.5), torrent("b" * 40, state="pausedDL", progress=0.5)]
    w.run(authed, "storage", min_free_gb=2)
    body = w.start.calls[0].request.content.decode()
    assert H in body and "b" * 40 not in body


@respx.mock
def test_subtitles_then_translation(authed):
    b = "http://10.0.0.9:6767/api"
    lg = "http://10.0.0.10:9876/api"
    poller.memo.clear()
    add(authed, type="bazarr", name="Bazarr", host="10.0.0.9", port=6767, credentials={"api_key": "k"})
    add(authed, type="lingarr", name="Lingarr", host="10.0.0.10", port=9876, credentials={})
    poller.cache.clear()
    respx.get(f"{b}/movies/wanted").mock(return_value=ok({"data": [{"title": "Dune", "radarrId": 4, "missing_subtitles": [{"name": "Arabic", "code2": "ar"}]}], "total": 1}))
    respx.get(f"{b}/episodes/wanted").mock(return_value=ok({"data": [], "total": 0}))
    look = respx.patch(f"{b}/movies/subtitles").mock(return_value=httpx.Response(204))
    respx.get(f"{lg}/Setting/target_languages").mock(return_value=ok([{"code": "ar", "name": "Arabic"}]))
    respx.get(f"{lg}/Setting/source_languages").mock(return_value=ok([{"code": "en", "name": "English"}]))

    def go():
        poller.memo.clear()
        for r in brain.RULES:
            brain.update_rule(r, "auto" if r == "subtitles" else "off", None)
        authed.post("/api/brain/run")
    go()
    assert look.call_count == 1 and look.calls[0].request.url.params["language"] == "ar"
    go()
    assert look.call_count == 1  # not again within a day
    age("subs:", hours=30)
    from app.connectors.lingarr import LingarrConnector
    done = []

    async def cov(self, *a):
        return {"media_id": 77, "items": {}, "targets": [], "sources": []}

    async def tr(self, *a):
        done.append(a)
        return {"queued": 1, "skipped": []}
    old = LingarrConnector.translation_coverage, LingarrConnector.translate
    LingarrConnector.translation_coverage, LingarrConnector.translate = cov, tr
    try:
        go()
        go()
    finally:
        LingarrConnector.translation_coverage, LingarrConnector.translate = old
    assert done == [("Movie", [77], "ar")] and look.call_count == 1


def test_settings_are_checked_and_nothing_is_automatic_by_default(authed):
    d = authed.get("/api/brain").json()
    assert all(r["mode"] in ("ask", "off") for r in d["rules"])
    assert next(r for r in d["rules"] if r["id"] == "cleanup")["needs"] == [["qbittorrent"], ["sonarr", "radarr"]]
    assert authed.put("/api/brain/rules/cleanup", json={"params": {"ratio": -1}}).status_code == 400
    assert authed.put("/api/brain/rules/cleanup", json={"params": {"nope": 1}}).status_code == 400
    assert authed.put("/api/brain/rules/nope", json={"mode": "auto"}).status_code == 400
    assert authed.put("/api/brain/rules/cleanup", json={"mode": "auto", "params": {"ratio": 1.5}}).json()["params"]["ratio"] == 1.5
    # "everything automatic" only turns on what can work with the apps that are there
    authed.put("/api/brain/settings", json={"mode_all": "auto", "tags": [" Keep ", "gold", "gold"]})
    d = authed.get("/api/brain").json()
    assert d["protect"]["tags"] == ["Keep", "gold"] and next(r for r in d["rules"] if r["id"] == "stuck")["mode"] == "ask"


def test_brain_needs_a_login(client):
    assert client.get("/api/brain").status_code == 401 and client.post("/api/brain/run").status_code == 401
    assert client.get("/api/brain/brief").status_code == 401


def test_brief_counts_what_is_waiting(authed):
    assert authed.get("/api/brain/brief").json()["available"] == 0  # no apps yet: nothing to show on Home
    with SessionLocal() as db:
        db.add_all([BrainAction(rule="search", fingerprint=f"w{i}", status=st, title="x", created=utcnow()) for i, st in enumerate(["suggested", "suggested", "done"])])
        db.commit()
    d = authed.get("/api/brain/brief").json()
    assert d["enabled"] is True and d["waiting"] == 2 and d["actions"] == 1


def test_log_pages(authed):
    with SessionLocal() as db:
        db.add_all([BrainAction(rule="search", fingerprint=f"f{i}", status="done", title=str(i), created=utcnow()) for i in range(5)])
        db.commit()
    a = authed.get("/api/brain/log", params={"limit": 3}).json()
    b = authed.get("/api/brain/log", params={"limit": 3, "before": a["next"]}).json()
    assert [x["title"] for x in a["items"] + b["items"]] == ["4", "3", "2", "1", "0"] and b["next"] is None


@respx.mock
def test_search_all_missing_runs_on_a_schedule(authed):
    w = World(authed)
    w.missing = [{"id": 1, "title": "M1", "year": 2000, "tmdbId": 1, "isAvailable": True}]

    def sent():
        return [json.loads(c.request.content)["name"] for c in w.command.calls]
    poller.summaries[w.radarr] = {"missing": 0}
    w.run(authed, "search_all")
    assert sent() == []                                  # nothing missing
    poller.summaries[w.radarr] = {"missing": 12}
    w.run(authed, "search_all", every_days=3)
    w.run(authed, "search_all", every_days=3)
    assert sent() == ["MissingMoviesSearch"]
    log = authed.get("/api/brain/log").json()["items"]
    assert log[0]["title"] == "12 movies missing in Radarr"
    w.run(authed, "search", batch=5)                     # no small searches on top of the big one
    assert sent() == ["MissingMoviesSearch"]
    age("search-all:", hours=71)
    w.run(authed, "search_all", every_days=3)
    assert len(sent()) == 1
    w.run(authed, "search", batch=5)                     # a day later the small ones go on
    assert sent() == ["MissingMoviesSearch", "MoviesSearch"]
    age("search-all:", hours=73)
    w.run(authed, "search_all", every_days=3)
    assert sent()[2:] == ["MissingMoviesSearch"]


@respx.mock
def test_search_all_missing_waits_when_it_should(authed):
    w = World(authed)
    poller.summaries[w.radarr] = {"missing": 12}
    assert next(r for r in authed.get("/api/brain").json()["rules"] if r["id"] == "search_all")["mode"] == "off"
    w.queue = [{"id": i, "movieId": i, "movie": {"title": "x"}, "downloadId": str(i), "status": "downloading"} for i in range(3)]
    (note,) = w.run(authed, "search_all", max_queue=2)["notes"]
    assert (note["app"], note["queue"]) == ("Radarr", 3)  # it only waits: the page doesn't show it as a problem
    w.queue_down = True
    w.run(authed, "search_all", max_queue=5)
    assert not w.command.called
    w.queue_down = False
    d = w.run(authed, "search_all", mode="ask", max_queue=5)
    assert not w.command.called and [s["title"] for s in d["suggestions"]] == ["12 movies missing in Radarr"]
