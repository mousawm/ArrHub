"""Stage 11b: built-in TRaSH engine (D32–D35). A small guide in the real TRaSH JSON layout is
served by a fake GitHub; a stateful fake Radarr records what ArrHub writes."""
import copy
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.db import AuditLog, SessionLocal
from app.services.trash import engine
from app.services.trash.guides import GuideStore, git_blob_sha

GH, RAW = "https://api.github.com", "https://raw.githubusercontent.com"
REPO = "TRaSH-Guides/Guides"
R = "http://10.0.0.30:7878/api/v3"

CF = {
    "cf1": {"name": "DV HDR10+", "trash_scores": {"default": 1600, "sqp": 1500}, "includeCustomFormatWhenRenaming": False,
            "specifications": [{"name": "DV HDR10+", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True,
                                "fields": {"value": "\\bDV\\b.*HDR10"}}]},
    "cf2": {"name": "x265 (HD)", "trash_scores": {"default": -10000},
            "specifications": [{"name": "x265", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "x265"}},
                               {"name": "Not 2160p", "implementation": "ResolutionSpecification", "negate": True, "required": True, "fields": {"value": 2160}}]},
    "cf3": {"name": "BR-DISK", "trash_scores": {"default": -10000},
            "specifications": [{"name": "BR-DISK", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "BR-DISK"}}]},
    "cf4": {"name": "SDR", "trash_scores": {"default": -10000},
            "specifications": [{"name": "SDR", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "SDR"}}]},
    "cf5": {"name": "SDR (no WEBDL)", "trash_scores": {"default": -10000},
            "specifications": [{"name": "SDR", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "SDR"}}]},
    "cf6": {"name": "Repack/Proper", "trash_scores": {"default": 5},
            "specifications": [{"name": "Repack", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True, "fields": {"value": "REPACK"}}]},
    "cf7": {"name": "LQ", "trash_scores": {"default": -10000},
            "specifications": [{"name": "LQ", "implementation": "ReleaseGroupSpecification", "negate": False, "required": True, "fields": {"value": "YIFY"}}]},
}
P1 = {"trash_id": "p1", "name": "UHD Bluray + WEB", "trash_description": "UHD", "trash_url": "https://trash-guides.info/x",
      "group": 1, "upgradeAllowed": True, "cutoff": "Bluray-2160p", "minFormatScore": 0, "cutoffFormatScore": 10000,
      "minUpgradeFormatScore": 1, "language": "Original", "trash_quality_definition": {"movie": "qs1"},
      "items": [{"name": "Bluray-2160p", "allowed": True}, {"name": "WEB 2160p", "allowed": True, "items": ["WEBRip-2160p", "WEBDL-2160p"]},
                {"name": "Bluray-1080p", "allowed": False}],
      "formatItems": {"DV HDR10+": "cf1", "BR-DISK": "cf3", "LQ": "cf7"}}


def guide_files() -> dict[str, bytes]:
    f: dict[str, dict] = {}
    for tid, c in CF.items():
        f[f"radarr/cf/{c['name'].lower().replace(' ', '-').replace('/', '-')}.json"] = {"trash_id": tid, **c}
    f["radarr/cf-groups/golden-rule.json"] = {"name": "[Optional] Golden Rule UHD", "trash_id": "g1", "default": "true",
        "custom_formats": [{"name": "x265 (HD)", "trash_id": "cf2", "required": False, "default": True}],
        "quality_profiles": {"include": {"UHD Bluray + WEB": "p1"}}}
    f["radarr/cf-groups/repack.json"] = {"name": "[Required] Repack", "trash_id": "g2", "default": "true",
        "custom_formats": [{"name": "Repack/Proper", "trash_id": "cf6", "required": True}], "quality_profiles": {"include": {"UHD Bluray + WEB": "p1"}}}
    f["radarr/cf-groups/sdr.json"] = {"name": "[HDR] SDR", "trash_id": "g3",
        "custom_formats": [{"name": "SDR", "trash_id": "cf4", "required": False}, {"name": "SDR (no WEBDL)", "trash_id": "cf5", "required": False}],
        "quality_profiles": {"include": {"UHD Bluray + WEB": "p1"}}}
    f["radarr/quality-profiles/uhd-bluray-web.json"] = P1
    f["radarr/quality-size/movie.json"] = {"trash_id": "qs1", "type": "movie", "qualities": [
        {"quality": "Bluray-2160p", "min": 102, "preferred": 1999, "max": 2000},
        {"quality": "WEBDL-2160p", "min": 34.5, "preferred": 1999, "max": 2000},
        {"quality": "Nope-4320p", "min": 1, "preferred": 2, "max": 3}]}
    f["radarr/naming/radarr-naming.json"] = {"folder": {"default": "{Movie CleanTitle} ({Release Year})",
        "jellyfin-tmdb": "{Movie CleanTitle} ({Release Year}) [tmdbid-{TmdbId}]"},
        "file": {"standard": "{Movie CleanTitle} {(Release Year)} {[Quality Full]}"}}
    f["radarr/conflicts.json"] = {"custom_formats": [{"cf4": {"name": "SDR"}, "cf5": {"name": "SDR (no WEBDL)"}}]}
    f["radarr/quality-profile-groups/groups.json"] = [{"name": "Standard", "profiles": {"uhd-bluray-web": "p1"}}]
    f["sonarr/cf/lq.json"] = {"trash_id": "s1", "name": "LQ", "trash_scores": {"default": -10000}, "specifications": []}
    f["sonarr/naming/sonarr-naming.json"] = {"season": {"default": "Season {season:00}"}}
    f["guide-only/readme.json"] = {"ignored": True}
    return {k: json.dumps(v).encode() for k, v in f.items()}


def mock_github(router, files, commit="c0ffee" * 6 + "abcd", fail_raw=None):
    entries = [{"path": p, "type": "blob", "sha": git_blob_sha(b)} for p, b in files.items()]
    router.get(f"{GH}/repos/{REPO}/commits/master").respond(json={"sha": commit, "commit": {
        "tree": {"sha": "root"}, "committer": {"date": "2026-12-01T10:00:00Z"}}})
    router.get(f"{GH}/repos/{REPO}/git/trees/root").respond(json={"tree": [{"path": "docs", "type": "tree", "sha": "docs"}]})
    router.get(f"{GH}/repos/{REPO}/git/trees/docs").respond(json={"tree": [{"path": "json", "type": "tree", "sha": "json"}]})
    router.get(f"{GH}/repos/{REPO}/git/trees/json", params={"recursive": "1"}).respond(json={"tree": entries, "truncated": False})
    hits = []

    def raw(request):
        p = request.url.path.split("/docs/json/", 1)[1]
        hits.append(p)
        if fail_raw and p == fail_raw:
            return httpx.Response(200, content=b"tampered")
        return httpx.Response(200, content=files[p])

    router.get(url__regex=rf"{RAW}/{REPO}/{commit}/docs/json/.*").mock(side_effect=raw)
    return hits


# ---- fake Radarr ---------------------------------------------------------------------------------
def q(i, name):
    return {"quality": {"id": i, "name": name}, "items": [], "allowed": False}


class FakeRadarr:
    def __init__(self, version="5.20.1.9773"):
        self.version = version
        self.cfs = [{"id": 1, "name": "BR-DISK", "includeCustomFormatWhenRenaming": False, "specifications": [
            {"name": "BR-DISK", "implementation": "ReleaseTitleSpecification", "negate": False, "required": True,
             "fields": [{"name": "value", "value": "BR-DISK", "label": "Value"}]}]},
            {"id": 2, "name": "LQ", "includeCustomFormatWhenRenaming": False, "specifications": [
                {"name": "LQ", "implementation": "ReleaseGroupSpecification", "negate": False, "required": True,
                 "fields": [{"name": "value", "value": "OLD"}]}]},
            {"id": 3, "name": "My own CF", "specifications": []}]
        self.schema = {"name": "", "upgradeAllowed": False, "cutoff": 0, "minFormatScore": 0, "cutoffFormatScore": 0,
                       "minUpgradeFormatScore": 1, "language": {"id": -1, "name": "Any"}, "formatItems": [],
                       "items": [q(0, "Unknown"), q(7, "Bluray-1080p"), q(17, "WEBRip-2160p"), q(18, "WEBDL-2160p"), q(19, "Bluray-2160p")]}
        self.profiles = [{"id": 1, "name": "Any", **{k: v for k, v in copy.deepcopy(self.schema).items() if k != "name"},
                          "formatItems": [{"format": 3, "name": "My own CF", "score": 50}]}]
        self.defs = [{"id": 10, "quality": {"id": 19, "name": "Bluray-2160p"}, "title": "Bluray-2160p", "minSize": 50, "maxSize": None, "preferredSize": 1000},
                     {"id": 11, "quality": {"id": 18, "name": "WEBDL-2160p"}, "title": "WEBDL-2160p", "minSize": 34.5, "maxSize": None, "preferredSize": None}]
        self.naming = {"id": 1, "renameMovies": False, "movieFolderFormat": "{Movie Title} ({Release Year})", "standardMovieFormat": "x"}
        self.writes = []
        self.next = 100

    def install(self, router):
        def h(request):
            path = request.url.path.removeprefix("/api/v3")
            m = request.method
            body = json.loads(request.content) if request.content else None
            if m != "GET":
                self.writes.append((m, path, body))
            if path == "/system/status":
                return httpx.Response(200, json={"appName": "Radarr", "version": self.version})
            if path == "/customformat":
                if m == "POST":
                    self.next += 1
                    self.cfs.append({**body, "id": self.next})
                    return httpx.Response(201, json={**body, "id": self.next})
                return httpx.Response(200, json=self.cfs)
            if path.startswith("/customformat/"):
                cid = int(path.rsplit("/", 1)[1])
                if m == "DELETE":
                    self.cfs = [c for c in self.cfs if c["id"] != cid]
                    for p in self.profiles:
                        p["formatItems"] = [f for f in p["formatItems"] if f["format"] != cid]
                    return httpx.Response(200)
                self.cfs = [body if c["id"] == cid else c for c in self.cfs]
                return httpx.Response(202, json=body)
            if path == "/qualityprofile/schema":
                return httpx.Response(200, json=copy.deepcopy(self.schema))
            if path == "/qualityprofile":
                if m == "POST":
                    self.next += 1
                    self.profiles.append({**body, "id": self.next})
                    return httpx.Response(201, json={**body, "id": self.next})
                return httpx.Response(200, json=copy.deepcopy(self.profiles))
            if path.startswith("/qualityprofile/"):
                pid = int(path.rsplit("/", 1)[1])
                self.profiles = [body if p["id"] == pid else p for p in self.profiles]
                return httpx.Response(202, json=body)
            if path == "/qualitydefinition":
                return httpx.Response(200, json=copy.deepcopy(self.defs))
            if path == "/qualitydefinition/update":
                by = {d["id"]: d for d in body}
                self.defs = [by.get(d["id"], d) for d in self.defs]
                return httpx.Response(202, json=body)
            if path == "/config/naming":
                return httpx.Response(200, json=dict(self.naming))
            if path.startswith("/config/naming/"):
                self.naming = body
                return httpx.Response(202, json=body)
            if path == "/language":
                return httpx.Response(200, json=[{"id": -1, "name": "Any"}, {"id": -2, "name": "Original"}, {"id": 1, "name": "English"}])
            return httpx.Response(404)
        router.route(url__startswith=R).mock(side_effect=h)


@pytest.fixture
def guide_store(tmp_path, monkeypatch):
    s = GuideStore(tmp_path / "trash-guides")
    import app.routers.trash as rt
    import app.services.alerts  # noqa: F401
    import app.services.trash.runs as rr
    for mod in (rt, rr):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setattr("app.services.trash.guides.store", s)
    return s


def radarr(c, **kw):
    r = c.post("/api/integrations", json={"type": "radarr", "name": "Radarr 4K", "host": "10.0.0.30", "port": 7878,
                                          "credentials": {"api_key": "k"}, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def wait(c, jid, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = c.get(f"/api/trash/jobs/{jid}").json()
        if not j["active"]:
            return j
        time.sleep(0.05)
    raise AssertionError("run didn't finish")


# ---- guide store -----------------------------------------------------------------------------------------
@pytest.mark.anyio
async def test_guide_refresh_incremental_verified_and_keeps_last_good(tmp_path):
    s = GuideStore(tmp_path / "g")
    files = guide_files()
    with respx.mock(assert_all_called=False) as m:
        hits = mock_github(m, files)
        st = await s.refresh()
    assert st["available"] and st["files"] == len(files) - 1  # guide-only ignored
    assert "guide-only/readme.json" not in hits
    g = s.load()
    assert g.svc("radarr").profiles["p1"]["name"] == "UHD Bluray + WEB" and g.svc("radarr").conflicts == [{"cf4": "SDR", "cf5": "SDR (no WEBDL)"}]
    with respx.mock(assert_all_called=False) as m:   # same commit: nothing downloaded
        hits = mock_github(m, files)
        await s.refresh()
    assert hits == []
    files2 = dict(files)
    files2["radarr/cf/lq.json"] = json.dumps({"trash_id": "cf7", **CF["cf7"], "trash_scores": {"default": -9999}}).encode()
    with respx.mock(assert_all_called=False) as m:   # new commit: only the changed file
        hits = mock_github(m, files2, commit="b" * 40)
        await s.refresh()
    assert hits == ["radarr/cf/lq.json"] and s.load().svc("radarr").score("cf7", None) == -9999
    with respx.mock(assert_all_called=False) as m:   # corrupted download: refused, cache untouched
        mock_github(m, {**files2, "radarr/cf/br-disk.json": b'{"x":1}'}, commit="c" * 40, fail_raw="radarr/cf/br-disk.json")
        with pytest.raises(Exception, match="git hash"):
            await s.refresh()
    assert s.meta()["commit"] == "b" * 40 and "git hash" in s.status()["last_error"]
    assert s.load().svc("radarr").cfs["cf3"]["name"] == "BR-DISK"
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{GH}/repos/{REPO}/commits/master").mock(side_effect=httpx.ConnectError("offline"))
        with pytest.raises(Exception, match="Couldn't reach GitHub"):
            await s.refresh()
    assert s.status()["available"]


# ---- planner rules -----------------------------------------------------------------------------------------
def test_organize_matches_recyclarr_rules():
    src = engine._reverse(FakeRadarr().schema["items"])  # highest-first
    items, invalid = engine.organize(src, P1["items"] + [{"name": "Nope", "allowed": True}])
    assert invalid == ["Nope"]
    names = [(i.get("name") or i["quality"]["name"], i["allowed"]) for i in items]
    assert names == [("Bluray-2160p", True), ("WEB 2160p", True), ("Bluray-1080p", False), ("Unknown", False)]
    assert items[1]["id"] == 1001 and [x["quality"]["name"] for x in items[1]["items"]] == ["WEBRip-2160p", "WEBDL-2160p"]
    api = engine._reverse(items)  # lowest-first, recursively
    assert api[0]["quality"]["name"] == "Unknown" and [x["quality"]["name"] for x in api[2]["items"]] == ["WEBDL-2160p", "WEBRip-2160p"]
    # an existing group that loses members keeps the rest disabled; a single leftover is flattened
    src2 = [{"id": 1001, "name": "Old group", "allowed": True, "items": [q(17, "WEBRip-2160p"), q(7, "Bluray-1080p")]}, q(19, "Bluray-2160p")]
    items2, _ = engine.organize(src2, [{"name": "Bluray-2160p", "allowed": True}, {"name": "WEBRip-2160p", "allowed": True}])
    assert [(i.get("name") or i["quality"]["name"], i["allowed"]) for i in items2] == [("Bluray-2160p", True), ("WEBRip-2160p", True), ("Bluray-1080p", False)]
    assert engine.size_limits("radarr", (5, 20)) == (2000, 1999) and engine.size_limits("radarr", (5, 8)) == (400, 399)


# ---- API end to end ----------------------------------------------------------------------------------------
def test_builtin_trash_flow(authed, guide_store, monkeypatch):
    c = authed
    assert c.get("/api/trash/overview").json()["engine"] == "builtin"  # no Recyclarr integration → built-in
    assert c.post("/api/trash/sync", json={"preview": True}).status_code == 400  # nothing selected / no guide
    with respx.mock(assert_all_called=False) as m:
        mock_github(m, guide_files())
        r = c.post("/api/trash/guides/refresh")
    assert r.status_code == 200 and r.json()["counts"]["radarr"]["profiles"] == 1
    cat = c.get("/api/trash/catalog/radarr").json()
    p = cat["profiles"][0]
    assert p["name"] == "UHD Bluray + WEB" and p["group"] == "Standard" and p["quality_size"] == "movie"
    assert {g["name"]: g["default"] for g in p["groups"]} == {"[Optional] Golden Rule UHD": True, "[Required] Repack": True, "[HDR] SDR": False}
    assert set(cat["naming"]) == {"folder", "file"}
    rid = radarr(c)
    d = c.get(f"/api/trash/instances/{rid}/default-profile/p1").json()
    assert d["groups"] == {"g1": ["cf2"], "g2": []}
    bad = {"profiles": [{**d, "groups": {**d["groups"], "g3": ["cf4", "cf5"]}}]}
    r = c.put(f"/api/trash/instances/{rid}/selection", json=bad)
    assert r.status_code == 422 and "can't be used together" in r.json()["detail"]["message"]
    sel = {"profiles": [{**d, "scores": {"cf3": -5000}}], "quality_size": "movie",
           "naming": {"folder": "jellyfin-tmdb", "file": "standard"}, "delete_unused": True}
    assert c.put(f"/api/trash/instances/{rid}/selection", json=sel).status_code == 200
    ov = c.get("/api/trash/overview").json()
    assert ov["instances"][0]["selection"]["profiles"][0]["custom_formats"] == 5

    fake = FakeRadarr()
    with respx.mock(assert_all_called=False) as m:
        fake.install(m)
        r = c.post("/api/trash/sync", json={"preview": True})
        assert r.status_code == 200, r.text
        job = wait(c, r.json()["id"])
        assert job["status"] == "succeeded" and job["preview"] and job["instances"] == ["Radarr 4K"]
        res = c.get(f"/api/trash/jobs/{job['id']}/results").json()
    assert fake.writes == []  # preview writes nothing
    inst = res["instances"][0]
    secs = {s["key"]: s for s in inst["sections"]}
    cfs = {(ch["action"], ch["name"]) for ch in secs["customFormats"]["changes"]}
    assert cfs == {("create", "DV HDR10+"), ("create", "x265 (HD)"), ("create", "Repack/Proper"), ("update", "LQ")}
    assert secs["customFormats"]["unchanged"] == 1  # BR-DISK adopted by name
    prof = secs["qualityProfiles"]["changes"][0]
    assert prof["action"] == "create" and prof["name"] == "UHD Bluray + WEB"
    det = {x["field"]: x for x in prof["details"]}
    assert det["Score: BR-DISK"]["to"] == -5000 and det["Score: DV HDR10+"]["to"] == 1600 and det["Language"]["to"] == "Original"
    assert det["Qualities"]["to"] == "Bluray-2160p, WEB 2160p (WEBRip-2160p, WEBDL-2160p)"
    sizes = {ch["name"]: {x["field"]: x for x in ch["details"]} for ch in secs["qualitySizes"]["changes"]}
    assert sizes["Bluray-2160p"]["Minimum"]["to"] == 102 and sizes["Bluray-2160p"]["Preferred"]["to"] == "Unlimited"
    assert "WEBDL-2160p" not in sizes and secs["qualitySizes"]["unchanged"] == 1
    assert any("Nope-4320p" in o["message"] for o in secs["qualitySizes"]["outcomes"])
    nam = {x["field"]: x for x in secs["naming"]["changes"][0]["details"]}
    assert nam["Rename files"]["to"] == "Yes" and "tmdbid" in nam["Movie folder format"]["to"]

    # engine gate: real sync only from the selected engine
    c.put("/api/trash/engine", json={"engine": "recyclarr"})
    assert c.post("/api/trash/sync", json={"preview": False}).status_code == 409
    c.put("/api/trash/engine", json={"engine": "builtin"})

    with respx.mock(assert_all_called=False) as m:
        fake.install(m)
        r = c.post("/api/trash/sync", json={"preview": False, "preview_job": job["id"], "changes": res["total"]})
        job2 = wait(c, r.json()["id"])
    assert job2["status"] == "succeeded", c.get(f"/api/trash/jobs/{job2['id']}/results").json()
    made = next(p for p in fake.profiles if p["name"] == "UHD Bluray + WEB")
    scores = {f["name"]: f["score"] for f in made["formatItems"]}
    assert scores["BR-DISK"] == -5000 and scores["DV HDR10+"] == 1600 and scores["x265 (HD)"] == -10000 and scores["My own CF"] == 0
    assert made["cutoff"] == 19 and made["language"]["name"] == "Original"
    assert [i.get("name") or i["quality"]["name"] for i in made["items"]] == ["Unknown", "Bluray-1080p", "WEB 2160p", "Bluray-2160p"]
    assert next(d for d in fake.defs if d["id"] == 10)["minSize"] == 102 and fake.naming["renameMovies"] is True
    lq = next(x for x in fake.cfs if x["name"] == "LQ")
    assert lq["specifications"][0]["fields"] == [{"name": "value", "value": "YIFY"}]
    st = c.get(f"/api/trash/instances/{rid}/selection").json()["managed"]
    assert set(st["cfs"]) == {"cf1", "cf2", "cf3", "cf6", "cf7"} and st["profiles"]["p1"] == made["id"]

    # second preview: in sync
    with respx.mock(assert_all_called=False) as m:
        fake.install(m)
        j3 = wait(c, c.post("/api/trash/sync", json={"preview": True}).json()["id"])
        assert c.get(f"/api/trash/jobs/{j3['id']}/results").json()["total"] == 0

    # dropping the golden-rule group removes the CF ArrHub added (and only that one)
    sel2 = {**sel, "profiles": [{**sel["profiles"][0], "groups": {"g2": []}}]}
    c.put(f"/api/trash/instances/{rid}/selection", json=sel2)
    with respx.mock(assert_all_called=False) as m:
        fake.install(m)
        j4 = wait(c, c.post("/api/trash/sync", json={"preview": False}).json()["id"])
    assert j4["status"] == "succeeded"
    assert "x265 (HD)" not in {x["name"] for x in fake.cfs} and "My own CF" in {x["name"] for x in fake.cfs}

    # audit + history
    with SessionLocal() as db:
        acts = [a.action for a in db.query(AuditLog).order_by(AuditLog.id).all()]
    assert {"trash.guides_refresh", "trash.selection", "trash.engine", "trash.preview", "trash.sync"} <= set(acts)
    jobs = c.get("/api/trash/jobs").json()["items"]
    assert jobs[0]["id"] == j4["id"] and jobs[-1]["preview"]


def test_readonly_failures_alerts_schedule(authed, guide_store, monkeypatch):
    c = authed
    with respx.mock(assert_all_called=False) as m:
        mock_github(m, guide_files())
        c.post("/api/trash/guides/refresh")
    rid = radarr(c, options={"read_only": True})
    d = c.get(f"/api/trash/instances/{rid}/default-profile/p1").json()
    c.put(f"/api/trash/instances/{rid}/selection", json={"profiles": [d]})
    r = c.post("/api/trash/sync", json={"preview": False})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]["message"]
    # the preview behind a Sync confirmation has the sync's scope: read-only left out
    r = c.post("/api/trash/sync", json={"preview": True, "for_sync": True})
    assert r.status_code == 400 and "read-only" in r.json()["detail"]["message"]
    from app.db import Integration
    with SessionLocal() as db:
        row = db.get(Integration, rid)
        row.options = {}
        db.commit()
    # Radarr rejects the key → failed run → alert
    with respx.mock(assert_all_called=False) as m:
        m.route(url__startswith=R).respond(401)
        j = wait(c, c.post("/api/trash/sync", json={"preview": False}).json()["id"])
    assert j["status"] == "failed"
    res = c.get(f"/api/trash/jobs/{j['id']}/results").json()
    assert "API key rejected" in res["instances"][0]["failure_text"]
    from app.services.alerts import trash_candidates
    cand = trash_candidates()
    assert cand[0].fingerprint == f"trash-builtin:{j['id']}" and cand[0].severity == "error" and cand[0].link.endswith(j["id"])
    # Recyclarr route refuses real syncs while built-in is selected
    y = c.post("/api/integrations", json={"type": "recyclarr", "name": "Recyclarr", "host": "10.0.0.20", "port": 7982,
                                          "credentials": {"api_key": "k" * 32}}).json()["id"]
    assert c.get("/api/trash/overview").json()["engine"] == "builtin"  # pinned when the selection was saved
    assert c.post(f"/api/apps/{y}/sync", json={"preview": False}).status_code == 409
    # schedule: due today at 04:00 local → runs once, then next day
    from app.services.trash.runs import next_run, runner, tz
    c.put("/api/trash/schedule", json={"enabled": True, "time": "04:00"})
    assert c.put("/api/trash/schedule", json={"enabled": True, "time": "25:00"}).status_code == 422
    local_now = datetime.now(tz()).replace(hour=4, minute=5, second=0, microsecond=0)
    with SessionLocal() as db:
        due = next_run(db, local_now.astimezone(timezone.utc))
    assert due <= local_now.astimezone(timezone.utc)
    fake = FakeRadarr()
    import anyio

    async def tick():
        with respx.mock(assert_all_called=False) as m:
            m.get(f"{GH}/repos/{REPO}/commits/master").respond(500)   # guide refresh fails → cached copy used
            fake.install(m)
            rid_ = await runner.tick(local_now.astimezone(timezone.utc))
            while runner.busy:
                await anyio.sleep(0.02)
            return rid_

    run_id = c.portal.call(tick)
    assert run_id
    j = c.get(f"/api/trash/jobs/{run_id}").json()
    assert j["trigger"] == "scheduled" and j["status"] == "succeeded"
    with SessionLocal() as db:
        nxt = next_run(db, local_now.astimezone(timezone.utc))
    assert nxt - local_now.astimezone(timezone.utc) > timedelta(hours=23)
    assert c.portal.call(runner.tick, local_now.astimezone(timezone.utc)) is None  # not twice the same day
    assert all(x.fingerprint != f"trash-builtin:{run_id}" for x in trash_candidates())  # latest run succeeded
