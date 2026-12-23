"""Home's "Needs attention": everything wrong now, once, whether or not it raises an alert."""
import asyncio

from app.services import alerts as engine
from app.services.poller import poller
from test_alerts_home import add, reset_poller, snap

GB = 1024**3
OLD, NEW = "Indexers unavailable due to failures for more than 6 hours: ", "Indexers unavailable due to failures: "


def health(message, source="Check", type="warning", wiki_url="https://wiki.servarr.com/x"):  # noqa: A002
    return {"type": type, "source": source, "message": message, "wiki_url": wiki_url}


def apps(authed, **summaries):
    """Online apps with these summaries, by type. Returns their ids."""
    reset_poller()
    ids = {}
    for type_, s in summaries.items():
        creds = {"token_id": "a@b!c", "token_secret": "s"} if type_ == "proxmox" else {} if type_ == "qbittorrent" else {"api_key": "k"}
        ids[type_] = i = add(authed, type=type_, name=type_.title(), credentials=creds)
        poller.cache[i], poller.summaries[i] = snap(i), s
    return ids


def rules(authed, **change):
    r = authed.put("/api/notifications/rules", json={"rules": change})
    assert r.status_code == 200, r.text


def run():
    asyncio.run(engine.run_alerts())


def home(authed):
    return authed.get("/api/home").json()


def titles(authed):
    return [i["title"] for i in home(authed)["attention"]]


def test_a_problem_whose_alert_rule_is_off_is_still_shown(authed):
    ids = apps(authed, sonarr={"health": [health("Metadata is going away")]}, proxmox={"storage": [{"id": "usb", "total": 1000 * GB, "used": 977 * GB, "used_pct": 97.7}]})
    rules(authed, app_health={"enabled": False}, disk_full={"enabled": False})
    run()
    assert authed.get("/api/alerts").json() == []
    d = home(authed)
    assert d["strip"]["health"] | {"online": 0} == {"online": 0, "total": 2, "warnings": 2, "rules_off": 2, "checking": 0}
    disk, sonarr = d["attention"]
    assert disk["title"] == "Storage usb is 98% full" and disk["detail"] == "23 GB free" and disk["action"] == {"label": "Open Proxmox", "href": f"/app/{ids['proxmox']}"}
    assert sonarr["title"] == "Metadata is going away" and sonarr["detail"] == "" and sonarr["unalerted"] is True
    assert sonarr["apps"] == [{"id": ids["sonarr"], "name": "Sonarr", "type": "sonarr"}]
    assert sonarr["action"] == {"label": "How to fix", "href": "https://wiki.servarr.com/x"}
    assert authed.get("/api/alerts/count").json() == {"count": 0, "apps": {str(ids["sonarr"]): 1, str(ids["proxmox"]): 1}}
    # and it can be switched off, for people who turned a rule off because they don't want to know
    authed.put("/api/prefs/home_settings", json={"show_unalerted": False})
    d = home(authed)
    assert d["attention"] == [] and d["strip"]["health"]["warnings"] == 0 and d["strip"]["health"]["rules_off"] == 2
    assert authed.get("/api/alerts/count").json()["apps"] == {}


def test_failing_indexers_are_listed_once_for_every_app(authed):
    ids = apps(authed, sonarr={"health": [health(OLD + "Alpha (Prowlarr), Beta (Prowlarr)")]}, radarr={"health": [health(OLD + "Alpha (Prowlarr), Beta (Prowlarr)"), health(NEW + "Gamma (Prowlarr)")]},
               prowlarr={"failing": [{"name": "Alpha", "disabled_till": "2026-01-01T10:00:00Z"}], "health": [health(OLD + "Alpha, Beta")]})
    run()
    (one,) = home(authed)["attention"]
    assert one["title"] == "3 indexers are failing" and one["detail"] == "Alpha, Beta and Gamma"
    assert [a["type"] for a in one["apps"]] == ["prowlarr", "sonarr", "radarr"] and one["action"] == {"label": "Open indexers", "href": f"/app/{ids['prowlarr']}/indexers"}
    assert authed.get("/api/alerts/count").json()["apps"] == {str(i): 1 for i in ids.values()}


def test_an_acknowledged_indexer_stays_quiet_in_every_app(authed):
    apps(authed, sonarr={"health": [health(OLD + "Alpha (Prowlarr)")]}, prowlarr={"failing": [{"name": "Alpha"}], "health": [health(OLD + "Alpha"), health(NEW + "Beta")]})
    rules(authed, app_health={"enabled": False})
    run()
    (alert,) = authed.get("/api/alerts").json()
    assert titles(authed) == ["2 indexers are failing"]
    authed.post(f"/api/alerts/{alert['id']}/ack")
    assert titles(authed) == ["Indexer Beta is failing"]
    authed.post(f"/api/alerts/{alert['id']}/unack")
    authed.post(f"/api/alerts/{alert['id']}/snooze", json={"minutes": 60})
    assert titles(authed) == ["Indexer Beta is failing"]


def test_the_same_message_or_disk_in_two_apps_is_one_problem(authed):
    def arr(path, free):
        return {"health": [health("Download client is unavailable")], "storage": [{"path": path, "free": free, "total": 1000 * GB}]}
    apps(authed, sonarr=arr("/tv", 50 * GB), radarr=arr("/movies", 50 * GB + 5), proxmox={"storage": [
        {"id": "a", "total": 500 * GB, "used": 450 * GB, "used_pct": 90.0}, {"id": "b", "total": 500 * GB, "used": 451 * GB, "used_pct": 90.2}]})
    run()
    got = home(authed)["attention"]
    assert [i["title"] for i in got] == ["The disk with /tv and /movies is 95% full", "Storage b is 90% full", "Storage a is 90% full", "Download client is unavailable"]  # fullest first
    assert [len(i["apps"]) for i in got] == [2, 1, 1, 2]


def test_two_apps_with_their_own_stuck_downloads_stay_apart(authed):
    q = {"queue": {"attention": 1, "attention_items": [{"title": "X"}]}}
    ids = apps(authed, sonarr=q, radarr=q)
    run()
    got = home(authed)["attention"]
    assert [(i["title"], i["detail"], i["apps"][0]["name"]) for i in got] == [("1 download needs attention", "X", "Sonarr"), ("1 download needs attention", "X", "Radarr")]
    assert got[0]["action"] == {"label": "Open queue", "href": f"/app/{ids['sonarr']}/queue"}


def test_worst_first_and_an_offline_app_explains_what_it_blocks(authed):
    ids = apps(authed, sonarr={"health": [health("Lists are unavailable", type="error")], "storage": [{"path": "/tv", "free": 1, "total": 100}]}, radarr={}, prowlarr={})
    poller.cache[ids["prowlarr"]] = snap(ids["prowlarr"], "offline", message="refused", error_kind="unreachable")
    run()
    got = home(authed)["attention"]
    assert [i["title"] for i in got] == ["Prowlarr is unreachable", "Lists are unavailable", "Can't search: Prowlarr is offline", "/tv is 99% full"]
    assert got[0]["action"] == {"label": "Check connection", "href": f"/settings/integrations?edit={ids['prowlarr']}"}
    assert [a["name"] for a in got[2]["apps"]] == ["Sonarr", "Radarr"] and got[2]["action"] == {"label": "Open Prowlarr", "href": f"/app/{ids['prowlarr']}"}


def test_what_is_not_a_problem_is_left_out(authed):
    apps(authed, prowlarr={"health": [health("New update is available: v3", source="UpdateCheck")]}, seerr={"pending": 2}, bazarr={"missing_movies": 3})
    run()
    d = home(authed)
    assert d["attention"] == [] and d["strip"]["health"]["warnings"] == 0
    assert len(authed.get("/api/alerts").json()) == 3  # they are still on the Notifications page


def test_a_rule_that_waits_holds_it_back_here_too(authed):
    apps(authed, sonarr={"health": [health("Blip")]})
    engine._since.clear()
    rules(authed, app_health={"duration": 30})
    run()
    assert titles(authed) == []


def test_what_is_not_checked_yet_keeps_its_open_alert(authed):
    ids = apps(authed, sonarr={"health": [health("Still here")]})
    run()
    reset_poller()  # as after a restart
    d = home(authed)
    assert [i["title"] for i in d["attention"]] == ["Sonarr: Still here"] and d["strip"]["health"]["checking"] == 1
    authed.delete(f"/api/integrations/{ids['sonarr']}")
    assert titles(authed) == []
