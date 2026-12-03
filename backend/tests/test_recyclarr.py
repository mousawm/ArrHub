"""Stage 11: Recyclarr v9 (HTTP API). Payloads follow the v9.0.0 OpenAPI document (plan.md §4)."""
import httpx
import respx

from app.connectors.recyclarr import RecyclarrConnector
from app.db import AuditLog, SessionLocal
from app.services.alerts import evaluate

Y = "http://10.0.0.20:7982/api/v1"
J1 = "11111111-1111-1111-1111-111111111111"  # scheduled real sync, partial
J2 = "22222222-2222-2222-2222-222222222222"  # manual preview, succeeded
J3 = "33333333-3333-3333-3333-333333333333"  # new


def add(c, **kw):
    r = c.post("/api/integrations", json=kw)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def recyclarr(c, **kw):
    return add(c, **{"type": "recyclarr", "name": "Recyclarr", "host": "10.0.0.20", "port": 7982, "credentials": {"api_key": "k" * 32}, **kw})


def audits(action):
    with SessionLocal() as db:
        return db.query(AuditLog).filter(AuditLog.action == action).all()


def job(jid, status, trigger="Manual", preview=False, instances=("sonarr-main", "radarr-4k")):
    return {"id": jid, "status": status, "trigger": trigger, "createdAt": "2026-12-01T00:00:00+00:00",
            "startedAt": "2026-12-01T00:00:01+00:00", "finishedAt": "2026-12-01T00:00:09+00:00", "scheduledFor": None,
            "skippedBecause": None, "instances": list(instances), "preview": preview,
            "progress": [{"name": n, "status": "Succeeded"} for n in instances]}


def pv(cur, des):
    return {"current": cur, "desired": des, "changed": cur != des}


RESULTS = {"id": J2, "status": "succeeded", "fault": None, "instances": [
    {"service": "radarr", "name": "radarr-4k", "status": "succeeded", "failure": None, "fault": None, "planningOutcomes": [], "pipelines": {
        "customFormats": {"status": "succeeded", "outcomes": [], "blockedBy": None, "deletes": [{"trashId": "x", "name": "Old CF"}], "items": [
            {"action": "create", "identity": {"trashId": "a", "name": "DV HDR10+"}, "selectionProvenance": {"source": "flatConfig", "groupName": None, "inclusionReason": "none", "profileNames": []},
             "name": pv(None, "DV HDR10+"), "includeWhenRenaming": pv(None, False), "specifications": [{"name": "DV", "change": "added"}]},
            {"action": "update", "identity": {"trashId": "b", "name": "x265 (HD)"}, "selectionProvenance": {"source": "flatConfig", "groupName": None, "inclusionReason": "none", "profileNames": []},
             "name": pv("x265 (HD)", "x265 (HD)"), "includeWhenRenaming": pv(False, False), "specifications": [{"name": "x265", "change": "changed"}, {"name": "Not 2160p", "change": "unchanged"}]},
            {"action": "unchanged", "identity": {"trashId": "c", "name": "BR-DISK"}, "selectionProvenance": {"source": "flatConfig", "groupName": None, "inclusionReason": "none", "profileNames": []},
             "name": pv("BR-DISK", "BR-DISK"), "includeWhenRenaming": pv(False, False), "specifications": []}]},
        "qualityProfiles": {"status": "succeeded", "outcomes": [{"code": "x", "severity": "warning", "blocking": False, "message": "Score below minimum", "subject": {"kind": "qualityProfile", "name": "UHD Bluray + WEB"}}],
                            "blockedBy": None, "items": [
            {"action": "update", "identity": {"kind": "guideBacked", "name": "UHD Bluray + WEB", "trashId": "p1"}, "name": pv("UHD Bluray + WEB", "UHD Bluray + WEB"),
             "language": {"reason": "unmanaged", "value": pv("Original", "Original")}, "upgradeAllowed": {"reason": "set", "value": pv(False, True)},
             "upgradeUntilQuality": {"reason": "set", "value": pv("Remux-2160p", "Remux-2160p")}, "upgradeUntilScore": {"reason": "set", "value": pv(10000, 10000)},
             "minimumFormatScore": {"reason": "set", "value": pv(0, 0)}, "minimumUpgradeFormatScore": {"reason": "set", "value": pv(1, 1)},
             "qualities": {"reason": "set", "value": {"current": [], "desired": [], "changed": False}},
             "customFormatScores": [{"name": "DV HDR10+", "trashId": "a", "reason": "set", "value": pv(None, 1600)},
                                    {"name": "BR-DISK", "trashId": "c", "reason": "set", "value": pv(-10000, -10000)}]}]},
        "qualitySizes": {"status": "succeeded", "outcomes": [], "blockedBy": None, "items": [
            {"action": "update", "quality": "Bluray-1080p", "minimum": pv({"kind": "numeric", "value": 50.4}, {"kind": "numeric", "value": 50.4}),
             "preferred": pv({"kind": "numeric", "value": 95}, {"kind": "numeric", "value": 99}), "maximum": pv({"kind": "numeric", "value": 400}, {"kind": "unlimited", "value": None})},
            {"action": "unchanged", "quality": "HDTV-720p", "minimum": pv(None, None), "preferred": pv(None, None), "maximum": pv(None, None)}]},
        "naming": {"status": "succeeded", "outcomes": [], "blockedBy": None, "settings": {"action": "update", "renameMovies": pv(True, True),
                   "standardMovieFormat": pv("{Movie Title}", "{Movie CleanTitle} {(Release Year)}"), "movieFolderFormat": None}},
        "mediaManagement": {"status": "blocked", "blockedBy": "qualityProfile", "settings": None}}},
    {"service": "sonarr", "name": "sonarr-main", "status": "failed", "failure": "serviceUnauthenticated", "fault": None, "planningOutcomes": [], "pipelines": {}},
]}


def test_normalize_results():
    out = RecyclarrConnector.normalize_results(RESULTS)
    r4k, son = out["instances"]
    assert r4k["service"] == "radarr" and r4k["counts"] == {"create": 1, "update": 4, "delete": 1} and out["total"] == 6
    cf = r4k["sections"][0]
    assert [(c["action"], c["name"]) for c in cf["changes"]] == [("create", "DV HDR10+"), ("update", "x265 (HD)"), ("delete", "Old CF")]
    assert cf["changes"][1]["details"] == [{"field": "Conditions changed", "to": "x265"}] and cf["unchanged"] == 1
    qp = r4k["sections"][1]
    assert qp["changes"][0]["details"] == [{"field": "Upgrades allowed", "from": "No", "to": "Yes"},
                                           {"field": "Score: DV HDR10+", "from": None, "to": 1600, "note": None}]
    assert qp["outcomes"][0]["severity"] == "warning" and qp["outcomes"][0]["subject"] == "UHD Bluray + WEB"
    qs = r4k["sections"][2]
    assert qs["changes"][0]["details"] == [{"field": "Preferred", "from": 95, "to": 99}, {"field": "Maximum", "from": 400, "to": "Unlimited"}]
    assert qs["unchanged"] == 1
    assert r4k["sections"][3]["changes"][0]["details"][0]["field"] == "Movie file format"
    assert r4k["sections"][4]["blocked_by"] == "quality profiles"
    assert son["failure_text"].startswith("Sonarr/Radarr rejected the API key") and son["total"] == 0


@respx.mock
def test_connection_auth_and_not_v9(authed):
    respx.get(f"{Y}/sync/schedule").mock(return_value=httpx.Response(401))
    iid = recyclarr(authed)
    r = authed.post("/api/integrations/test", json={"id": iid, "type": "recyclarr", "host": "10.0.0.20", "port": 7982, "credentials": {}}).json()
    assert not r["ok"] and r["error_kind"] == "auth" and "RECYCLARR_API_KEY" in r["message"]
    respx.get(f"{Y}/sync/schedule").mock(return_value=httpx.Response(404))
    r = authed.post("/api/integrations/test", json={"id": iid, "type": "recyclarr", "host": "10.0.0.20", "port": 7982, "credentials": {}}).json()
    assert not r["ok"] and "Recyclarr 9" in r["message"]
    route = respx.get(f"{Y}/sync/schedule").mock(return_value=httpx.Response(200, json={"enabled": True, "cron": "0 0 * * *", "timeZone": "Asia/Amman", "previousOccurrence": None, "nextOccurrence": "2026-12-04T00:00:00+03:00"}))
    r = authed.post("/api/integrations/test", json={"id": iid, "type": "recyclarr", "host": "10.0.0.20", "port": 7982, "credentials": {}}).json()
    assert r["ok"] and r["details"]["schedule"] == "0 0 * * *"
    assert route.calls[-1].request.headers["authorization"] == "Bearer " + "k" * 32


@respx.mock
def test_jobs_results_and_instances(authed):
    iid = recyclarr(authed)
    respx.get(f"{Y}/sync/jobs").mock(return_value=httpx.Response(200, json={"jobs": [
        {"id": J1, "status": "Partial", "trigger": "Scheduled", "createdAt": "2026-12-01T00:00:00+00:00"},
        {"id": J2, "status": "Succeeded", "trigger": "Manual", "createdAt": "2026-12-02T00:00:00+00:00"},
        {"id": J3, "status": "Running", "trigger": "Manual", "createdAt": "2026-12-03T00:00:00+00:00"}]}))
    d1 = respx.get(f"{Y}/sync/jobs/{J1}").mock(return_value=httpx.Response(200, json=job(J1, "Partial", "Scheduled")))
    respx.get(f"{Y}/sync/jobs/{J2}").mock(return_value=httpx.Response(200, json=job(J2, "Succeeded", preview=True)))
    respx.get(f"{Y}/sync/jobs/{J3}").mock(return_value=httpx.Response(200, json={**job(J3, "Running"), "progress": [{"name": "sonarr-main", "status": "Running"}]}))
    data = authed.get(f"/api/apps/{iid}/sync-jobs").json()
    assert [j["id"] for j in data["items"]] == [J3, J2, J1]  # newest first
    assert data["active"]["id"] == J3 and data["items"][1]["preview"] is True and data["items"][2]["trigger"] == "scheduled"
    authed.get(f"/api/apps/{iid}/sync-jobs")
    assert d1.call_count == 1  # finished jobs are cached

    respx.get(f"{Y}/sync/jobs/{J2}/results").mock(return_value=httpx.Response(200, json=RESULTS))
    res = authed.get(f"/api/apps/{iid}/sync-jobs/{J2}/results").json()
    assert res["available"] and res["total"] == 6
    respx.get(f"{Y}/sync/jobs/{J3}/results").mock(return_value=httpx.Response(409))
    assert authed.get(f"/api/apps/{iid}/sync-jobs/{J3}/results").json()["available"] is False
    assert authed.get(f"/api/apps/{iid}/sync-jobs/not-a-guid").status_code == 400
    inst = authed.get(f"/api/apps/{iid}/instances").json()
    assert {"name": "radarr-4k", "service": "radarr"} in inst and {"name": "sonarr-main", "service": "sonarr"} in inst


@respx.mock
def test_sync_preview_allowed_read_only_real_sync_blocked(authed):
    iid = recyclarr(authed)
    post = respx.post(f"{Y}/sync/jobs").mock(return_value=httpx.Response(202, json={"id": J3, "status": "Pending", "createdAt": "2026-12-03T00:00:00+00:00"}))
    r = authed.post(f"/api/apps/{iid}/sync", json={"preview": True, "service": "radarr"})
    assert r.status_code == 200 and r.json() == {"id": J3, "status": "pending"}
    assert post.calls[0].request.content == b'{"preview":true,"service":"radarr"}'
    r = authed.post(f"/api/apps/{iid}/sync", json={"preview": False, "instances": ["radarr-4k"], "preview_job": J2, "changes": 6})
    assert r.status_code == 200 and b'"instances":["radarr-4k"]' in post.calls[1].request.content
    a = audits("trash.sync")[0]
    assert a.details == {"scope": "radarr-4k", "job": J3, "preview_job": J2, "changes": 6}
    assert audits("trash.preview")

    post.mock(return_value=httpx.Response(400, json={"title": "Bad", "unknownInstances": ["radarr-hd"], "availableInstances": ["radarr-4k"]}))
    r = authed.post(f"/api/apps/{iid}/sync", json={"preview": True, "instances": ["radarr-hd"]})
    assert r.status_code == 400 and "radarr-hd" in r.json()["detail"]["message"]
    post.mock(return_value=httpx.Response(409, json={}))
    assert "no Sonarr or Radarr" in authed.post(f"/api/apps/{iid}/sync", json={"preview": True}).json()["detail"]["message"]
    assert authed.post(f"/api/apps/{iid}/sync", json={"preview": True, "instances": ["bad/name"]}).status_code == 400

    ro = recyclarr(authed, name="RO", options={"read_only": True})
    post.mock(return_value=httpx.Response(202, json={"id": J3, "status": "Pending", "createdAt": "x"}))
    assert authed.post(f"/api/apps/{ro}/sync", json={"preview": True}).status_code == 200
    assert authed.post(f"/api/apps/{ro}/sync", json={"preview": False}).status_code == 403


@respx.mock
def test_templates_schedule_diagnostics_custom_formats(authed):
    iid = recyclarr(authed)
    respx.get(f"{Y}/config-templates").mock(return_value=httpx.Response(200, json={"items": [
        {"id": "radarr-uhd-bluray-web", "service": "radarr", "profileName": "UHD Bluray + WEB", "profileTrashId": "p1", "trashUrl": "https://trash-guides.info/x"}]}))
    yml = respx.get(f"{Y}/config-templates/radarr-uhd-bluray-web").mock(return_value=httpx.Response(200, text="radarr:\n  uhd:\n", headers={"content-type": "application/yaml"}))
    assert authed.get(f"/api/apps/{iid}/templates").json()[0]["profile"] == "UHD Bluray + WEB"
    assert authed.get(f"/api/apps/{iid}/templates/radarr-uhd-bluray-web").json()["yaml"].startswith("radarr:")
    assert yml.calls[0].request.headers["accept"] == "application/yaml"
    assert authed.get(f"/api/apps/{iid}/templates/..%2Fx").status_code in (400, 404)

    respx.get(f"{Y}/sync/schedule").mock(return_value=httpx.Response(200, json={"enabled": False, "cron": "0 0 * * *", "timeZone": "UTC", "previousOccurrence": None, "nextOccurrence": None}))
    respx.get(f"{Y}/diagnostics").mock(return_value=httpx.Response(200, json={"diagnostics": [{"id": "d1", "code": "DeprecatedSetting", "severity": "warning", "message": "replace_existing_custom_formats is deprecated", "data": None}]}))
    respx.get(f"{Y}/sync/jobs").mock(return_value=httpx.Response(200, json={"jobs": []}))
    st = authed.get(f"/api/apps/{iid}/status").json()
    assert st["schedule"]["enabled"] is False and any("schedule is off" in n["text"] for n in st["notices"])
    assert any(n["tone"] == "warn" and "deprecated" in n["text"] for n in st["notices"])

    respx.get(f"{Y}/instances/radarr-4k/custom-formats").mock(return_value=httpx.Response(200, json={"items": [{"id": 9, "name": "x265 (HD)"}, {"id": 3, "name": "BR-DISK"}]}))
    assert [x["name"] for x in authed.get(f"/api/apps/{iid}/custom-formats", params={"instance": "radarr-4k"}).json()["items"]] == ["BR-DISK", "x265 (HD)"]
    dele = respx.delete(f"{Y}/instances/radarr-4k/custom-formats/9").mock(return_value=httpx.Response(204))
    assert authed.post(f"/api/apps/{iid}/custom-formats/delete", json={"instance": "radarr-4k", "id": 9, "name": "x265 (HD)"}).status_code == 200
    assert dele.called and audits("trash.custom_format_delete")[0].details["name"] == "x265 (HD)"
    ro = recyclarr(authed, name="RO", options={"read_only": True})
    assert authed.post(f"/api/apps/{ro}/custom-formats/delete", json={"instance": "radarr-4k", "id": 9}).status_code == 403


def test_sync_failure_alerts():
    from types import SimpleNamespace as NS
    row = NS(id=5, type="recyclarr", name="Recyclarr")
    snap = {5: NS(state="online", message="", hint="")}
    s = {5: {"last_sync": {"id": J1, "status": "partial", "trigger": "scheduled", "instances": ["radarr-4k"]},
             "health": [{"type": "warning", "message": "Deprecated setting", "source": "Recyclarr config"}]}}
    c = {x.fingerprint: x for x in evaluate([row], snap, s)}
    assert c["trash-sync:5"].severity == "warning" and c["trash-sync:5"].title == "TRaSH sync was only partly applied"
    assert c["trash-sync:5"].link == f"/app/5/history?id={J1}" and "Scheduled run" in c["trash-sync:5"].message
    assert any(k.startswith("health:5:") for k in c)
    s[5]["last_sync"]["status"] = "succeeded"
    assert "trash-sync:5" not in {x.fingerprint for x in evaluate([row], snap, s)}
