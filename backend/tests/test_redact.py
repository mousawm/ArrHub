"""Credentials in text that other apps wrote never reach the browser, the database or the log."""
import io
import logging
import time

import pytest
import respx
from test_arr_settings import QBIT, R, audits, radarr

from app.audit import _scrub
from app.connectors import ConnectionConfig
from app.connectors.arr import messages, summarize_health, summarize_queue
from app.connectors.base import ConnectorError
from app.connectors.jellyfin import JellyfinConnector
from app.connectors.prowlarr import ProwlarrConnector
from app.connectors.radarr import RadarrConnector
from app.connectors.sabnzbd import SABnzbdConnector
from app.reasons import explain
from app.redact import MaskingFormatter, mask_secrets

KEY = "0123456789abcdef0123456789abcdef"
URL = f"http://indexers.example:9696/47/api?t=caps&apikey={KEY}"
SAID = f"HTTP request failed: [429:TooManyRequests] [GET] at [{URL}]"
SAFE = "HTTP request failed: [429:TooManyRequests] [GET] at [http://indexers.example:9696/47/api?t=caps&apikey=***]"
H = "http://10.0.0.5:1"


def conn(cls):
    return cls(ConnectionConfig(host="10.0.0.5", port=1, credentials={"api_key": "k"}), memo={})


@pytest.mark.parametrize("text, want", [
    (SAID, SAFE),
    ("http://a.example/x?api_key=s3cret&t=1", "http://a.example/x?api_key=***&t=1"),
    ("http://a.example/x?access_token=s3cret.", "http://a.example/x?access_token=***."),
    ("http://a.example/x?X-Plex-Token=s3cret", "http://a.example/x?X-Plex-Token=***"),
    ("http://a.example/x?PassKey=s3cret, then", "http://a.example/x?PassKey=***, then"),
    ("http://a.example/x?torrent_pass=s3cret&password=p]w&a=1", "http://a.example/x?torrent_pass=***&password=***&a=1"),
    ("http://a.example/x?key=s3cret", "http://a.example/x?key=***"),
    (f"http://a.example/getnzb/1.nzb&i=12&r={KEY}", "http://a.example/getnzb/1.nzb&i=12&r=***"),
    ("http://a.example/x?t=caps\\u0026apikey=s3cret", "http://a.example/x?t=caps\\u0026apikey=***"),
    ("url=http%3A%2F%2Fa.example%3Fapikey%3Ds3cret&x=1", "url=http%3A%2F%2Fa.example%3Fapikey%3D***&x=1"),
    ("password='two words' given", "password=*** given"),
    ("at http://bob:hunter2@a.example:81/x", "at http://bob:***@a.example:81/x"),
    ("at http://bob:hun@ter:2@a.example/x", "at http://bob:***@a.example/x"),
    ("at https://s3cret@a.example/x", "at https://***@a.example/x"),
    ('{"apiKey": "s3cret", "port": 1}', '{"apiKey": "***", "port": 1}'),
    (f"X-Api-Key: {KEY}", "X-Api-Key: ***"),
    ("Authorization: Bearer abc.def-0123456789", "Authorization: Bearer ***"),
    (f"https://tracker.example/{KEY}/announce", "https://tracker.example/***/announce"),
    (f"https://tracker.example/announce.php/{KEY}", "https://tracker.example/announce.php/***"),
    (f"[POST] at [https://api.telegram.org/bot123456:{KEY}/sendMessage]", "[POST] at [https://api.telegram.org/bot123456:***"),
    (f"https://discord.com/api/webhooks/123456/{KEY}", "https://discord.com/api/webhooks/123456/***"),
])
def test_masks_only_the_secret(text, want):
    out = mask_secrets(text)
    assert out.startswith(want) and mask_secrets(out) == out
    assert not any(s in out for s in (KEY, "s3cret", "hunter2", "ter:2", "p]w", "two words", "abc.def"))


@pytest.mark.parametrize("text", [
    "ApiKey: Unable to connect to indexer", "ApiKey: Invalid API key", "Password: Authentication failure (HTTP 401)",
    "ApiKey: System.Net.Http.HttpRequestException", "Invalid token", "Basic authentication is required", "apikey= is empty",
    "http://a.example:8989/api?t=caps&bypass=true&r=5", "Recycle bin: path /data/media does not exist", "Ask bob@a.example", "", None, 5,
])
def test_leaves_normal_text_alone(text):
    assert mask_secrets(text) == text


def test_long_text_is_quick():
    start = time.perf_counter()
    for part in ("apikey=" + "." * 50_000, "://" * 20_000, "/a1" * 20_000, "a" * 60_000, "token : " * 8_000, "a1b2" * 15_000):
        mask_secrets(part)
    assert time.perf_counter() - start < 5


def test_rejected_save_and_test_hide_the_key(authed):
    c = authed
    rid = radarr(c)
    base = f"/api/apps/{rid}/settings/providers/downloadclient"
    said = [{"propertyName": "", "errorMessage": SAID}]
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{R}/downloadclient/3").respond(json=QBIT)
        m.get(f"{R}/downloadclient").respond(json=[QBIT])
        m.get(f"{R}/downloadclient/schema").respond(json=[QBIT])
        m.put(f"{R}/downloadclient/3").respond(400, json=said)
        m.post(f"{R}/downloadclient/test").respond(400, json=said)
        r = c.put(f"{base}/3", json={"props": {"enable": False}})
        assert r.status_code == 422 and r.json()["detail"]["message"] == SAFE
        t = c.post(f"{base}/3/test", json={})
        assert t.json() == {"ok": False, "message": SAFE}
    assert KEY not in str(audits(c, ""))


def test_connector_error_covers_every_message():
    e = ConnectorError("bad_response", f"Unexpected redirect to {URL}")
    assert KEY not in e.message and KEY not in str(e)


async def test_a_cut_off_error_page_hides_the_password():
    c = conn(RadarrConnector)
    # the cut at 200 characters falls inside the password, before the @ that gives it away
    body = "x" * 175 + " http://bob:hunter2-hunter2-hunter2@a.example/"
    with respx.mock:
        respx.get(f"{H}/api/v3/system/status").respond(500, text=body)
        res = await c.test_connection()
    assert not res.ok and "HTTP 500" in res.message and "hunter2" not in res.message


async def test_health_logs_and_queue():
    row = {"title": "Release", "trackedDownloadStatus": "warning", "errorMessage": SAID, "statusMessages": [{"title": "f", "messages": [SAID]}]}
    assert messages(row) == [SAFE]
    assert KEY not in str(summarize_queue({"records": [row]}))
    assert summarize_health([{"type": "error", "source": "IndexerStatusCheck", "message": SAID}])[0]["message"] == SAFE
    assert explain(SAID)["said"] == SAFE and explain(SAID)["why"]
    with respx.mock:
        respx.get(f"{H}/api/v3/log").respond(json={"records": [{"level": "Error", "message": SAID, "exception": f"Boom {URL}\n at X"}]})
        logs = await conn(RadarrConnector).logs()
        assert logs[0]["message"] == SAFE and logs[0]["exception"].endswith("apikey=***\n at X")
        respx.get(f"{H}/api").respond(json={"history": {"slots": [{"status": "Failed", "fail_message": f"URL Fetching failed; {URL}"}]}})
        assert KEY not in str(await conn(SABnzbdConnector).history())
        respx.get(f"{H}/System/Logs/Log").respond(text=f"start\nfailed {URL}\n")
        assert KEY not in str(await conn(JellyfinConnector).server_log("log_1.log"))


async def test_prowlarr_test_failures():
    with respx.mock:
        respx.post(f"{H}/api/v1/indexer/testall").respond(json=[{"id": 1, "isValid": False, "validationFailures": [{"errorMessage": SAID}]}])
        assert (await conn(ProwlarrConnector).indexer_test(None))[0]["errors"] == [SAFE]


def test_audit_details():
    assert _scrub({"error": SAID, "n": 3, "apiKey": "x", "list": [SAID]}) == {"error": SAFE, "n": 3, "apiKey": "***", "list": [SAFE]}


def test_log_lines_and_tracebacks():
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(MaskingFormatter("%(levelname)s %(message)s"))
    log = logging.Logger("redact-test")
    log.addHandler(handler)
    log.warning("Failed: %s", SAID)
    try:
        raise ValueError(SAID)
    except ValueError:
        log.exception("Crashed")
    assert KEY not in out.getvalue() and out.getvalue().count("apikey=***") == 2 and "Traceback" in out.getvalue()
