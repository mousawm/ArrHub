"""Why something went wrong: the reasons ArrHub gives for the problems of every app."""
from datetime import datetime, timedelta, timezone

import time

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.arr import messages
from app.connectors.bazarr import BazarrConnector
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.lingarr import LingarrConnector
from app.connectors.media_arr import queue_reasons
from app.connectors.proxmox import ProxmoxConnector
from app.connectors.qbittorrent import QBittorrentConnector
from app.connectors.sabnzbd import SABnzbdConnector
from app.connectors.seerr import SeerrConnector
from app.db import Integration
from app.reasons import explain, explain_all, short
from app.services.crossapp import _arr_steps, _never_arrived

H = "http://10.0.0.5:1"


def conn(cls, **creds):
    return cls(ConnectionConfig(host="10.0.0.5", port=1, credentials=creds or {"api_key": "k"}), memo={})


@pytest.mark.parametrize("said, why", [
    ("No files found are eligible for import in /anime/Dr.STONE.S04E21.mkv", "found no video"),
    ("Not an upgrade for existing episode file(s). Existing quality: WEBDL-1080p. New Quality HDTV-720p.", "already have this"),
    ("Not a Custom Format upgrade for existing movie file(s)", "already have this"),
    ("[/downloads/tv/x] is not a valid local path. You may need a Remote Path Mapping.", "can't open the folder"),
    ("Import failed, path does not exist or is not accessible by Sonarr: /data/x. Ensure the path exists", "can't open the folder"),
    ("Sample", "short sample"),
    ("Caution: Found potentially dangerous file with extension: .scr", "fake release"),
    ("Found matching series via grab history, but release was matched to series by ID. Automatic import is not possible.", "doesn't clearly match"),
    ("One or more episodes expected in this release were not imported or missing from the release", "Some of the episodes"),
    ("The download is stalled with no connections", "Nobody who has the file"),
    ("qBittorrent is reporting an error", "disk is full"),
    ("Not enough free space", "free space"),
    ("Aborted, cannot be completed - https://sabnzbd.org/not-complete", "Usenet servers"),
    ("Repair failed, not enough repair blocks (122 short)", "damaged"),
    ("Unpacking failed, archive requires a password", "locked with a password"),
    ("TooManyRequests", "too many requests"),
    ("DownloadLimitExceeded", "daily limit"),
    ("AuthenticationError", "login or API key"),
    ("HTTP request failed: [429:TooManyRequests] [GET] at [https://x]", "too many requests"),
    ("HTTP request failed: [503:ServiceUnavailable] [GET] at [https://x]", "problem of its own"),
    ("HTTP 401: credentials rejected", "login or API key"),
    ("You exceeded your current quota, please check your plan and billing details", "out of credit"),
    ("Connection failed: [Errno -2] Name or service not known", "address can't be found"),
    ("Connection failed: All connection attempts failed", "couldn't be reached"),
    ("The app took too long to respond", "didn't answer in time"),
    ("CT is locked (backup)", "busy with another task"),
    ("can't lock file '/run/lock/lxc/pve-config-104.lock' - got timeout", "busy with another task"),
    ("job errors", "One or more guests"),
])
def test_known_messages_are_explained_and_kept(said, why):
    r = explain(said, "Sonarr")
    assert why in r["why"] and r["fix"] and r["said"] == said and "{app}" not in r["why"] + r["fix"]


@pytest.mark.parametrize("said", ["Something nobody has seen before", "Couldn't use /tv/Timeout.S01E01.1080p.mkv", "Added 503 titles"])
def test_an_unknown_message_is_passed_on_without_guessing(said):
    assert explain(said) == {"why": None, "fix": None, "said": said}


def test_the_same_reason_is_given_once():
    pack = [f"No files found are eligible for import in /tv/S01E0{n}" for n in range(9)] + ["", None, "New words"]
    assert [r["said"] for r in explain_all(pack, "Sonarr")] == [pack[0], "New words"]
    assert short(explain_all(["New words", "job errors"])) == "New words One or more guests in this job failed."


def test_a_queue_item_always_says_why():
    # the reason can be the title itself, with no messages under it
    r = {"errorMessage": "Stalled", "statusMessages": [{"title": "One or more episodes expected in this release were not imported", "messages": []},
                                                       {"title": "x.mkv", "messages": ["Sample", "Sample"]}]}
    assert messages(r) == ["Stalled", "One or more episodes expected in this release were not imported", "Sample"]
    assert "without you" in queue_reasons({"trackedDownloadState": "importBlocked"}, True, "Sonarr")[0]["why"]
    assert "qBit" in queue_reasons({"downloadClient": "qBit"}, True, "Sonarr")[0]["fix"]
    assert "can't reach its download client" in queue_reasons({"status": "downloadClientUnavailable"}, False, "Radarr")[0]["why"]
    assert queue_reasons({"status": "downloading"}, False, "Sonarr") == []


def torrent(n, state, **kw):
    return {"hash": f"{n:040d}", "name": f"t{n}", "state": state, "progress": 0.5, "amount_left": 5 * 1024**3, **kw}


@respx.mock
async def test_qbittorrent_says_why_a_torrent_is_stuck():
    respx.post(f"{H}/api/v2/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.get(f"{H}/api/v2/transfer/info").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{H}/api/v2/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="0"))
    respx.get(f"{H}/api/v2/torrents/categories").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{H}/api/v2/sync/maindata").mock(return_value=httpx.Response(200, json={"server_state": {"free_space_on_disk": 1024**3}}))
    respx.get(f"{H}/api/v2/torrents/info").mock(return_value=httpx.Response(200, json=[
        torrent(1, "error"), torrent(2, "missingFiles"), torrent(3, "stalledDL", num_complete=0), torrent(4, "stalledDL", num_complete=3),
        torrent(5, "downloading"), torrent(6, "error", amount_left=0)]))
    dht = {"url": "** [DHT] **", "status": 2, "msg": ""}
    trackers = respx.get(f"{H}/api/v2/torrents/trackers")
    trackers.side_effect = lambda req: httpx.Response(200, json=[dht, {"url": "https://t.example", "status": 4, "msg": "Unregistered torrent"}]
                                                      if req.url.params["hash"].endswith("3") else [dht, {"url": "https://t.example", "status": 2, "msg": ""}])
    c = conn(QBittorrentConnector, username="u", password="p")
    items = {i["name"]: i["reasons"] for i in (await c.downloads())["items"]}
    assert items["t1"][0]["why"] == "The download disk is full: 1.0 GB free and 5.0 GB still to download."
    assert "moved or deleted" in items["t2"][0]["why"]
    assert [r["said"] for r in items["t3"]] == ["Tracker: Unregistered torrent", None] and "no longer knows" in items["t3"][0]["why"] and "0 seeders" in items["t3"][1]["why"]
    assert len(items["t4"]) == 1 and items["t4"][0]["why"].startswith("3 people have the full file")
    assert items["t5"] == [] and "stopped it with an error" in items["t6"][0]["why"]
    await c.downloads()
    assert trackers.call_count == 2  # remembered: a listing is refreshed every few seconds
    assert [p["name"] for p in (await c.fetch_summary())["problems"]] == ["t1", "t2", "t6"]


@respx.mock
async def test_a_queued_torrent_says_what_it_waits_for():
    respx.post(f"{H}/api/v2/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.route(path__regex="/(transfer|torrents/categories)").mock(return_value=httpx.Response(200, json={}))
    prefs = respx.get(f"{H}/api/v2/app/preferences").mock(return_value=httpx.Response(200, json={"max_active_downloads": 3, "max_active_torrents": 5}))
    listing = respx.get(f"{H}/api/v2/torrents/info").mock(return_value=httpx.Response(200, json=[
        torrent(1, "downloading", priority=1), torrent(2, "queuedDL", priority=5, num_complete=0, num_incomplete=88),
        torrent(3, "queuedDL", priority=4, num_complete=7, num_incomplete=1), torrent(4, "queuedUP", priority=0)]))
    c = conn(QBittorrentConnector, username="u", password="p")
    items = {i["name"]: i for i in (await c.downloads())["items"]}
    assert [r["why"] for r in items["t2"]["in_line"]] == [
        "qBittorrent only downloads 3 at a time. This one is number 2 of 2 waiting.",
        "At the last check nobody had the full file: 0 seeders, 88 still downloading it. It may not finish even when its turn comes."]
    assert len(items["t3"]["in_line"]) == 1 and "number 1 of 2" in items["t3"]["in_line"][0]["why"]
    assert items["t1"]["in_line"] == items["t4"]["in_line"] == [] and all(i["reasons"] == [] for i in items.values())  # waiting your turn isn't a problem
    prefs.mock(return_value=httpx.Response(403))
    listing.mock(return_value=httpx.Response(200, json=[torrent(2, "queuedDL")]))
    c.memo.clear()
    assert (await c.downloads())["items"][0]["in_line"][0]["why"] == "qBittorrent only downloads a few at a time. This one is waiting its turn."


@respx.mock
async def test_a_torrent_nobody_can_finish_is_stuck():
    respx.post(f"{H}/api/v2/auth/login").mock(return_value=httpx.Response(200, text="Ok."))
    respx.route(path__regex="/(transfer|torrents/categories|torrents/trackers|app/preferences)").mock(return_value=httpx.Response(200, json={}))
    ago = lambda h: int(time.time() - h * 3600)  # noqa: E731
    left = {"progress": 0.9996, "amount_left": 3 * 1024**2, "num_complete": 0, "num_incomplete": 129, "last_activity": ago(7)}
    respx.get(f"{H}/api/v2/torrents/info").mock(return_value=httpx.Response(200, json=[
        torrent(1, "queuedDL", **left), torrent(2, "stalledDL", **left), torrent(3, "queuedDL", **left | {"last_activity": ago(0.2)}),
        torrent(4, "queuedDL", **left | {"num_complete": 2}), torrent(5, "queuedDL", **left | {"availability": 1.4}),
        torrent(6, "queuedDL", **left | {"progress": 0, "last_activity": 0}), torrent(7, "stoppedDL", **left), torrent(8, "stalledUP", progress=1, amount_left=0)]))
    c = conn(QBittorrentConnector, username="u", password="p")
    items = {i["name"]: i for i in (await c.downloads())["items"]}
    assert [n for n, i in items.items() if i["stuck"]] == ["t1", "t2"]
    assert (items["t1"]["label"], items["t1"]["group"], items["t3"]["label"]) == ("Stuck", "queued", "Queued")
    for said in (items["t1"]["in_line"], items["t2"]["reasons"]):
        assert [r["why"] for r in said] == ["Nobody online has the full file, so the rest can't be downloaded. 129 others are waiting for it too."]
    assert "number 1 of" in items["t3"]["in_line"][0]["why"] or "waiting its turn" in items["t3"]["in_line"][0]["why"]
    assert [items[n]["progress"] for n in ("t1", "t8")] == [99.9, 100.0]  # only what's finished is at 100
    assert all(t["progress"] < 100 for t in (await c.fetch_summary())["top"])


@pytest.mark.parametrize("pct,left,far,says", [(41.96, 5, 42.0, "42%"), (99.96, 1, 99.9, "99.9%"), (99.6, 1, 99.6, "99.6%"), (100, 1, 99.9, "99.9%"), (100, 0, 100.0, "100%"), (0, None, 0.0, "0%"), (100, None, 100.0, "100%")])
def test_only_a_finished_download_is_at_100(pct, left, far, says):
    from app.connectors.base import how_far, how_far_text
    assert (how_far(pct, left), how_far_text(how_far(pct, left))) == (far, says)


@respx.mock
async def test_a_queued_usenet_job_says_what_it_waits_for():
    queue = {"slots": [{"nzo_id": "a", "status": "Downloading"}, {"nzo_id": "b", "status": "Paused"}, {"nzo_id": "c", "status": "Queued"}]}
    respx.get(f"{H}/api").mock(side_effect=lambda req: httpx.Response(200, json={"queue": queue}))
    c = conn(SABnzbdConnector)
    assert [[r["why"] for r in i["in_line"]] for i in (await c.downloads())["items"]] == [[], [], ["SABnzbd downloads one at a time, and 1 is ahead of this one."]]
    queue["paused"] = True
    assert (await c.downloads())["items"][2]["in_line"][0]["why"] == "SABnzbd is paused, so nothing downloads."


@respx.mock
async def test_sabnzbd_says_why_a_job_failed_or_is_held():
    slots = {"queue": {"queue": {"slots": [{"nzo_id": "a", "status": "Paused", "filename": "x", "labels": ["ENCRYPTED"]}, {"nzo_id": "b", "status": "Paused", "labels": []}]}},
             "history": {"history": {"slots": [{"nzo_id": "c", "status": "Failed", "fail_message": "Unpacking failed, write error or disk is full?"},
                                               {"nzo_id": "d", "status": "Failed", "fail_message": ""}, {"nzo_id": "e", "status": "Completed"}]}}, "get_cats": {}}
    respx.get(f"{H}/api").mock(side_effect=lambda req: httpx.Response(200, json=slots[req.url.params["mode"]]))
    c = conn(SABnzbdConnector)
    q = (await c.downloads())["items"]
    assert "locked with a password" in q[0]["reasons"][0]["why"] and q[1]["reasons"] == []
    h = (await c.history())["items"]
    assert "free space" in h[0]["reasons"][0]["why"] and "without saying why" in h[1]["reasons"][0]["why"] and h[2]["reasons"] == []
    assert (await c.find_download("c"))["reasons"] == h[0]["reasons"]


@respx.mock
async def test_seerr_says_why_a_request_failed_or_was_declined():
    respx.get(f"{H}/api/v1/request").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 7, "type": "movie", "status": 4, "media": {}}, {"id": 8, "type": "tv", "status": 4, "media": {}},
        {"id": 9, "type": "tv", "status": 3, "modifiedBy": {"displayName": "Mona"}, "media": {}}, {"id": 10, "type": "tv", "status": 2, "media": {}}]}))
    respx.get(f"{H}/api/v1/request/count").mock(return_value=httpx.Response(200, json={}))
    logs = respx.get(f"{H}/api/v1/settings/logs").mock(return_value=httpx.Response(200, json={"results": [
        {"timestamp": "2026-12-01T10:00:01Z", "label": "Media Request", "message": "Something went wrong sending movie request to Radarr", "data": {"requestId": 7}},
        {"timestamp": "2026-12-01T10:00:00Z", "label": "Radarr", "message": "Something went wrong while adding a movie", "data": {"errorMessage": "connect ECONNREFUSED: connection refused"}}]}))
    d = {i["id"]: i["reasons"] for i in (await conn(SeerrConnector).requests())["items"]}
    assert d[7][0]["why"] == "Seerr couldn't hand it to Radarr. It couldn't be reached." and "ECONNREFUSED" in d[7][0]["said"]
    assert d[8][0]["why"] == "Seerr couldn't hand it to Sonarr." and d[8][0]["said"] is None
    assert d[9][0]["why"] == "Mona declined it in Seerr." and d[10] == [] and logs.call_count == 1


@respx.mock
async def test_the_other_servers_say_why_too():
    respx.get(f"{H}/api/providers").mock(return_value=httpx.Response(200, json={"data": [{"name": "a", "status": "Good"}, {"name": "b", "status": "IPAddressBlocked", "retry": "1h"}]}))
    p = await conn(BazarrConnector).providers()
    assert p[0]["reasons"] == [] and "blocked your IP" in p[1]["reasons"][0]["why"]

    respx.get(f"{H}/ScheduledTasks").mock(return_value=httpx.Response(200, json=[
        {"Id": "1", "Name": "A", "LastExecutionResult": {"Status": "Failed", "ErrorMessage": "Access to the path '/media/x' is denied."}},
        {"Id": "2", "Name": "B", "LastExecutionResult": {"Status": "Aborted"}}, {"Id": "3", "Name": "C", "LastExecutionResult": {"Status": "Completed"}}]))
    t = [x["last"]["reasons"] for x in await conn(JellyfinConnector).tasks()]
    assert "isn't allowed" in t[0][0]["why"] and "stopped before it finished" in t[1][0]["why"] and t[2] == []

    respx.get(f"{H}/api2/json/cluster/tasks").mock(return_value=httpx.Response(200, json={"data": [
        {"upid": "1", "type": "vzdump", "starttime": 3, "endtime": 4, "status": "job errors"}, {"upid": "2", "type": "vzstart", "starttime": 2, "endtime": 3, "status": "OK"},
        {"upid": "3", "type": "vzdump", "starttime": 1}]}))
    respx.get(f"{H}/api2/json/cluster/resources").mock(return_value=httpx.Response(200, json={"data": []}))
    t = [x["reasons"] for x in await conn(ProxmoxConnector, token_id="a@pam!b", token_secret="s").tasks()]
    assert "guests in this job failed" in t[0][0]["why"] and t[1:] == [[], []]

    j = conn(LingarrConnector)._job({"id": 1, "status": "Failed", "errorMessage": "Model gpt-9 not found"})
    assert j["reasons"][0]["why"] == "The AI model set in Lingarr doesn't exist."
    assert "didn't say why" in conn(LingarrConnector)._job({"id": 1, "status": "Failed"})["reasons"][0]["why"]


def test_a_download_that_never_arrived_is_a_problem_on_the_title_page():
    row = Integration(id=1, type="sonarr", name="Sonarr")
    at = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()  # noqa: E731
    ev = lambda kind, h, did, title="Show S01E01": {"kind": kind, "ts": at(h), "title": title, "detail": "", "download_id": did}  # noqa: E731
    item = {"id": 3, "missing": 1, "want": 4, "have": 3}
    lost = _never_arrived(row, [ev("grabbed", 5, "A")], [], item)
    assert [s["title"] for s in lost] == ["Never arrived"] and "without being imported" in lost[0]["reasons"][0]["why"]
    for hist, queue, it in (
        ([ev("grabbed", 0.2, "A")], [], item),  # only just grabbed
        ([ev("grabbed", 5, "A")], [{"id": 1}], item),  # still in the queue
        ([ev("grabbed", 5, "A"), ev("imported", 4, "A")], [], item),
        ([ev("grabbed", 5, "A"), ev("ignored", 4, "A")], [], item),
        ([ev("imported", 9, "B"), ev("grabbed", 5, "A")], [], item),  # an upgrade of an episode that's here
        ([ev("grabbed", 5, "A")], [], {**item, "missing": 0}),
        ([ev("grabbed", 24 * 60, "A")], [], item),  # too long ago to mean anything
    ):
        assert _never_arrived(row, hist, queue, it) == []
    failed = _arr_steps(row, [{**ev("failed", 5, "A"), "reasons": explain_all(["Repair failed"])}], [], item)
    assert failed[0]["title"] == "Download failed" and "damaged" in failed[0]["reasons"][0]["why"]


def test_alerts_carry_the_reason(authed):
    from app.services.alerts import default_rules, evaluate
    from app.services.poller import StatusSnapshot
    rows = [Integration(id=1, type="sonarr", name="Sonarr"), Integration(id=2, type="prowlarr", name="Prowlarr"),
            Integration(id=3, type="bazarr", name="Bazarr"), Integration(id=4, type="qbittorrent", name="qBit")]
    why = explain_all(["TooManyRequests"])
    got = {c.integration_id: c.message for c in evaluate(rows, {r.id: StatusSnapshot(id=r.id, state="online") for r in rows}, {
        1: {"queue": {"attention": 1, "attention_items": [{"title": "Show.S01", "message": "x", "reasons": explain_all(["Sample"])}]}},
        2: {"failing": [{"name": "1337x", "disabled_till": "2099-01-02T10:30:00Z", "reasons": why}]},
        3: {"providers_throttled": 1, "throttled": [{"name": "os", "status": "TooManyRequests", "reasons": why}]},
        4: {"errored": 1, "problems": [{"name": "Movie", "reasons": explain_all(["missing files"])}]}}, default_rules())}
    assert got[1].startswith("Show.S01: It looks like a short sample") and "10:30 on 02 Jan UTC" in got[2] and "asked to slow down" in got[2]
    assert got[3].startswith("os: The service got too many requests") and got[4].startswith("Movie: The downloaded files were moved")
