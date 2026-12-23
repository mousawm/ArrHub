"""Widget summaries per connector, against mocked app APIs."""
import httpx
import respx

from app.connectors import ConnectionConfig
from app.connectors.arr import summarize_storage
from app.connectors.bazarr import BazarrConnector
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.plex import PlexConnector
from app.connectors.prowlarr import ProwlarrConnector
from app.connectors.proxmox import ProxmoxConnector
from app.connectors.qbittorrent import QBittorrentConnector
from app.connectors.radarr import RadarrConnector
from app.connectors.sabnzbd import SABnzbdConnector
from app.connectors.seerr import SeerrConnector
from app.connectors.sonarr import SonarrConnector

H = "http://10.0.0.5"


def cfg(port, creds=None, https=False):
    return ConnectionConfig(host="10.0.0.5", port=port, use_https=https, credentials=creds or {"api_key": "k"})


def arr_common(port, prefix="/api/v3"):
    respx.get(f"{H}:{port}{prefix}/health").mock(return_value=httpx.Response(200, json=[
        {"source": "IndexerStatusCheck", "type": "warning", "message": "Indexers unavailable", "wikiUrl": "https://wiki"},
        {"source": "Ok", "type": "ok", "message": "fine"}]))
    respx.get(f"{H}:{port}{prefix}/queue").mock(return_value=httpx.Response(200, json={"totalRecords": 4, "records": [
        {"title": "Show.S01E01", "trackedDownloadStatus": "warning", "trackedDownloadState": "importBlocked",
         "statusMessages": [{"messages": ["No files found"]}]},
        {"title": "ok", "trackedDownloadStatus": "ok", "trackedDownloadState": "downloading"}]}))
    respx.get(f"{H}:{port}{prefix}/rootfolder").mock(return_value=httpx.Response(200, json=[{"path": "/data/tv", "freeSpace": 200}]))
    respx.get(f"{H}:{port}{prefix}/diskspace").mock(return_value=httpx.Response(200, json=[
        {"path": "/", "freeSpace": 5, "totalSpace": 10}, {"path": "/data", "freeSpace": 200, "totalSpace": 1000}]))


@respx.mock
async def test_sonarr_summary():
    arr_common(8989)
    respx.get(f"{H}:8989/api/v3/series").mock(return_value=httpx.Response(200, json=[{"id": 1}, {"id": 2}]))
    respx.get(f"{H}:8989/api/v3/wanted/missing").mock(return_value=httpx.Response(200, json={"totalRecords": 37}))
    respx.get(f"{H}:8989/api/v3/calendar").mock(return_value=httpx.Response(200, json=[
        {"series": {"title": "Severance"}, "seasonNumber": 2, "episodeNumber": 3, "title": "Who Is Alive?", "airDateUtc": "2026-12-04T02:00:00Z"}]))
    s = await SonarrConnector(cfg(8989)).fetch_summary()
    assert s["series"] == 2 and s["missing"] == 37
    assert s["queue"] == {"total": 4, "attention": 1, "attention_items": [{"title": "Show.S01E01", "state": "importBlocked", "message": "No files found",
                                                                            "reasons": [{"why": None, "fix": None, "said": "No files found"}]}]}
    assert s["upcoming"][0]["subtitle"] == "S02E03 · Who Is Alive?"
    assert [h["source"] for h in s["health"]] == ["IndexerStatusCheck"]
    assert s["storage"] == [{"path": "/data/tv", "free": 200, "total": 1000}]  # matched to the /data disk, not /


@respx.mock
async def test_radarr_summary_and_partial_failure():
    arr_common(7878)
    respx.get(f"{H}:7878/api/v3/movie").mock(return_value=httpx.Response(200, json=[
        {"monitored": True, "hasFile": False, "isAvailable": True}, {"monitored": True, "hasFile": True, "isAvailable": True},
        {"monitored": True, "hasFile": False, "isAvailable": False}]))
    respx.get(f"{H}:7878/api/v3/calendar").mock(return_value=httpx.Response(500))
    c = RadarrConnector(cfg(7878))
    s = await c.fetch_summary()
    assert s["movies"] == 3 and s["missing"] == 1
    assert s["upcoming_count"] is None and any("calendar" in e for e in c.partial_errors)


@respx.mock
async def test_memoized_library_not_refetched():
    arr_common(7878)
    movies = respx.get(f"{H}:7878/api/v3/movie").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{H}:7878/api/v3/calendar").mock(return_value=httpx.Response(200, json=[]))
    memo: dict = {}
    await RadarrConnector(cfg(7878), memo=memo).fetch_summary()
    await RadarrConnector(cfg(7878), memo=memo).fetch_summary()
    assert movies.call_count == 1


@respx.mock
async def test_prowlarr_summary():
    respx.get(f"{H}:9696/api/v1/indexer").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "name": "NZBgeek", "enable": True}, {"id": 2, "name": "1337x", "enable": True}, {"id": 3, "name": "Old", "enable": False}]))
    respx.get(f"{H}:9696/api/v1/indexerstatus").mock(return_value=httpx.Response(200, json=[
        {"indexerId": 2, "disabledTill": "2099-01-01T00:00:00Z"}, {"indexerId": 1, "disabledTill": "2000-01-01T00:00:00Z"}]))
    respx.get(f"{H}:9696/api/v1/indexerstats").mock(return_value=httpx.Response(200, json={"indexers": [
        {"indexerId": 1, "numberOfQueries": 10, "numberOfGrabs": 2, "averageResponseTime": 300},
        {"indexerId": 2, "numberOfQueries": 5, "numberOfGrabs": 1, "numberOfFailedQueries": 5, "averageResponseTime": 900}]}))
    respx.get(f"{H}:9696/api/v1/health").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{H}:9696/api/v1/log").mock(return_value=httpx.Response(200, json={"records": [
        {"level": "warn", "logger": "Cardigann", "message": "1337x HTTP request failed: [403:Forbidden] Blocked by Cloudflare"}]}))
    s = await ProwlarrConnector(cfg(9696)).fetch_summary()
    assert (s["indexers_enabled"], s["indexers_total"], s["queries_today"], s["grabs_today"], s["avg_response_ms"]) == (2, 3, 15, 3, 600)
    assert [f["name"] for f in s["failing"]] == ["1337x"] and "browser check" in s["failing"][0]["reasons"][0]["why"]


@respx.mock
async def test_bazarr_summary():
    respx.get(f"{H}:6767/api/badges").mock(return_value=httpx.Response(200, json={"episodes": 12, "movies": 3, "providers": 1, "status": 0}))
    respx.get(f"{H}:6767/api/providers").mock(return_value=httpx.Response(200, json={"data": [{"name": "opensubtitles", "status": "Throttled", "retry": "1h"}]}))
    s = await BazarrConnector(cfg(6767)).fetch_summary()
    assert (s["missing_episodes"], s["missing_movies"], s["providers_throttled"]) == (12, 3, 1)
    assert "too many requests" in s["throttled"][0]["reasons"][0]["why"]


@respx.mock
async def test_seerr_summary():
    respx.get(f"{H}:5055/api/v1/request/count").mock(return_value=httpx.Response(200, json={"total": 9, "pending": 2, "approved": 5, "processing": 1, "available": 4}))
    respx.get(f"{H}:5055/api/v1/request").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 7, "type": "movie", "status": 1, "requestedBy": {"displayName": "Sara"}, "media": {"tmdbId": 603, "status": 2}}]}))
    respx.get(f"{H}:5055/api/v1/movie/603").mock(return_value=httpx.Response(200, json={"title": "The Matrix", "releaseDate": "1999-03-31", "posterPath": "/abc.jpg"}))
    s = await SeerrConnector(cfg(5055)).fetch_summary()
    assert s["pending"] == 2 and s["latest"][0]["status"] == "pending" and s["latest"][0]["requested_by"] == "Sara"
    assert (s["latest"][0]["title"], s["latest"][0]["year"], s["latest"][0]["poster"]) == ("The Matrix", 1999, "/t/p/w300/abc.jpg")


@respx.mock
async def test_jellyfin_summary():
    respx.get(f"{H}:8096/Sessions").mock(return_value=httpx.Response(200, json=[
        {"UserName": "mo", "DeviceName": "TV", "NowPlayingItem": {"Name": "Pilot", "SeriesName": "Lost", "ParentIndexNumber": 1, "IndexNumber": 1, "RunTimeTicks": 100},
         "PlayState": {"PositionTicks": 25, "PlayMethod": "Transcode"}},
        {"UserName": "idle"}]))
    respx.get(f"{H}:8096/Items/Counts").mock(return_value=httpx.Response(200, json={"MovieCount": 500, "SeriesCount": 80, "EpisodeCount": 4000}))
    respx.get(f"{H}:8096/Items").mock(return_value=httpx.Response(200, json={"Items": [{"Id": "abc", "Name": "Dune", "Type": "Movie", "ProductionYear": 2021}]}))
    s = await JellyfinConnector(cfg(8096)).fetch_summary()
    assert s["stream_count"] == 1 and s["transcode"] == 1 and s["streams"][0]["progress"] == 25.0
    assert s["counts"]["movies"] == 500 and s["latest"][0]["image"] == "/Items/abc/Images/Primary"


@respx.mock
async def test_plex_summary():
    respx.get(f"{H}:32400/status/sessions").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Metadata": [
        {"type": "movie", "title": "Dune", "year": 2021, "duration": 1000, "viewOffset": 500, "User": {"title": "mo"},
         "Player": {"title": "Shield", "state": "playing", "local": True}, "Session": {"bandwidth": 20000, "location": "lan"}},
        {"type": "episode", "grandparentTitle": "Lost", "parentIndex": 1, "index": 2, "title": "Pilot 2", "duration": 100, "viewOffset": 10,
         "User": {"title": "guest"}, "Player": {"title": "iPhone", "state": "paused", "local": False},
         "Session": {"bandwidth": 4000, "location": "wan"}, "TranscodeSession": {"videoDecision": "transcode", "audioDecision": "copy", "transcodeHwRequested": True}}]}}))
    respx.get(f"{H}:32400/library/sections").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Directory": [{"key": "1", "title": "Movies", "type": "movie"}]}}))
    respx.get(f"{H}:32400/library/sections/1/all").mock(return_value=httpx.Response(200, json={"MediaContainer": {"totalSize": 812, "size": 0}}))
    respx.get(f"{H}:32400/library/recentlyAdded").mock(return_value=httpx.Response(200, json={"MediaContainer": {"Metadata": [
        {"type": "movie", "title": "Arrival", "year": 2016, "thumb": "/library/metadata/5/thumb/1"}]}}))
    s = await PlexConnector(cfg(32400, {"token": "t"})).fetch_summary()
    assert (s["stream_count"], s["direct"], s["transcode"]) == (2, 1, 1)
    assert s["bandwidth"] == {"local_kbps": 20000, "remote_kbps": 4000}
    assert s["streams"][1]["hw"] is True and s["streams"][1]["subtitle"] == "S01E02 · Pilot 2"
    assert s["sections"][0]["count"] == 812 and s["latest"][0]["image"] == "/library/metadata/5/thumb/1"


@respx.mock
async def test_qbittorrent_summary():
    respx.get(f"{H}:8080/api/v2/transfer/info").mock(return_value=httpx.Response(200, json={"dl_info_speed": 5_000_000, "up_info_speed": 100}))
    respx.get(f"{H}:8080/api/v2/transfer/speedLimitsMode").mock(return_value=httpx.Response(200, text="1"))
    respx.get(f"{H}:8080/api/v2/torrents/info").mock(return_value=httpx.Response(200, json=[
        {"name": "a", "state": "downloading", "progress": 0.5, "dlspeed": 4_000_000, "category": "radarr"},
        {"name": "b", "state": "stalledDL", "progress": 0.1, "dlspeed": 0},
        {"name": "c", "state": "stoppedDL", "progress": 0.2},
        {"name": "e", "state": "queuedDL", "progress": 0}, {"name": "f", "state": "queuedUP", "progress": 1},
        {"name": "d", "state": "uploading", "progress": 1}]))
    s = await QBittorrentConnector(cfg(8080, {"username": ""})).fetch_summary()
    assert (s["downloading"], s["stalled"], s["paused"], s["seeding"], s["total"]) == (1, 1, 1, 1, 6)
    assert s["waiting"] == 2  # the stalled one and the queued one; paused and finished ones aren't waiting
    assert s["alt_speed"] is True and s["top"][0]["name"] == "a" and s["top"][0]["progress"] == 50.0


@respx.mock
async def test_sabnzbd_summary():
    respx.get(f"{H}:8080/api").mock(return_value=httpx.Response(200, json={"queue": {"kbpersec": "1024", "status": "Downloading", "paused": False,
        "noofslots": 70, "slots": [{"filename": "x", "percentage": "40", "status": "Downloading", "cat": "tv"}, {"filename": "y", "percentage": "0", "status": "Queued"}]}}))
    s = await SABnzbdConnector(cfg(8080)).fetch_summary()
    assert s["dl_speed"] == 1024 * 1024 and s["downloading"] == 1 and s["queued"] == 1 and s["waiting"] == 69 and s["top"][0]["progress"] == 40.0


@respx.mock
async def test_proxmox_summary():
    B = "https://10.0.0.5:8006/api2/json"
    respx.get(f"{B}/nodes").mock(return_value=httpx.Response(200, json={"data": [{"node": "pve"}]}))
    respx.get(f"{B}/nodes/pve/status").mock(return_value=httpx.Response(200, json={"data": {"cpu": 0.12, "memory": {"used": 8, "total": 16}, "loadavg": ["0.5", "0.4", "0.3"], "uptime": 100}}))
    respx.get(f"{B}/cluster/resources").mock(return_value=httpx.Response(200, json={"data": [
        {"vmid": 101, "name": "sonarr", "type": "lxc", "status": "running", "cpu": 0.3, "mem": 950, "maxmem": 1000},
        {"vmid": 102, "name": "radarr", "type": "lxc", "status": "stopped", "cpu": 0, "mem": 0, "maxmem": 1000},
        {"vmid": 9000, "name": "tmpl", "type": "qemu", "template": 1}]}))
    respx.get(f"{B}/nodes/pve/storage").mock(return_value=httpx.Response(200, json={"data": [
        {"storage": "local-lvm", "used": 90, "total": 100, "active": 1}, {"storage": "nas", "active": 0, "total": 0}]}))
    s = await ProxmoxConnector(cfg(8006, {"token_id": "a@pve!b", "token_secret": "s"}, https=True)).fetch_summary()
    assert (s["cpu"], s["mem_pct"], s["guests_running"], s["guests_stopped"]) == (12.0, 50.0, 1, 1)
    assert s["guests"]["101"]["mem_pct"] == 95.0 and [x["id"] for x in s["storage"]] == ["local-lvm"]


def test_storage_belongs_to_the_disk_the_folder_is_on():
    system = {"path": "/", "freeSpace": 20, "totalSpace": 80}
    # a mount the disk list doesn't know: the folder's own free space, not the system disk's
    assert summarize_storage([{"path": "/anime", "freeSpace": 9000}], [system]) == [{"path": "/anime", "free": 9000, "total": None}]
    # /data2 isn't in /data, even with the same free space
    assert summarize_storage([{"path": "/data2/tv", "freeSpace": 200}], [{"path": "/data", "freeSpace": 200, "totalSpace": 1000}])[0]["total"] is None
    # two folders on one disk count once
    data = {"path": "/data/", "freeSpace": 201, "totalSpace": 1000}
    assert summarize_storage([{"path": "/data/tv", "freeSpace": 200}, {"path": "/data/anime", "freeSpace": 200}], [system, data]) == [
        {"path": "/data/anime", "free": 200, "total": 1000}]
    # an app that doesn't say: fall back to the disk
    assert summarize_storage([{"path": "/data/tv"}], [system, data])[0]["free"] == 201


def test_storage_only_counts_folders_that_hold_media():
    roots = [{"path": "/home", "freeSpace": 2}, {"path": "/movies/", "freeSpace": 800}, {"path": "/movies/kids", "freeSpace": 700}]

    def paths(library):
        return [s["path"] for s in summarize_storage(roots, [], library)]
    assert paths([("/movies/Dune (2021)", True), ("/movies/kids/Up (2009)", True)]) == ["/movies/", "/movies/kids"]
    assert paths([("/movies/Dune (2021)", True), ("/home/Never Found (2020)", False)]) == ["/movies/"]  # nothing stored there
    assert paths([("/movies/Dune (2021)", False)]) == ["/movies/"]          # nothing stored anywhere yet
    assert paths([]) == paths(None) == paths([("/elsewhere/X", True)]) == ["/home", "/movies/", "/movies/kids"]


@respx.mock
async def test_radarr_and_sonarr_leave_out_an_unused_root_folder():
    for port, lib in ((7878, "movie"), (8989, "series")):
        arr_common(port)
        respx.get(f"{H}:{port}/api/v3/rootfolder").mock(return_value=httpx.Response(200, json=[{"path": "/home", "freeSpace": 5}, {"path": "/data/tv", "freeSpace": 200}]))
        respx.get(f"{H}:{port}/api/v3/{lib}").mock(return_value=httpx.Response(200, json=[
            {"id": 1, "path": "/data/tv/A", "hasFile": True, "statistics": {"episodeFileCount": 3}}]))
        respx.get(f"{H}:{port}/api/v3/calendar").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{H}:8989/api/v3/wanted/missing").mock(return_value=httpx.Response(200, json={"totalRecords": 0}))
    for c in (RadarrConnector(cfg(7878)), SonarrConnector(cfg(8989))):
        assert (await c.fetch_summary())["storage"] == [{"path": "/data/tv", "free": 200, "total": 1000}]
