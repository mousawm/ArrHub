import json

import httpx
import pytest
import respx

from app.connectors import ConnectionConfig
from app.connectors.base import ConnectorError
from app.connectors.seerr import SeerrConnector

S = "http://10.0.0.8:5055/api/v1"


def se(memo=None):
    return SeerrConnector(ConnectionConfig(host="10.0.0.8", port=5055, credentials={"api_key": "k"}), memo=memo if memo is not None else {})


@respx.mock
async def test_requests_enriched_and_paged():
    route = respx.get(f"{S}/request").mock(return_value=httpx.Response(200, json={"pageInfo": {"pages": 3, "results": 61}, "results": [
        {"id": 9, "status": 1, "type": "tv", "is4k": True, "createdAt": "2026-12-01T10:00:00Z", "requestedBy": {"id": 2, "displayName": "Sara"},
         "seasons": [{"seasonNumber": 2}, {"seasonNumber": 1}], "media": {"tmdbId": 95396, "status": 2, "status4k": 3, "mediaType": "tv"}}]}))
    respx.get(f"{S}/request/count").mock(return_value=httpx.Response(200, json={"pending": 4}))
    tv = respx.get(f"{S}/tv/95396").mock(return_value=httpx.Response(200, json={"name": "Severance", "firstAirDate": "2022-02-18", "posterPath": "/sev.jpg"}))
    memo: dict = {}
    d = await se(memo).requests("pending", page=2)
    it = d["items"][0]
    assert route.calls[0].request.url.params["skip"] == "24" and route.calls[0].request.url.params["filter"] == "pending"
    assert (it["title"], it["year"], it["poster"], it["seasons"], it["media_status"], it["is4k"]) == ("Severance", 2022, "/t/p/w300/sev.jpg", [1, 2], "processing", True)
    assert (d["pages"], d["total"], d["counts"]) == (3, 61, {"pending": 4})
    await se(memo).requests("pending", page=2)
    assert tv.call_count == 1  # title lookups cached


async def test_unknown_filter_and_action_rejected():
    with pytest.raises(ConnectorError):
        await se().requests("everything")
    with pytest.raises(ConnectorError):
        await se().request_action([1], "delete")


@respx.mock
async def test_approve_posts_per_request():
    a = respx.post(f"{S}/request/5/approve").mock(return_value=httpx.Response(200, json={}))
    b = respx.post(f"{S}/request/6/approve").mock(return_value=httpx.Response(200, json={}))
    await se().request_action([5, 6], "approve")
    assert a.called and b.called


@respx.mock
async def test_users_with_quotas_no_email():
    respx.get(f"{S}/user").mock(return_value=httpx.Response(200, json={"results": [
        {"id": 1, "displayName": "Mousa", "email": "x@y.z", "permissions": 2, "userType": 3, "requestCount": 40},
        {"id": 2, "displayName": "Sara", "permissions": 32, "userType": 2, "requestCount": 3}]}))
    respx.get(f"{S}/user/1/quota").mock(return_value=httpx.Response(200, json={"movie": {"limit": 0, "used": 0}, "tv": {}}))
    respx.get(f"{S}/user/2/quota").mock(return_value=httpx.Response(200, json={"movie": {"limit": 5, "days": 7, "used": 4, "remaining": 1, "restricted": True}}))
    users = await se().users()
    assert [(u["name"], u["admin"], u["type"]) for u in users] == [("Mousa", True, "Jellyfin"), ("Sara", False, "Local")]
    assert users[1]["quota"]["movie"] == {"limit": 5, "days": 7, "used": 4, "remaining": 1, "restricted": True}
    assert "email" not in json.dumps(users)


@respx.mock
async def test_app_status_sections_and_notices():
    respx.get(f"{S}/status").mock(return_value=httpx.Response(200, json={"version": "2.7.3", "updateAvailable": True, "commitsBehind": 4, "restartRequired": False}))
    respx.get(f"{S}/settings/about").mock(return_value=httpx.Response(200, json={"totalRequests": 61, "tz": "Asia/Amman"}))
    respx.get(f"{S}/request/count").mock(return_value=httpx.Response(200, json={"pending": 2}))
    st = await se().app_status()
    assert st["sections"][0]["rows"][0] == {"label": "Version", "value": "2.7.3", "tone": None}
    assert {"label": "Pending", "value": "2", "tone": "warn"} in st["sections"][1]["rows"]
    assert st["notices"][0]["tone"] == "info"
