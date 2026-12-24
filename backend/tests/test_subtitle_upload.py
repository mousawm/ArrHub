"""Uploading subtitles to Bazarr from the Media journey (payloads as in Bazarr's api/episodes and api/movies)."""
import httpx
import pytest
import respx

from test_subtitles import B, audits, bazarr

AR = {"name": "Arabic", "code2": "ar", "code3": "ara", "forced": False, "hi": False}
EN = {"name": "English", "code2": "en", "code3": "eng", "forced": False, "hi": False}
SRT = b"1\n00:00:01,000 --> 00:00:02,000\nHello\n"


def episode(**kw):
    return {"sonarrEpisodeId": 70, "sonarrSeriesId": 7, "season": 1, "episode": 2, "path": "/data/show/Copper Harbor/Season 01/Copper Harbor - S01E02.mkv",
            "subtitles": [{**EN, "path": "/data/show/x.en.srt"}], "missing_subtitles": [AR], **kw}


def upload(c, iid, *, name="Copper.Harbor.S01E02.ar.srt", content=SRT, **form):
    data = {"kind": "episode", "id": 70, "series_id": 7, "language": "ar", "video": "Copper Harbor - S01E02.mkv", "title": "Copper Harbor S01E02", **form}
    return c.post(f"/api/apps/{iid}/subtitles/upload", data={k: str(v) for k, v in data.items() if v is not None}, files={"file": (name, content)})


@pytest.fixture
def up(authed):
    with respx.mock(assert_all_called=False) as m:
        iid = bazarr(authed)
        rows = m.get(f"{B}/episodes").mock(return_value=httpx.Response(200, json={"data": [episode()]}))
        post = m.post(f"{B}/episodes/subtitles").mock(return_value=httpx.Response(204))
        yield authed, iid, rows, post, m


def test_an_episode_subtitle_goes_to_bazarr(up):
    c, iid, rows, post, _ = up
    r = upload(c, iid, name="C:\\subs\\كوبر S01E02.srt", hi="true")
    assert r.status_code == 200 and r.json() == {"ok": True, "sent": True}, r.text
    assert rows.calls[0].request.url.params["episodeid[]"] == "70"
    q, body = post.calls[0].request, post.calls[0].request.content
    assert q.url.params["seriesid"] == "7" and q.url.params["episodeid"] == "70"
    for k, v in (("language", "ar"), ("forced", "false"), ("hi", "true")):
        assert f'name="{k}"\r\n\r\n{v}\r\n'.encode() in body
    assert SRT in body and "كوبر S01E02.srt".encode() in body and b"C:" not in body
    a = audits("subtitles.upload")
    assert len(a) == 1 and a[0].details["title"] == "Copper Harbor S01E02" and a[0].details["file"] == "كوبر S01E02.srt"


def test_only_missing_asks_bazarr_right_before_it_sends(up):
    c, iid, rows, post, _ = up
    assert upload(c, iid, language="en").json() == {"ok": True, "sent": False}  # it has English
    assert upload(c, iid, language="en", hi="true").json()["sent"] is False  # which is as good as one for the hard of hearing
    assert upload(c, iid, language="ar").json()["sent"] is True
    assert upload(c, iid, language="en", forced="true").json()["sent"] is True  # a forced one is something else
    assert post.call_count == 2 and len(audits("subtitles.upload")) == 2
    assert upload(c, iid, language="en", only_missing="false").json()["sent"] is True  # replaces it
    # built into the video, but Bazarr was told that doesn't count
    rows.mock(return_value=httpx.Response(200, json={"data": [episode(subtitles=[{**AR, "path": None}])]}))
    assert upload(c, iid, language="ar").json()["sent"] is True
    rows.mock(return_value=httpx.Response(200, json={"data": [episode(subtitles=[{**AR, "path": None}], missing_subtitles=[])]}))
    assert upload(c, iid, language="ar").json()["sent"] is False


def test_it_never_ends_up_at_another_video(up):
    c, iid, rows, post, _ = up
    r = upload(c, iid, video="Copper Harbor - S01E02 2160p.mkv")  # upgraded, and Bazarr hasn't noticed
    assert r.status_code == 422 and "another video" in r.json()["detail"]["message"]
    assert upload(c, iid, series_id=8).status_code == 422  # the same id in another Sonarr
    rows.mock(return_value=httpx.Response(200, json={"data": []}))
    r = upload(c, iid)
    assert r.status_code == 422 and "doesn't know this episode" in r.json()["detail"]["message"]
    assert post.call_count == 0 and not audits("subtitles.upload")


@pytest.mark.parametrize("name,content,says", [
    ("a.zip", b"PK\x03\x04", ".srt"), ("a.srt", b"PK\x03\x04rest", "unpacked"), ("a.sub", b"\x00\x00\x01\xbaD", "picture"), ("a.srt", b" \n", "empty"), ("a.srt", b"x" * (10 * 1024 * 1024 + 1), "too big"),
])
def test_what_is_not_a_subtitle_is_refused(up, name, content, says):
    c, iid, _, post, _ = up
    r = upload(c, iid, name=name, content=content)
    assert r.status_code == 422 and says in r.json()["detail"]["message"]
    assert post.call_count == 0


def test_bazarr_problems_say_what_to_do(up):
    c, iid, _, post, _ = up
    post.mock(return_value=httpx.Response(500, json="Episode file not found. Path mapping issue?"))
    assert "path mappings" in upload(c, iid).json()["detail"]["message"]
    post.mock(side_effect=httpx.ReadTimeout("slow"))
    r = upload(c, iid)
    assert r.status_code == 502 and "may still be adding" in r.json()["detail"]["message"]
    assert upload(c, iid, language="a r").status_code == 400
    assert upload(c, iid, series_id=None).status_code == 400
    ro = bazarr(c, name="Bazarr RO", options={"read_only": True})
    assert upload(c, ro).status_code == 403


def test_movies_and_languages(up):
    c, iid, _, _, m = up
    m.get(f"{B}/movies").mock(return_value=httpx.Response(200, json={"data": [{"radarrId": 4, "path": "D:\\movies\\Paper Lanterns.mkv", "subtitles": [], "missing_subtitles": [AR]}]}))
    post = m.post(f"{B}/movies/subtitles").mock(return_value=httpx.Response(204))
    assert upload(c, iid, kind="movie", id=4, series_id=None, video="paper lanterns.mkv").json()["sent"] is True
    assert post.calls[0].request.url.params["radarrid"] == "4"
    m.get(f"{B}/system/languages").mock(return_value=httpx.Response(200, json=[{"name": "Arabic", "code2": "ar", "code3": "ara", "enabled": True}, {"name": "French", "code2": "fr", "code3": "fra", "enabled": False}]))
    assert c.get(f"/api/apps/{iid}/subtitles/languages").json() == [{"code": "ar", "code3": "ara", "name": "Arabic", "enabled": True}, {"code": "fr", "code3": "fra", "name": "French", "enabled": False}]


def test_what_is_there_already():
    from app.connectors.bazarr import _there
    f = lambda **k: {**AR, "path": "/x.srt", **k}  # noqa: E731
    assert _there({"subtitles": [f()]}) == (["ar", "ar:hi"], ["ar"])
    assert _there({"subtitles": [f(forced=True)], "missing_subtitles": [AR]}) == (["ar:forced"], ["ar:forced"])
    assert _there({"subtitles": [f(hi=True)], "missing_subtitles": [AR]}) == (["ar:hi"], ["ar:hi"])
    assert _there({"subtitles": [f()], "missing_subtitles": [AR]})[0] == ["ar", "ar:hi"]  # a file that's there is never overwritten unasked
    assert _there({}) == ([], [])
