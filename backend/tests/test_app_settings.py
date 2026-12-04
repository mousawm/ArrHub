"""Settings of the apps that aren't Servarr apps: qBittorrent, SABnzbd, Bazarr, Jellyfin, Plex, Seerr and Lingarr."""
import json
from urllib.parse import parse_qs, urlparse

import respx

from test_arr_settings import audits

KEEP = "__arrhub_unchanged__"


def add(c, type_, port, creds, **kw):
    r = c.post("/api/integrations", json={"type": type_, "name": type_.capitalize(), "host": "10.0.0.9", "port": port, "credentials": creds, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def fields(d):
    return {f["key"]: f for f in d["fields"]}


def test_every_app_with_settings_publishes_its_menu(authed):
    c = authed
    q = add(c, "qbittorrent", 8080, {"username": "a", "password": "b"})
    d = c.get(f"/api/apps/{q}/settings/sections").json()
    assert [s["id"] for s in d["sections"]] == ["downloads", "connection", "speed", "bittorrent", "rss", "webui", "advanced", "categories", "tags"]
    assert d["sections"][0]["blocks"][0] == {"t": "config", "area": "downloads", "title": "Downloads", "intro": d["sections"][0]["blocks"][0]["intro"]}
    s = add(c, "sonarr", 8989, {"api_key": "k"})
    assert c.get(f"/api/apps/{s}/settings/sections").json()["sections"] is None  # Servarr apps use the built-in menu
    p = add(c, "proxmox", 8006, {"token_id": "a@pam!x", "token_secret": "y"})
    assert c.get(f"/api/apps/{p}/settings/sections").status_code == 404


def test_qbittorrent_options_categories_and_tags(authed):
    c = authed
    q = add(c, "qbittorrent", 8080, {"username": "admin", "password": "pw"})
    base = "http://10.0.0.9:8080/api/v2"
    prefs = {"save_path": "/downloads", "dl_limit": 0, "max_ratio": 1.0, "max_ratio_enabled": False, "max_ratio_act": 0, "proxy_type": "None",
             "proxy_password": "secret!", "web_ui_username": "admin", "web_ui_port": 8080, "scan_dirs": {}, "banned_IPs": "1.2.3.4\n5.6.7.8",
             "some_new_option": 5, "listen_port": 6881}
    with respx.mock(assert_all_called=False) as m:
        m.post(f"{base}/auth/login").respond(text="Ok.")
        m.get(f"{base}/app/preferences").respond(json=prefs)
        setp = m.post(f"{base}/app/setPreferences").respond(200)
        d = c.get(f"/api/apps/{q}/settings/config/connection").json()
        assert "secret!" not in json.dumps(d)
        f = fields(d)
        assert f["proxy_password"]["type"] == "secret" and f["proxy_type"]["options"][0]["value"] == "None" and f["listen_port"]["group"] == "Listening port"
        adv = fields(c.get(f"/api/apps/{q}/settings/config/advanced").json())
        assert "some_new_option" in adv and "save_path" not in adv and "scan_dirs" not in adv
        assert "web_ui_username" not in fields(c.get(f"/api/apps/{q}/settings/config/webui").json())  # ArrHub logs in with it
        dl = fields(c.get(f"/api/apps/{q}/settings/config/bittorrent").json())
        assert dl["max_ratio"]["type"] == "float" and dl["max_ratio_act"]["type"] == "select"
        r = c.put(f"/api/apps/{q}/settings/config/bittorrent", json={"changes": {"max_ratio": 2, "max_ratio_enabled": True}})
        assert r.status_code == 200, r.text
        sent = json.loads(parse_qs(setp.calls.last.request.content.decode())["json"][0])
        assert sent == {"max_ratio": 2.0, "max_ratio_enabled": True}
        assert c.put(f"/api/apps/{q}/settings/config/webui", json={"changes": {"web_ui_username": "x"}}).status_code == 400
        assert c.put(f"/api/apps/{q}/settings/config/bittorrent", json={"changes": {"max_ratio_act": 9}}).status_code == 400

        m.get(f"{base}/torrents/categories").respond(json={"tv/anime": {"name": "tv/anime", "savePath": "/data/anime"}, "radarr": {"name": "radarr", "savePath": ""}})
        create = m.post(f"{base}/torrents/createCategory").respond(200)
        edit = m.post(f"{base}/torrents/editCategory").respond(200)
        rm = m.post(f"{base}/torrents/removeCategories").respond(200)
        d = c.get(f"/api/apps/{q}/settings/resources/categories").json()
        assert [i["id"] for i in d["items"]] == ["radarr", "tv/anime"] and d["items"][0]["subtitle"] == "Default save path"
        assert c.post(f"/api/apps/{q}/settings/resources/categories", json={"values": {"name": "sonarr", "savePath": "/data/tv"}}).status_code == 200
        assert parse_qs(create.calls.last.request.content.decode()) == {"category": ["sonarr"], "savePath": ["/data/tv"]}
        r = c.put(f"/api/apps/{q}/settings/resources/categories/tv/anime", json={"values": {"savePath": "/data/anime2"}})
        assert r.status_code == 200, r.text
        assert parse_qs(edit.calls.last.request.content.decode()) == {"category": ["tv/anime"], "savePath": ["/data/anime2"]}
        assert c.put(f"/api/apps/{q}/settings/resources/categories/radarr", json={"values": {"name": "movies"}}).status_code == 400  # names are fixed
        assert c.delete(f"/api/apps/{q}/settings/resources/categories/radarr").status_code == 200
        assert parse_qs(rm.calls.last.request.content.decode()) == {"categories": ["radarr"]}

        m.get(f"{base}/torrents/tags").respond(json=["keep", "old"])
        tag = m.post(f"{base}/torrents/createTags").respond(200)
        d = c.get(f"/api/apps/{q}/settings/resources/tags").json()
        assert d["can_edit"] is False and len(d["items"]) == 2
        assert c.post(f"/api/apps/{q}/settings/resources/tags", json={"values": {"name": "a,b"}}).status_code == 400
        assert c.post(f"/api/apps/{q}/settings/resources/tags", json={"values": {"name": "new"}}).status_code == 200
        assert parse_qs(tag.calls.last.request.content.decode()) == {"tags": ["new"]}
    assert {a["action"] for a in audits(c, "settings.")} >= {"settings.bittorrent", "settings.categories_add", "settings.categories_edit",
                                                           "settings.categories_delete", "settings.tags_add"}


SAB_CFG = {"config": {
    "misc": {"host": "0.0.0.0", "port": 8080, "api_key": "THE-KEY", "nzb_key": "NZB-KEY", "password": "**********", "username": "admin",
             "download_dir": "/incomplete", "pre_check": 0, "direct_unpack": 1, "no_dupes": 2, "cleanup_list": ["nfo", "sfv"], "schedlines": ["1 30 1 1234567 pause"],
             "some_special": "x", "email_pwd": "", "email_endjob": 0},
    "logging": {"log_level": 1},
    "pushover": {"pushover_enable": 0, "pushover_token": "tok", "pushover_prio_startup": -3},
    "servers": [{"name": "news.example.com", "displayname": "Example", "host": "news.example.com", "port": 563, "ssl": 1, "username": "u",
                 "password": "**********", "connections": 20, "priority": 0, "enable": 1, "optional": 0, "required": 0, "retention": 0, "timeout": 60, "ssl_verify": 2}],
    "categories": [{"name": "*", "order": 0, "pp": "3", "script": "None", "dir": "", "newzbin": "", "priority": 0},
                   {"name": "tv", "order": 1, "pp": "", "script": "Default", "dir": "tv", "newzbin": "", "priority": -100}],
    "rss": [],
}}


def test_sabnzbd_config_servers_and_categories(authed):
    c = authed
    s = add(c, "sabnzbd", 8085, {"api_key": "k"})
    url = "http://10.0.0.9:8085/api"
    calls = []

    def api(request):
        q = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        calls.append(q)
        if q["mode"] == "get_config":
            return respx.MockResponse(200, json=SAB_CFG)
        return respx.MockResponse(200, json={"status": True})

    with respx.mock(assert_all_called=False) as m:
        m.get(url).mock(side_effect=api)
        d = c.get(f"/api/apps/{s}/settings/config/general").json()
        assert "THE-KEY" not in json.dumps(d) and "NZB-KEY" not in json.dumps(d)
        f = fields(d)
        assert f["port"]["risky"] and f["port"]["restart"] and f["password"]["value"] == KEEP
        sw = fields(c.get(f"/api/apps/{s}/settings/config/switches").json())
        assert sw["pre_check"]["type"] == "bool" and sw["pre_check"]["value"] is False and sw["no_dupes"]["type"] == "select"
        sp = fields(c.get(f"/api/apps/{s}/settings/config/special").json())
        assert "some_special" in sp and "logging.log_level" in sp and "host" not in sp and "api_key" not in sp
        nt = fields(c.get(f"/api/apps/{s}/settings/config/notifications").json())
        assert nt["pushover.pushover_enable"]["type"] == "bool" and nt["pushover.pushover_enable"]["group"] == "Pushover"
        assert nt["pushover.pushover_token"]["type"] == "secret" and nt["pushover.pushover_prio_startup"]["type"] == "int"
        calls.clear()
        r = c.put(f"/api/apps/{s}/settings/config/switches", json={"changes": {"pre_check": True, "cleanup_list": ["nfo"]}})
        assert r.status_code == 200, r.text
        sets = [x for x in calls if x["mode"] == "set_config"]
        assert {(x["section"], x["keyword"], x["value"]) for x in sets} == {("misc", "pre_check", "1"), ("misc", "cleanup_list", "nfo")}
        calls.clear()
        c.put(f"/api/apps/{s}/settings/config/notifications", json={"changes": {"pushover.pushover_enable": True}})
        assert [(x["section"], x["keyword"], x["value"]) for x in calls if x["mode"] == "set_config"] == [("pushover", "pushover_enable", "1")]

        d = c.get(f"/api/apps/{s}/settings/resources/servers").json()
        it = d["items"][0]
        assert it["values"]["password"] == KEEP and it["values"]["ssl"] is True and "20 connections" in it["subtitle"]
        calls.clear()
        r = c.put(f"/api/apps/{s}/settings/resources/servers/news.example.com", json={"values": {"connections": 30, "password": KEEP}})
        assert r.status_code == 200, r.text
        (sc,) = [x for x in calls if x["mode"] == "set_config"]
        assert sc["section"] == "servers" and sc["keyword"] == "news.example.com" and sc["connections"] == "30" and "password" not in sc
        calls.clear()
        r = c.post(f"/api/apps/{s}/settings/resources/servers", json={"values": {"host": "eu.news.net", "password": "pw", "ssl": True}})
        assert r.status_code == 200, r.text
        (sc,) = [x for x in calls if x["mode"] == "set_config"]
        assert sc["name"] == "eu.news.net" and sc["ssl"] == "1" and sc["password"] == "pw" and sc["port"] == "563"
        cats = c.get(f"/api/apps/{s}/settings/resources/categories").json()["items"]
        assert cats[0]["protected"] and cats[0]["title"] == "Default (*)"
        assert c.delete(f"/api/apps/{s}/settings/resources/categories/*").status_code == 400
        calls.clear()
        assert c.delete(f"/api/apps/{s}/settings/resources/categories/tv").status_code == 200
        assert [x for x in calls if x["mode"] == "del_config"] == [{"mode": "del_config", "output": "json", "apikey": "k", "section": "categories", "keyword": "tv"}]
        calls.clear()
        assert c.post(f"/api/apps/{s}/settings/restart").status_code == 200
        assert calls[-1]["mode"] == "restart"


BAZARR = {"general": {"ip": "0.0.0.0", "port": 6767, "base_url": "", "debug": False, "enabled_providers": ["opensubtitlescom"], "serie_default_profile": None,
                      "serie_default_enabled": False, "path_mappings": [["/tv", "/data/tv"]], "subfolder": "current", "theme": "auto", "upgrade_subs": True,
                      "anti_captcha_provider": None},
          "auth": {"type": None, "apikey": "THE-KEY", "username": "", "password": ""},
          "sonarr": {"ip": "sonarr", "port": 8989, "apikey": "sonarr-key", "ssl": False, "series_sync": 60, "excluded_tags": ["anime"]},
          "opensubtitlescom": {"username": "me", "password": "pw", "use_hash": True}, "addic7ed": {"username": "", "password": ""},
          "proxy": {"type": None, "url": "", "port": "", "username": "", "password": "", "exclude": ["localhost"]}}


def test_bazarr_settings_are_sent_as_bazarr_form_fields(authed):
    c = authed
    b = add(c, "bazarr", 6767, {"api_key": "k"})
    url = "http://10.0.0.9:6767/api"
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{url}/system/settings").respond(json=BAZARR)
        m.get(f"{url}/system/languages").respond(json=[{"code2": "en", "name": "English", "enabled": True}, {"code2": "ar", "name": "Arabic", "enabled": False}])
        m.get(f"{url}/system/languages/profiles").respond(json=[{"profileId": 1, "name": "English", "items": [{"language": "en", "forced": "False", "hi": "False"}]}])
        post = m.post(f"{url}/system/settings").respond(204)
        g = c.get(f"/api/apps/{b}/settings/config/general").json()
        assert "THE-KEY" not in json.dumps(g)
        f = fields(g)
        assert f["auth.type"]["value"] == "" and f["auth.type"]["type"] == "select" and f["general.port"]["restart"]
        pr = fields(c.get(f"/api/apps/{b}/settings/config/providers").json())
        assert "opensubtitlescom.username" in pr and "addic7ed.username" not in pr  # only enabled providers' credentials
        assert pr["opensubtitlescom.password"]["type"] == "secret" and pr["opensubtitlescom.username"]["group"] == "Opensubtitlescom"
        assert {o["value"] for o in pr["general.enabled_providers"]["options"]} == {"addic7ed", "opensubtitlescom"}
        so = fields(c.get(f"/api/apps/{b}/settings/config/sonarr").json())
        assert so["general.path_mappings"]["value"] == ["/tv,/data/tv"] and so["sonarr.apikey"]["value"] == KEEP
        la = fields(c.get(f"/api/apps/{b}/settings/config/languages").json())
        assert la["languages.enabled"]["value"] == ["en"] and la["general.serie_default_profile"]["options"][1] == {"value": 1, "label": "English"}
        r = c.put(f"/api/apps/{b}/settings/config/general", json={"changes": {"general.debug": True, "proxy.exclude": ["localhost", "10.0.0.0/8"], "auth.type": "form"}})
        assert r.status_code == 200 and r.json()["restart"] is False
        sent = parse_qs(post.calls.last.request.content.decode(), keep_blank_values=True)
        assert sent == {"settings-general-debug": ["true"], "settings-proxy-exclude": ["localhost", "10.0.0.0/8"], "settings-auth-type": ["form"]}
        c.put(f"/api/apps/{b}/settings/config/languages", json={"changes": {"languages.enabled": ["en", "ar"], "general.serie_default_profile": 1}})
        sent = parse_qs(post.calls.last.request.content.decode(), keep_blank_values=True)
        assert sent == {"languages-enabled": ["en", "ar"], "settings-general-serie_default_profile": ["1"]}
        c.put(f"/api/apps/{b}/settings/config/sonarr", json={"changes": {"general.path_mappings": ["/tv,/mnt/tv"], "sonarr.excluded_tags": []}})
        sent = parse_qs(post.calls.last.request.content.decode(), keep_blank_values=True)
        assert sent == {"settings-general-path_mappings": ["/tv,/mnt/tv"], "settings-sonarr-excluded_tags": [""]}

        m.get(f"{url}/system/notifications").respond(json=[{"name": "Discord", "enabled": False, "url": "discord://secret"}])
        d = c.get(f"/api/apps/{b}/settings/resources/notifications").json()
        assert "discord://secret" not in json.dumps(d) and d["can_create"] is False
        c.put(f"/api/apps/{b}/settings/resources/notifications/Discord", json={"values": {"enabled": True, "url": KEEP}})
        sent = parse_qs(post.calls.last.request.content.decode())
        assert json.loads(sent["notifications-providers"][0]) == {"name": "Discord", "enabled": True, "url": "discord://secret"}


def test_jellyfin_documents_and_users(authed):
    c = authed
    j = add(c, "jellyfin", 8096, {"api_key": "k"})
    url = "http://10.0.0.9:8096"
    server = {"ServerName": "Home", "UICulture": "en-US", "EnableFolderView": False, "MinResumePct": 5, "IsStartupWizardCompleted": True,
              "TrickplayOptions": {"EnableHwAcceleration": False, "Interval": 10000}, "CorsHosts": ["*"], "EncoderAppPath": "/usr/bin/ffmpeg",
              "MetadataOptions": [{"ItemType": "Book"}], "ActivityLogRetentionDays": 30, "NewThing": True}
    users = [{"Id": "u1", "Name": "admin", "HasPassword": True, "Policy": {"IsAdministrator": True, "IsDisabled": False, "EnableRemoteAccess": True,
                                                                           "SyncPlayAccess": "CreateAndJoinGroups", "AuthenticationProviderId": "x"}},
             {"Id": "u2", "Name": "kid", "HasPassword": False, "Policy": {"IsAdministrator": False, "IsDisabled": False, "EnableRemoteAccess": True}}]
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{url}/System/Configuration").respond(json=server)
        post = m.post(f"{url}/System/Configuration").respond(204)
        m.get(f"{url}/System/Configuration/network").respond(json={"InternalHttpPort": 8096, "BaseUrl": "", "CertificatePassword": "p", "KnownProxies": []})
        g = fields(c.get(f"/api/apps/{j}/settings/config/general").json())
        assert "ServerName" in g and "NewThing" in g and "EnableFolderView" not in g and "MinResumePct" not in g
        assert not {"IsStartupWizardCompleted", "EncoderAppPath", "CorsHosts", "MetadataOptions"} & set(g)
        pb = fields(c.get(f"/api/apps/{j}/settings/config/playback").json())
        assert pb["TrickplayOptions.Interval"]["group"] == "Trickplay"
        r = c.put(f"/api/apps/{j}/settings/config/playback", json={"changes": {"TrickplayOptions.Interval": 5000, "MinResumePct": 3}})
        assert r.status_code == 200, r.text
        doc = json.loads(post.calls.last.request.content)
        assert doc["TrickplayOptions"] == {"EnableHwAcceleration": False, "Interval": 5000} and doc["MinResumePct"] == 3 and doc["ServerName"] == "Home"
        assert doc["MetadataOptions"] == [{"ItemType": "Book"}]  # untouched parts of the document go back as they were
        net = fields(c.get(f"/api/apps/{j}/settings/config/network").json())
        assert net["CertificatePassword"]["type"] == "secret" and net["InternalHttpPort"]["risky"] and net["KnownProxies"]["type"] == "list"
        assert c.put(f"/api/apps/{j}/settings/config/general", json={"changes": {"EncoderAppPath": "/tmp/x"}}).status_code == 400

        m.get(f"{url}/Users").respond(json=users)
        m.get(f"{url}/Users/u2").respond(json=users[1])
        pol = m.post(f"{url}/Users/u2/Policy").respond(204)
        pw = m.post(f"{url}/Users/u2/Password").respond(204)
        d = c.get(f"/api/apps/{j}/settings/resources/users").json()
        admin, kid = d["items"]
        assert admin["protected"] and not kid["protected"] and admin["values"]["Password"] == KEEP and kid["values"]["Password"] == ""
        assert "AuthenticationProviderId" not in admin["values"]
        assert c.put(f"/api/apps/{j}/settings/resources/users/u1", json={"values": {"IsAdministrator": False}}).status_code == 400  # the last admin
        assert c.delete(f"/api/apps/{j}/settings/resources/users/u1").status_code == 400
        r = c.put(f"/api/apps/{j}/settings/resources/users/u2", json={"values": {"EnableRemoteAccess": False, "Password": "new-pw"}})
        assert r.status_code == 200, r.text
        assert json.loads(pol.calls.last.request.content) == {"IsAdministrator": False, "IsDisabled": False, "EnableRemoteAccess": False}
        assert json.loads(pw.calls.last.request.content) == {"NewPw": "new-pw", "ResetPassword": False}
        restart = m.post(f"{url}/System/Restart").respond(204)
        assert c.post(f"/api/apps/{j}/settings/restart").status_code == 200 and restart.called


def test_plex_preferences_follow_plex_own_descriptions(authed):
    c = authed
    p = add(c, "plex", 32400, {"token": "t"})
    url = "http://10.0.0.9:32400"
    prefs = {"MediaContainer": {"Setting": [
        {"id": "FriendlyName", "label": "Friendly name", "summary": "<b>Name</b> of the server", "type": "text", "value": "Home", "hidden": False, "advanced": False, "group": "general"},
        {"id": "secureConnections", "label": "Secure connections", "type": "int", "value": 1, "enumValues": "0:Required|1:Preferred|2:Disabled",
         "hidden": False, "advanced": False, "group": "network"},
        {"id": "PlexOnlineToken", "label": "", "type": "text", "value": "TOKEN", "hidden": False, "advanced": False, "group": "general"},
        {"id": "LogVerbose", "label": "Verbose logging", "type": "bool", "value": False, "hidden": False, "advanced": True, "group": "general"},
        {"id": "Hidden1", "label": "x", "type": "bool", "value": False, "hidden": True, "advanced": False, "group": "general"},
    ]}}
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{url}/:/prefs").respond(json=prefs)
        put = m.put(url__startswith=f"{url}/:/prefs").respond(200)
        g = c.get(f"/api/apps/{p}/settings/config/general").json()
        assert "TOKEN" not in json.dumps(g)
        f = fields(g)
        assert set(f) == {"FriendlyName", "LogVerbose"} and f["FriendlyName"]["help"] == "Name of the server" and f["LogVerbose"]["group"] == "Advanced"
        n = fields(c.get(f"/api/apps/{p}/settings/config/network").json())
        assert n["secureConnections"]["risky"] and n["secureConnections"]["options"][0] == {"value": 0, "label": "Required"}
        r = c.put(f"/api/apps/{p}/settings/config/general", json={"changes": {"LogVerbose": True, "FriendlyName": "Den"}})
        assert r.status_code == 200, r.text
        assert parse_qs(urlparse(str(put.calls.last.request.url)).query) == {"LogVerbose": ["1"], "FriendlyName": ["Den"]}
        assert c.put(f"/api/apps/{p}/settings/config/network", json={"changes": {"secureConnections": 7}}).status_code == 400
        assert c.put(f"/api/apps/{p}/settings/config/general", json={"changes": {"PlexOnlineToken": "x"}}).status_code == 400
        assert c.post(f"/api/apps/{p}/settings/restart").status_code == 400  # Plex has no restart API


def test_seerr_general_notifications_and_servers(authed):
    c = authed
    s = add(c, "seerr", 5055, {"api_key": "k"})
    url = "http://10.0.0.9:5055/api/v1/settings"
    main = {"apiKey": "THE-KEY", "applicationTitle": "Seerr", "applicationUrl": "", "csrfProtection": False, "localLogin": True,
            "defaultPermissions": 32, "defaultQuotas": {"movie": {"quotaLimit": 0, "quotaDays": 7}, "tv": {}}, "hideAvailable": False, "locale": "en"}
    radarr = [{"id": 0, "name": "Radarr", "hostname": "radarr", "port": 7878, "apiKey": "radarr-key", "useSsl": False, "baseUrl": "",
               "activeProfileId": 1, "activeProfileName": "Any", "activeDirectory": "/movies", "is4k": False, "isDefault": True,
               "minimumAvailability": "released", "tags": [], "syncEnabled": False, "preventSearch": False}]
    with respx.mock(assert_all_called=False) as m:
        m.get(f"{url}/main").respond(json=main)
        post = m.post(f"{url}/main").respond(200, json=main)
        g = c.get(f"/api/apps/{s}/settings/config/main").json()
        assert "THE-KEY" not in json.dumps(g)
        assert "localLogin" not in fields(g) and fields(g)["csrfProtection"]["risky"]
        u = fields(c.get(f"/api/apps/{s}/settings/config/users").json())
        assert u["defaultPermissions"]["type"] == "flags" and u["defaultQuotas.movie.quotaDays"]["value"] == 7
        assert c.put(f"/api/apps/{s}/settings/config/users", json={"changes": {"defaultPermissions": 2}}).status_code == 400  # ADMIN is never offered
        r = c.put(f"/api/apps/{s}/settings/config/users", json={"changes": {"defaultPermissions": 32 | 128, "defaultQuotas.movie.quotaLimit": 5}})
        assert r.status_code == 200, r.text
        doc = json.loads(post.calls.last.request.content)
        assert doc["defaultPermissions"] == 160 and doc["defaultQuotas"]["movie"] == {"quotaLimit": 5, "quotaDays": 7} and "apiKey" not in doc

        for a in ("email", "slack", "telegram", "pushbullet", "pushover", "gotify", "ntfy", "lunasea", "webhook", "webpush"):
            m.get(f"{url}/notifications/{a}").respond(404)
        m.get(f"{url}/notifications/discord").respond(json={"enabled": False, "types": 0, "options": {"webhookUrl": "https://discord/x", "botUsername": ""}})
        disc = m.post(f"{url}/notifications/discord").respond(200, json={})
        n = fields(c.get(f"/api/apps/{s}/settings/config/notifications").json())
        assert set(n) == {"discord.enabled", "discord.notifyTypes", "discord.options.webhookUrl", "discord.options.botUsername"}
        assert n["discord.options.webhookUrl"]["type"] == "secret" and n["discord.notifyTypes"]["type"] == "flags"
        c.put(f"/api/apps/{s}/settings/config/notifications", json={"changes": {"discord.enabled": True, "discord.notifyTypes": 8 | 4}})
        assert json.loads(disc.calls.last.request.content) == {"enabled": True, "types": 12, "options": {"webhookUrl": "https://discord/x", "botUsername": ""}}

        m.get(f"{url}/radarr").respond(json=radarr)
        m.post(f"{url}/radarr/test").respond(json={"profiles": [{"id": 1, "name": "Any"}, {"id": 4, "name": "HD-1080p"}], "rootFolders": [{"id": 1, "path": "/movies"}]})
        put = m.put(f"{url}/radarr/0").respond(200, json={})
        d = c.get(f"/api/apps/{s}/settings/resources/radarr").json()
        it = d["items"][0]
        assert it["values"]["apiKey"] == KEEP and it["options"]["activeProfileId"][1] == {"value": 4, "label": "HD-1080p"}
        assert c.put(f"/api/apps/{s}/settings/resources/radarr/0", json={"values": {"activeProfileId": 9}}).status_code == 400
        r = c.put(f"/api/apps/{s}/settings/resources/radarr/0", json={"values": {"activeProfileId": 4, "apiKey": KEEP}})
        assert r.status_code == 200, r.text
        sent = json.loads(put.calls.last.request.content)
        assert sent["activeProfileId"] == 4 and sent["activeProfileName"] == "HD-1080p" and sent["apiKey"] == "radarr-key" and "id" not in sent


def test_lingarr_settings_are_strings_in_lingarr(authed):
    c = authed
    lg = add(c, "lingarr", 9876, {"api_key": "k"})
    url = "http://10.0.0.9:9876/api"
    stored = {"service_type": "openai", "openai_api_key": "sk-secret", "openai_model": "gpt-4o-mini",
              "source_languages": json.dumps([{"name": "English", "code": "en"}]), "target_languages": json.dumps([{"name": "Arabic", "code": "ar"}])}
    with respx.mock(assert_all_called=False) as m:
        m.post(f"{url}/Setting/multiple/get").respond(json=stored)
        m.get(f"{url}/Translate/languages").respond(json=[{"name": "English", "code": "en"}, {"name": "Arabic", "code": "ar"}, {"name": "French", "code": "fr"}])
        save = m.post(f"{url}/Setting/multiple").respond(200)
        d = c.get(f"/api/apps/{lg}/settings/config/services").json()
        assert "sk-secret" not in json.dumps(d)
        f = fields(d)
        assert set(f) == {"service_type", "openai_api_key", "openai_model", "source_languages", "target_languages"}  # only what Lingarr returned
        assert f["target_languages"]["type"] == "multi" and f["target_languages"]["value"] == ["ar"] and f["service_type"]["type"] == "select"
        r = c.put(f"/api/apps/{lg}/settings/config/services", json={"changes": {"target_languages": ["ar", "fr"], "openai_api_key": KEEP, "openai_model": "gpt-4o"}})
        assert r.status_code == 200, r.text
        assert json.loads(save.calls.last.request.content) == {"target_languages": json.dumps([{"name": "Arabic", "code": "ar"}, {"name": "French", "code": "fr"}]),
                                                               "openai_model": "gpt-4o"}
        m.post(f"{url}/Setting/multiple/get").respond(json={"automation_enabled": "false", "translation_schedule": "0 4 * * *", "max_translations_per_run": "10"})
        a = fields(c.get(f"/api/apps/{lg}/settings/config/automation").json())
        assert a["automation_enabled"]["value"] is False and a["max_translations_per_run"]["value"] == 10
        c.put(f"/api/apps/{lg}/settings/config/automation", json={"changes": {"automation_enabled": True, "max_translations_per_run": 20}})
        assert json.loads(save.calls.last.request.content) == {"automation_enabled": "true", "max_translations_per_run": "20"}
        assert c.put(f"/api/apps/{lg}/settings/config/automation", json={"changes": {"translation_schedule": "soon"}}).status_code == 400


def test_writes_are_refused_for_read_only_apps(authed):
    c = authed
    q = add(c, "qbittorrent", 8080, {"username": "a", "password": "b"}, options={"read_only": True})
    assert c.put(f"/api/apps/{q}/settings/config/speed", json={"changes": {"dl_limit": 1}}).status_code == 403
    assert c.post(f"/api/apps/{q}/settings/resources/tags", json={"values": {"name": "x"}}).status_code == 403
    assert c.delete(f"/api/apps/{q}/settings/resources/categories/tv").status_code == 403
