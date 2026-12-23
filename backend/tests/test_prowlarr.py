import json

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.base import ConnectorError
from app.connectors.prowlarr import ProwlarrConnector

P = "http://10.0.0.7:9696/api/v1"


def pr():
    return ProwlarrConnector(ConnectionConfig(host="10.0.0.7", port=9696, credentials={"api_key": "k"}), memo={})


@respx.mock
async def test_indexers_state_and_today_stats():
    respx.get(f"{P}/indexer").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "name": "NZBgeek", "enable": True, "protocol": "usenet", "privacy": "private", "priority": 25},
        {"id": 2, "name": "1337x", "enable": True, "protocol": "torrent", "privacy": "public"},
        {"id": 3, "name": "Old", "enable": False, "protocol": "torrent"}]))
    respx.get(f"{P}/indexerstatus").mock(return_value=httpx.Response(200, json=[{"indexerId": 2, "disabledTill": "2099-01-01T00:00:00Z", "mostRecentFailure": "2026-12-01T00:00:00Z"}]))
    respx.get(f"{P}/indexerstats").mock(return_value=httpx.Response(200, json={"indexers": [
        {"indexerId": 1, "numberOfQueries": 40, "numberOfGrabs": 3, "numberOfFailedQueries": 1, "averageResponseTime": 420}]}))
    logs = respx.get(f"{P}/log").mock(return_value=httpx.Response(200, json={"records": [
        {"level": "info", "message": "Searching 1337x"},
        {"level": "warn", "message": "Unable to connect to indexer 1337x-mirror"},
        {"level": "warn", "message": "1337x: Unable to connect, check the log for more details", "exception": "[v2] HttpRequestException: Name does not resolve (1337x.to:443)\n at System.Net"}]}))
    items = (await pr().indexers())["items"]
    assert [i["state"] for i in items] == ["ok", "failing", "disabled"]
    assert items[0]["today"] == {"queries": 40, "grabs": 3, "failed": 1, "avg_response_ms": 420}
    assert items[1]["disabled_till"] == "2099-01-01T00:00:00Z"
    assert logs.call_count == 1 and items[0]["reasons"] == []
    assert items[1]["reasons"][0]["said"] == "Unable to connect, check the log for more details"  # not the mirror's
    assert items[1]["reasons"][0]["why"] == "Its address can't be found."  # from the exception: the message is vague


@respx.mock
async def test_a_failing_indexer_whose_log_is_out_of_reach_still_says_something():
    respx.get(f"{P}/indexer").mock(return_value=httpx.Response(200, json=[{"id": 2, "name": "1337x", "enable": True}]))
    respx.get(f"{P}/indexerstatus").mock(return_value=httpx.Response(200, json=[{"indexerId": 2, "disabledTill": "2099-01-01T00:00:00Z"}]))
    respx.get(f"{P}/indexerstats").mock(return_value=httpx.Response(200, json={}))
    respx.get(f"{P}/log").mock(return_value=httpx.Response(500))
    d = await pr().indexers()
    assert "log doesn't say why" in d["items"][0]["reasons"][0]["why"] and d["_partial"] is None


@respx.mock
async def test_single_test_reports_validation_errors():
    respx.get(f"{P}/indexer/2").mock(return_value=httpx.Response(200, json={"id": 2, "name": "1337x", "enable": True}))
    route = respx.post(f"{P}/indexer/test").mock(return_value=httpx.Response(400, json=[
        {"propertyName": "", "errorMessage": "Unable to connect to indexer, check the log for more details", "severity": "error"}]))
    res = await pr().indexer_test([2])
    assert res == [{"id": 2, "ok": False, "errors": ["Unable to connect to indexer, check the log for more details"]}]
    assert json.loads(route.calls[0].request.content)["name"] == "1337x"  # full resource is sent back


@respx.mock
async def test_test_all():
    respx.post(f"{P}/indexer/testall").mock(return_value=httpx.Response(400, json=[
        {"id": 1, "isValid": True, "validationFailures": []},
        {"id": 2, "isValid": False, "validationFailures": [{"errorMessage": "Cloudflare challenge"}]}]))
    res = await pr().indexer_test(None)
    assert res == [{"id": 1, "ok": True, "errors": []}, {"id": 2, "ok": False, "errors": ["Cloudflare challenge"]}]


@respx.mock
async def test_test_all_uses_long_timeout():
    route = respx.post(f"{P}/indexer/testall").mock(return_value=httpx.Response(200, json=[]))
    await pr().indexer_test(None)
    assert route.calls[0].request.extensions["timeout"]["read"] == ProwlarrConnector.TEST_ALL_TIMEOUT


@respx.mock
async def test_test_all_read_timeout_is_readable():
    respx.post(f"{P}/indexer/testall").mock(side_effect=httpx.ReadTimeout(""))
    with pytest.raises(ConnectorError) as e:
        await pr().indexer_test(None)
    assert e.value.kind == "timeout" and "didn't finish the test" in str(e.value)


@respx.mock
async def test_enable_puts_full_resource_only_when_changed():
    respx.get(f"{P}/indexer/1").mock(return_value=httpx.Response(200, json={"id": 1, "name": "A", "enable": True, "fields": []}))
    respx.get(f"{P}/indexer/2").mock(return_value=httpx.Response(200, json={"id": 2, "name": "B", "enable": False, "fields": []}))
    put1 = respx.put(f"{P}/indexer/1").mock(return_value=httpx.Response(202, json={}))
    put2 = respx.put(f"{P}/indexer/2").mock(return_value=httpx.Response(202, json={}))
    await pr().set_indexer_enabled([1, 2], False)
    assert json.loads(put1.calls[0].request.content) == {"id": 1, "name": "A", "enable": False, "fields": []}
    assert not put2.called


@respx.mock
async def test_daily_stats_series():
    calls = []

    def handler(req):
        calls.append(req.url.params["startDate"])
        return httpx.Response(200, json={"indexers": [{"indexerId": 1, "indexerName": "A", "numberOfQueries": 10, "numberOfGrabs": 2,
                                                       "numberOfFailedQueries": 1, "averageResponseTime": 300}],
                                         "userAgents": [{"userAgent": "Sonarr/4.0", "numberOfQueries": 8, "numberOfGrabs": 1}]})
    respx.get(f"{P}/indexerstats").mock(side_effect=handler)
    c = pr()
    s = await c.indexer_stats(3)
    assert len(s["series"]) == 3 and s["series"][0]["queries"] == 10 and s["series"][-1]["avg_response_ms"] == 300
    assert s["indexers"][0] == {"id": 1, "name": "A", "queries": 10, "grabs": 2, "failed": 1, "rss": 0, "avg_response_ms": 300}
    assert s["user_agents"][0]["name"] == "Sonarr/4.0" and len(calls) == 4  # 3 days + total
    await c.indexer_stats(3)
    assert len(calls) == 4  # memoized


@respx.mock
async def test_applications_failing_from_health_and_last_sync():
    respx.get(f"{P}/applications").mock(return_value=httpx.Response(200, json=[
        {"id": 1, "name": "Sonarr", "implementation": "Sonarr", "syncLevel": "fullSync", "fields": [{"name": "baseUrl", "value": "http://10.0.0.5:8989"}]},
        {"id": 2, "name": "Radarr", "implementation": "Radarr", "syncLevel": "addOnly", "fields": []}]))
    respx.get(f"{P}/health").mock(return_value=httpx.Response(200, json=[
        {"source": "ApplicationStatusCheck", "type": "warning", "message": "Applications unavailable due to failures: Radarr"}]))
    respx.get(f"{P}/command").mock(return_value=httpx.Response(200, json=[
        {"id": 5, "name": "ApplicationIndexerSync", "status": "completed", "queued": "2026-12-01T10:00:00Z"},
        {"id": 9, "name": "ApplicationIndexerSync", "status": "failed", "queued": "2026-12-02T10:00:00Z"}]))
    respx.get(f"{P}/log").mock(return_value=httpx.Response(200, json={"records": [
        {"level": "error", "message": "Radarr: Connection refused (10.0.0.9:7878)"}]}))
    d = await pr().applications()
    assert [(a["name"], a["failing"]) for a in d["items"]] == [("Sonarr", False), ("Radarr", True)]
    assert d["items"][1]["reasons"][0]["why"] == "It couldn't be reached."
    assert d["last_sync"]["id"] == 9 and d["last_sync"]["status"] == "failed"


@respx.mock
async def test_sync_command_allowed_and_unknown_rejected():
    import pytest

    from app.connectors.base import ConnectorError
    route = respx.post(f"{P}/command").mock(return_value=httpx.Response(201, json={"id": 1, "name": "ApplicationIndexerSync", "status": "queued"}))
    await pr().run_action("sync_apps")
    assert json.loads(route.calls[0].request.content) == {"name": "ApplicationIndexerSync"}
    with pytest.raises(ConnectorError):
        await pr().run_action("rss_sync")


@respx.mock
async def test_app_status_skips_storage_for_prowlarr():
    for path, body in (("system/status", {"version": "1.30"}), ("health", []), ("log", {"records": []}), ("update", [])):
        respx.get(f"{P}/{path}").mock(return_value=httpx.Response(200, json=body))
    c = pr()
    st = await c.app_status()
    assert st["disks"] is None and st["_partial"] is None and st["system"]["version"] == "1.30"


def test_failures_parser_handles_any_shape():
    f = ProwlarrConnector._failures
    assert f([{"errorMessage": "a"}, {"message": "b"}, "c"]) == ["a", "b", "c"]
    assert f({"validationFailures": [{"errorMessage": "x"}]}) == ["x"]
    assert f("Bad Gateway from reverse proxy") == ["Bad Gateway from reverse proxy"]
    assert f(None) == [] and f({}) == []


@respx.mock
async def test_single_test_with_plain_text_error():
    respx.get(f"{P}/indexer/9").mock(return_value=httpx.Response(200, json={"id": 9}))
    respx.post(f"{P}/indexer/test").mock(return_value=httpx.Response(400, text="Indexer unreachable"))
    assert await pr().indexer_test([9]) == [{"id": 9, "ok": False, "errors": ["Indexer unreachable"]}]


# ---- self-update ---------------------------------------------------------------
UPDATES = [{"version": "3.1.0.5799", "installable": True, "installed": False},
           {"version": "2.7.0.5723", "installable": False, "installed": True}]


def _status(**kw):
    return {"appName": "Prowlarr", "version": "2.7.0.5723", "isDocker": False, "packageUpdateMechanism": "builtIn", **kw}


@pytest.mark.parametrize("status, can_install", [
    (_status(), True),
    (_status(isDocker=True, packageUpdateMechanism="docker"), False),
    (_status(packageUpdateMechanism="apt"), False),
    ({"appName": "Prowlarr", "version": "2.7.0.5723", "isDocker": False}, True),  # older versions: no mechanism field
])
def test_update_mechanism(status, can_install):
    m = ProwlarrConnector._update_mechanism(status, UPDATES[0])
    assert m["can_install"] is can_install and (m["blocked_reason"] is None) is can_install


@respx.mock
async def test_install_update_starts_builtin_updater():
    respx.get(f"{P}/system/status").mock(return_value=httpx.Response(200, json=_status()))
    respx.get(f"{P}/update").mock(return_value=httpx.Response(200, json=UPDATES))
    cmd = respx.post(f"{P}/command").mock(return_value=httpx.Response(201, json={"id": 9, "name": "ApplicationUpdate", "status": "queued"}))
    res = await pr().install_update()
    assert json.loads(cmd.calls[0].request.content) == {"name": "ApplicationUpdate", "installMajorUpdate": True}
    assert res["from_version"] == "2.7.0.5723" and res["to_version"] == "3.1.0.5799" and res["command"]["id"] == 9


@respx.mock
async def test_install_update_refuses_docker_and_no_update():
    respx.get(f"{P}/system/status").mock(return_value=httpx.Response(200, json=_status(isDocker=True, packageUpdateMechanism="docker")))
    respx.get(f"{P}/update").mock(return_value=httpx.Response(200, json=UPDATES))
    cmd = respx.post(f"{P}/command")
    with pytest.raises(ConnectorError) as e:
        await pr().install_update()
    assert e.value.kind == "config" and "Docker" in e.value.message and not cmd.called
    respx.get(f"{P}/update").mock(return_value=httpx.Response(200, json=UPDATES[1:]))
    with pytest.raises(ConnectorError, match="no installable update"):
        await pr().install_update()
