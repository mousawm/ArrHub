# ArrHub: Project Plan & Working Notes

This file is the single source of truth for **what ArrHub is, how it is built, what is done, what was decided, and what comes next**. Update it at the end of every stage.

- Repository: `mousawm/ArrHub` · working branch: `claude/kind-cray-iyc2qh`
- Current status: **Stages 1–12 and 12b (self-update) complete** (see [§6](#6-stage-tracker)). All stages from the original brief are done; remaining work is the follow-ups in [§7](#7-open-items--follow-ups).
- Rule from the owner: **ask before any decision that changes the architecture or design direction.** Build in stages and confirm each works with `docker compose up` before moving on.

---

## 1. Product vision

ArrHub is a self-hosted, polished **control center** for a homelab media stack: Sonarr, Radarr, Prowlarr, Lingarr, Bazarr, Seerr, Jellyfin, Plex, qBittorrent / SABnzbd, the **Proxmox host**, and **TRaSH Guides profile syncing via Recyclarr**, all managed from one place.

Design quality target: Linear / Vercel / Grafana. It should not look like a generic admin template. **Home must show the state of the whole stack within 3 seconds.**

### 1.1 Owner's environment (hard constraints)
- Proxmox VE host. **Every app runs in its own LXC with its own LAN IP.**
- ArrHub runs as a Docker container inside **its own dedicated LXC** and reaches every app by **LAN IP:port** (e.g. `http://192.168.x.x:8989`).
- **Never assume** a shared Docker network, container hostnames, or access to other apps' files/volumes. Everything goes through each app's HTTP API.
- Default timezone `Asia/Amman`. Owner works in English and Arabic, so keep the UI RTL-ready (logical CSS properties).

### 1.2 Core principle: Settings-driven, dynamic app
- **All configuration lives in Settings.** There are no hand-edited config files and no hardcoded apps.
- Settings → Integrations shows a **catalog** (logo/icon, description, Add). To add an app: pick it, enter IP/host, port, optional URL base, HTTPS toggle, Verify TLS toggle and credentials, click **Test connection**, then Save.
- The **sidebar, Home widgets and tabs are generated from saved integrations.** An app appears only after it is added and enabled. Unconfigured apps appear nowhere except the catalog.
- **Multiple instances** per type (e.g. "Sonarr" + "Sonarr 4K"), each with its own sidebar entry, widget, name and accent.
- Per integration: enable/disable (hide without deleting), drag-to-reorder (sets sidebar and default Home order), custom name and accent color.
- A live status dot in the sidebar. An unreachable app stays visible with a red dot, and its tab/widget shows a clear error plus an **Edit connection** link.
- Home, global search, Media Timeline and Notifications only use configured apps. Features that depend on a missing app are **hidden gracefully**.

---

## 2. Architecture (agreed, do not change without asking)

| Layer | Choice |
|---|---|
| Backend | **Python FastAPI**, the **only** component that talks to apps. Keys/tokens never reach the browser. |
| DB | SQLite in `/config/arrhub.db` (SQLAlchemy 2, WAL). Credentials **Fernet-encrypted** (key derived via HKDF from `ARRHUB_SECRET_KEY`). |
| Frontend | React 19 + Vite + TypeScript + Tailwind v4 + shadcn-style Radix components, lucide-react, TanStack Query, Recharts, Motion (Framer Motion), dnd-kit, @tanstack/react-virtual, cmdk, sonner. Served by the backend as static files. |
| Packaging | One multi-stage Docker image (node build → python deps → slim runtime), non-root via PUID/PGID, `HEALTHCHECK /api/health`, `docker-compose.yml` on port **8765**, `./config:/config`, standard bridge network, `init: true`. |
| Polling | A background **poller** checks each integration on its own interval, collects a **summary**, and caches it in memory. **Home reads the cache, never live calls.** |
| Extensibility | **Connector registry.** Each app type is one connector class declaring metadata, form fields, capabilities and feature toggles. Catalog, form, sidebar, widgets and sub-tabs are all generated from it. |

### 2.1 Backend layout (`backend/app/`)
- `config.py`: bootstrap settings (`ARRHUB_*` env). If `ARRHUB_SECRET_KEY` is missing, a key is generated into `/config/.secret_key` with a loud warning.
- `db.py`: models `User`, `UserSession`, `Integration`, `AuditLog`, `KeyValue` (prefs, keyed `user:{id}:{key}`), `Alert`. Uses `create_all` only, so **no migrations yet** (add Alembic before the first column change to an existing table).
- `crypto.py` (Fernet), `security.py` (bcrypt, sessions, rate limiter), `audit.py` (secret-scrubbing audit log).
- `connectors/`
  - `base.py`: `BaseConnector`, `ConnectorMeta`, `FieldSpec`, `Capabilities`, `FeatureToggle`, `ConnectionConfig`, `TestResult`, `ConnectorError`. Also: typed error classification (`unreachable | timeout | tls | auth | not_found | bad_response | config | unknown`) with user hints, retries on GET, `fetch_version()`, `fetch_summary()`, `poll()`, `memoized()` (cross-poll cache for heavy calls), and `soft()` (parallel calls where one failure doesn't blank the widget; recorded in `_partial`).
  - `arr.py`: Servarr base (X-Api-Key) shared by Sonarr/Radarr/Prowlarr: `app_status` (storage optional via `STATUS_STORAGE`), `logs`, allow-listed `run_action` / `command_status` (`COMMANDS`, `ITEM_COMMANDS`), plus summary helpers. `media_arr.py`: Sonarr/Radarr ops (status, logs, queue, queue remove/grab, commands, library, item, monitor).
  - One file per app: `sonarr, radarr, prowlarr, bazarr, lingarr, seerr, jellyfin, plex, qbittorrent, sabnzbd, proxmox`. Registry and `SECTIONS` live in `connectors/__init__.py`.
- `connectors/media_server.py`: the shared **stream model** (every Jellyfin/Plex session normalized to one shape) plus `is_lan` (explicit private networks incl. CGNAT/Tailscale) and quality labels.
- `connectors/base.py` also provides `info_section()`: the generic status format (titled sections of label/value rows + notices) rendered by `InfoStatusTab`.
- `services/poller.py` (status + summary cache, speed history, `poke()`, `invalidate()`, `forget()`, `refresh_all()`, `on_cycle` hooks), `services/alerts.py` (alert engine), `services/integrations.py`.
- `routers/`
  - `auth`: setup, login, logout, password, sessions.
  - `integrations`: catalog, CRUD, test, reorder, check.
  - `home`: `/api/home`, refresh, image proxy.
  - `alerts`: list, count, ack/unack/snooze/ack-all.
  - `apps`: generic app API.
  - `system`: health, audit, prefs.

### 2.2 Generic app API (pattern for every future app)
`/api/apps/{integration_id}/{operation}`. A route works for any connector that implements the method, and returns **404 "not supported"** otherwise.
- Read ops so far: `status`, `logs`, `queue`, `library`, `library/{item_id}`, `library/{item_id}/episodes`, `filesystem?path=`, `manual-import?folder=|download_id=`, `manual-import/options`, `downloads` (enriched with the owning *arr instance), `history`, `indexers`, `indexer-stats?days=`, `applications` (linked to ArrHub integrations by host:port), `requests?filter=&page=`, `users`, `recently-added`, `sessions`, `libraries`, `libraries/{id}/recent`, `tasks`, `server-logs`, `server-logs/{name}`, `commands/{cid}`. Plus `GET /api/now-playing` (all Jellyfin/Plex sessions merged, per-server errors isolated).
- Write ops so far: `POST queue/remove`, `queue/grab`, `actions` (`{action, ids?}`), `library/monitor`, `manual-import` (`{files, import_mode}`), `downloads/action` (`{action, ids, delete_files}`), `client` (`{action, value}`, e.g. toggle alt speed, pause/resume all, SAB speed limit), `indexers/enable`, `requests/action` (approve/decline), `sessions/{id}/action` (stop/message/terminate: **also requires the integration's feature toggle**, else 403), `libraries/scan` (`{library_id?, force}`), `tasks/{id}/run`. Diagnostic tests (`indexers/test`, `applications/{id}/test`) change nothing, so they are allowed in read-only mode and not audited (D16).
- **Every write:** an allow-listed op/command only, **403 if the integration is read-only**, **409 if disabled**, audit-logged, then `poller.poke()` so the cache refreshes soon.
- Upstream errors become **502** with `{message, kind}`. Config/unsupported action becomes **400**.

### 2.3 Frontend layout (`frontend/src/`)
- `lib/`: `api.ts` (fetch wrapper; always sends `X-Requested-With: ArrHub`), `queries.ts`, `home.ts` (home data, layout merge, prefs, alerts hooks), `apps.ts` (generic app hooks, `followCommand` progress toasts, action lists), `manualImport.ts` (pure row validation / payload builder), `nav.ts` (**pure** sidebar builder), `theme.tsx`, `types.ts`, `utils.ts` (formatters).
- `components/`: `ui/*` (button, input, switch, dialog, confirm-dialog with diff + type-to-confirm + `wide`, combobox (searchable single/multi select), dropdown, tooltip, tabs, skeleton, card, badge), `layout/*` (AppShell, Sidebar, Topbar, CommandPalette), `widgets/*` (WidgetFrame, per-type bodies, primitives), `SummaryStrip`, `Status`, `States`, `AppIcon`.
- `pages/`: `Auth`, `Home`, `Notifications`, `AppTab` (capability-driven sub-tabs + **TAB_COMPONENTS registry** per type + `HEADER_ACTIONS`), `apps/arr/*` (Status/Logs, Queue, ManualImport, Library, ItemDrawer, ActionsMenu), `settings/*` (Integrations, IntegrationForm, HomeSettings, Account, Appearance, SettingsLayout).
- Sub-tab ↔ capability map: Status (`has_status`), Now Playing (`has_sessions`), Requests, Queue, Manual Import, Library, Indexers, Wanted (`has_subtitles`), Jobs (`has_translations`), Containers & VMs (`has_power_actions`), Settings, Logs.

### 2.4 Adding a new app type (recipe)
1. `backend/app/connectors/<app>.py`: subclass `BaseConnector`, set `meta` (type, name, description, section, default port/https/verify, accent, icon, auth, fields with `where_to_find`, capabilities, feature toggles), and implement `fetch_version()` + `fetch_summary()`.
2. Register it in `connectors/__init__.py` `REGISTRY`.
3. Add generic-API methods (e.g. `queue`, `app_status`) as needed. Write ops must be allow-listed.
4. Frontend: widget body in `components/widgets/bodies.tsx` (`BODIES`), tab components in `pages/apps/<app>/` registered in `TAB_COMPONENTS`, and an icon in `AppIcon.tsx`.
5. Tests: connector tests with `respx`, router guard tests, and frontend render tests.

---

## 3. Conventions & quality bar
- **UI:** dark by default plus light; zinc/slate layered cards, `rounded-2xl`, soft borders; Inter Variable; `tabular-nums`. Status language: green healthy / amber warning / red error / grey offline-disabled, **always icon + text, never color alone**. Skeletons, not spinners. Restrained motion (hover lift, animated bars, tab underline). Logical CSS (`ps/pe/ms/me/start/end`) for future RTL. Container queries (`@container`) for widget responsiveness.
- **Default accents:** Sonarr sky `#0ea5e9`, Radarr amber `#f59e0b`, Prowlarr orange `#f97316`, Lingarr violet `#8b5cf6`, Bazarr teal `#14b8a6`, Seerr indigo `#6366f1`, Jellyfin purple `#a855f7`, Plex gold `#eab308`, qBittorrent blue `#3b82f6`, SABnzbd yellow `#facc15`, Proxmox `#f05a28`, TRaSH emerald.
- **Write UX:**
  - Every write gets a confirmation with a before/after summary.
  - Destructive actions require **typing the name**.
  - Toasts with **Undo** where possible.
  - Read-only mode hides controls **and** is enforced by the server.
- **Errors:** friendly empty/error states with Retry and the reason (unreachable, invalid key, timeout, TLS…). One app failing never breaks Home or other tabs.
- **Security:**
  - bcrypt passwords.
  - httpOnly **SameSite=Strict** session cookie.
  - Login rate limit: 5/min per IP+username.
  - CSRF header required on mutating `/api` calls.
  - Secrets encrypted at rest, never returned to the UI (only `{set: true}`), never logged (httpx logger at WARNING because SABnzbd keys travel in the query string).
  - Audit log for every write.
  - Power/termination actions disabled by default.
  - Intended for LAN or behind an auth proxy.
- **Routing:** fallback redirects inside nested `<Routes>` must use **absolute paths** (`/app/{id}/status`), and app tabs wait for the catalog before generating sub-routes. Relative redirects from a splat route loop in React Router v7 (`/queue/status/status…`). See the Stage 5 bug fix and `test/routing.test.tsx`.
- **Virtualized tables in tests:** `@tanstack/virtual-core` measures with `clientWidth/clientHeight`; stub those in jsdom tests or rows won't render (and "absence" assertions pass vacuously).
- **Charts:** follow the `dataviz` skill: one measure per chart (no dual axes); colors from the validated roles `--viz-1..3` / `--viz-fail` in `index.css` (light and dark steps validated against ArrHub's card surfaces); status red only for failure states, with a legend and icon; thin bars with 4px rounded data ends and a 2px surface gap between stacked segments; hover tooltips; and a **table view** wherever a hue is below 3:1 contrast (light-mode slots 2–3).
- **Testing:** backend `pytest` + `respx` (mocked HTTP) for every connector op and guard; frontend `vitest` + Testing Library (sidebar/Home visibility, layout merge, queue logic); Playwright E2E against mock apps before each commit.

---

## 4. Verified external API facts
(Collected while building. Re-verify anything marked *unverified* against a live instance.)

| App | Auth | Connection check | Notes |
|---|---|---|---|
| Sonarr v4 / Radarr v5+ (API v3) | `X-Api-Key` (download clients: `GET /downloadclient` → `implementation`, fields `host`, `port`, `tvCategory`/`movieCategory`/`*ImportedCategory`, used to map a download's category to its owning instance) | `GET /api/v3/system/status` (`appName` used to detect the wrong app) | queue `?includeSeries&includeEpisode` / `includeMovie`; bulk `DELETE /api/v3/queue/bulk?removeFromClient&blocklist&skipRedownload` body `{ids}`; `POST /queue/grab/bulk`; `POST /command {name,...}` + `GET /command/{id}`; editor `PUT /series/editor {seriesIds, monitored}` / `/movie/editor {movieIds,...}`; posters `/MediaCover/{id}/poster-250.jpg` (proxied). Manual import: `GET /filesystem?path=&includeFiles=false&allowFoldersWithoutTrailingSlashes=true`, `GET /manualimport?folder=|downloadId=&filterExistingFiles=true` (items carry `rejections[{reason,type: permanent|temporary}]`), `GET /qualitydefinition`, `GET /language`, submit `POST /command {name:"ManualImport", importMode: auto|move|copy, files:[{path, folderName, seriesId+episodeIds | movieId, quality, languages, releaseGroup, downloadId, indexerFlags, releaseType}]}`. |
| Prowlarr (API v1) | `X-Api-Key` | `GET /api/v1/system/status` | `/indexer`, `/indexer/{id}` (GET then PUT the full resource to change `enable`), `/indexerstatus` (`disabledTill`, `initialFailure`), `/indexerstats?startDate&endDate` (per-indexer counts, `userAgents`; daily series = one call per day), `POST /indexer/test` (full resource; **400 + `[{errorMessage}]`** on failure, possibly plain text), `POST /indexer/testall` → `[{id,isValid,validationFailures}]`, `/applications` (+ `/applications/{id}`, `POST /applications/test`), `syncLevel` fullSync / addOnly / disabled, fields `baseUrl` / `prowlarrUrl`, `/health` (app failures come from sources `ApplicationStatusCheck` / `ApplicationLongTermStatusCheck`), commands `ApplicationIndexerSync`, `CheckHealth`; no diskspace/rootfolder. |
| Bazarr | `X-API-KEY` | `GET /api/system/status` → `data.bazarr_version` | `/api/badges` (episodes, movies, providers, status), `/api/providers`. |
| **Lingarr** (github.com/lingarr-translate/lingarr) | optional `X-Api-Key` (only enforced when Lingarr user auth is on; 403 `onboardingRequired` before onboarding) | `GET /api/Version` (anonymous) + `GET /api/Statistics` (auth probe) | Port 9876. Controllers: `TranslationRequest` (`/active`, `/requests?pageSize&pageNumber`, `/{id}`, `/cancel`, `/remove`, `/retry`, `/resume`), `Translate` (`/file`, `/bulk`, `/languages`), `Statistics` (`""`, `/daily/{days}`), `Media` (`/movies`, `/shows`, `/include`), `Schedule` (`/jobs`, `/job/start {JobName}`, `/job/automation`), `Setting`, `Logs/stream` (SSE). SignalR hubs `TranslationRequestsHub`, `JobProgressHub` (routes *unverified*). DTO field names *unverified* (parsed defensively). No URL-base support found. lingarr.com docs were unreachable. |
| Seerr (ex Jellyseerr/Overseerr) | `X-Api-Key` | `GET /api/v1/status` (public) + `GET /api/v1/request/count` (validates key) | Port 5055. Request status: 1 pending, 2 approved, 3 declined, 4 failed, 5 completed. Media status: 1 unknown, 2 pending, 3 processing, 4 partially, 5 available. `GET /request?take&skip&filter&sort=added` (`pageInfo.pages/results`), `POST /request/{id}/approve\|decline`, titles via `/movie/{tmdbId}` / `/tv/{tmdbId}` (cached 24 h), posters are TMDB `posterPath` fetched **server-side** from `ARRHUB_TMDB_IMAGE_BASE` (default https://image.tmdb.org), `/user?take` + `/user/{id}/quota`, `/media?filter=allavailable&sort=mediaAdded`, `/settings/about`. User emails are deliberately not passed to the UI. |
| Jellyfin | `Authorization: MediaBrowser … Token="<key>"` | `GET /System/Info` | `/Sessions` (PlayState.PlayMethod, TranscodingInfo: codecs, IsVideoDirect/IsAudioDirect, Bitrate, HardwareAccelerationType, TranscodeReasons; RemoteEndPoint), `POST /Sessions/{id}/Playing/Stop`, `POST /Sessions/{id}/Message {Header,Text,TimeoutMs}`, `/Library/VirtualFolders`, counts via `/Items?ParentId&IncludeItemTypes&Limit=0` → `TotalRecordCount`, `POST /Library/Refresh`, `POST /Items/{id}/Refresh?MetadataRefreshMode=Default\|FullRefresh`, `/ScheduledTasks` + `POST /ScheduledTasks/Running/{id}`, `/System/Logs` + `/System/Logs/Log?name=`, images `/Items/{id}/Images/Primary` (proxied). Bitrate is only reported for transcodes. |
| Plex | `X-Plex-Token` + `Accept: application/json` | `GET /` → `MediaContainer.version` | `/status/sessions` (Session.id, TranscodeSession video/audio decision + codecs, `transcodeHwRequested/Encoding`, `throttled`, Session bandwidth + location lan/wan, Player.state), terminate = **GET** `/status/sessions/terminate?sessionId&reason` (Plex Pass; off by default), `/library/sections` + `/all?X-Plex-Container-Size=0` → `totalSize` (`type=4` for episodes), `/library/sections/{key}/recentlyAdded`, refresh = **GET** `/library/sections/{key\|all}/refresh[?force=1]`, `/butler` + `POST /butler/{name}`, `/myplex/account` (`mappingState`: remote access), `/updater/status`, thumbs via `/photo/:/transcode`. |
| qBittorrent (Web API v2) | form login `POST /api/v2/auth/login` → `Ok.` / `Fails.` (cookie SID); username optional (subnet bypass) | `/api/v2/app/version`, `/app/webapiVersion` | `/transfer/info` (`dl_rate_limit`, `up_rate_limit`), `/torrents/info`, `/torrents/categories`, `/transfer/speedLimitsMode`, `POST /transfer/toggleSpeedLimitsMode`. Writes are form-encoded `hashes=h1\|h2` (or `all`): `/torrents/{stop,start}` on **Web API ≥ 2.11 (qBittorrent 5)**, `/torrents/{pause,resume}` before; `/torrents/recheck`, `/torrents/reannounce`, `/torrents/delete` (`deleteFiles=true\|false`). v5 states `stoppedDL/UP` replace `pausedDL/UP`. |
| SABnzbd | `apikey` query param | `mode=version` + `mode=queue` (validates key) | Errors come back as `{status:false,error}`. Numbers are strings (`kbpersec`, `mb`, `mbleft`, `percentage`, `speedlimit` in %, `speedlimit_abs` bytes). **Everything is GET, including writes**, so ArrHub never retries SAB writes. Ops: `queue&name=pause\|resume\|delete&value=id1,id2&del_files=0\|1`, `pause`/`resume` (global), `config&name=speedlimit&value=<pct>`, `history&limit=`, `history&name=delete`, `retry&value=<nzo_id>`, `get_cats`. |
| Proxmox VE | `Authorization: PVEAPIToken=user@realm!tokenid=secret` | `/api2/json/version`, `/nodes` | Port 8006, HTTPS, self-signed (Verify TLS defaults off). `/nodes/{n}/status`, `/nodes/{n}/storage`, `/cluster/resources?type=vm`, `/cluster/tasks` (activity: `vzstart`/`qmstart`/`vzshutdown`/`vzstop`/`vzreboot`/`vzdump`, `status` OK or error text). Minimal role **PVEAuditor**; power needs **VM.PowerMgmt**. Stage 9: `/nodes/{n}/rrddata?timeframe=hour|day|week|month&cf=AVERAGE` (`cpu` is a 0–1 fraction, `memused`/`memtotal`, `netin`/`netout` bytes/s, `loadavg`, `iowait`); guest RRD `/nodes/{n}/{lxc|qemu}/{vmid}/rrddata`; power `POST /nodes/{n}/{lxc|qemu}/{vmid}/status/{start|shutdown|reboot}` returns a UPID (`UPID:node:pid:pstart:starttime:type:id:user:`), polled with `GET /nodes/{n}/tasks/{upid}/status` (`status` running/stopped, `exitstatus` `OK` or error). Power is sent to the guest's own node (from `/cluster/resources`), never retried; a 403 means the token lacks VM.PowerMgmt. |

**Stage 8 cross-app endpoints** (all via each app's API):
- Sonarr/Radarr: `GET /api/v3/history?page&pageSize&sortKey=date&sortDirection=descending&includeSeries&includeEpisode|includeMovie` (records: `eventType` grabbed / downloadFolderImported / downloadFailed / *FileDeleted / downloadIgnored, `downloadId`, `data.indexer`, `data.downloadClientName`, `data.importedPath`); per item `GET /history/series?seriesId&includeEpisode` or `/history/movie?movieId` (plain array).
- Seerr: `GET /api/v1/search?query&page` (`mediaType` movie/tv/person), `/movie|tv/{tmdb}` → `mediaInfo.requests[]`, `externalIds.imdbId/tvdbId`.
- Jellyfin: `GET /Items?searchTerm&Recursive&IncludeItemTypes=Movie,Series&Fields=ProviderIds` (`ProviderIds.Tmdb/Tvdb/Imdb`, `UserData.PlayCount` only with a user context), `GET /System/ActivityLog/Entries?limit` (`Type` VideoPlayback / VideoPlaybackStopped).
- Plex: `GET /hubs/search?query&includeGuids=1` (`Guid[].id` = `tmdb://…`, `tvdb://…`, `imdb://…`), `GET /status/sessions/history/all?sort=viewedAt:desc` + `/accounts`, item link `/web/index.html#!/server/{machineIdentifier}/details?key=/library/metadata/{ratingKey}`.
- Bazarr: `/api/movies?radarrid[]`, `/api/episodes?seriesid[]` (`subtitles[]`, `missing_subtitles[]`). History is `/api/movies/history` and `/api/episodes/history?start&length` (the Stage 8 code used the wrong `/api/history/*` URLs; fixed in Stage 10).

**Stage 10 endpoints (verified from Bazarr and Lingarr source):**
- **Bazarr:** Wanted `GET /api/episodes/wanted`, `/api/movies/wanted?start&length`. Search one language: `PATCH /api/movies/subtitles?radarrid&language&forced&hi` / `PATCH /api/episodes/subtitles?seriesid&episodeid&language&forced&hi` (queued as a Bazarr job). Search all: `PATCH /api/movies` or `/api/series` with form `action=search-wanted`. Job progress: `GET /api/system/jobs` (newer versions only; absent → no progress card). History action codes: 0 deleted, 1 downloaded, 2 manual, 3 upgraded, 4 uploaded, 5 synced, 6 translated, 7 extracted. `GET /api/history/stats?timeframe`. Providers `GET /api/providers`, reset throttled `POST /api/providers?action=reset`. Profiles `/api/system/languages/profiles` + `/api/system/languages`. Tasks `GET /api/system/tasks`, run `POST /api/system/tasks?taskid=`. Logs `GET /api/system/logs` (oldest first; ArrHub reverses). Health `/api/system/health`.
- **Lingarr:** JSON is camelCase with string enums (`Pending`, `InProgress`, `Completed`, `Failed`, `Cancelled`, `Interrupted`). `GET /api/TranslationRequest/requests?orderBy=CreatedAt&ascending=true` returns **newest first** (quirk). `POST /api/TranslationRequest/{cancel|remove|retry|resume}` require a **full TranslationRequest body** (model validation) although Lingarr only uses `id`; ArrHub GETs the request first and posts it back. Start: `POST /api/Translate/bulk {mediaIds, targetLanguage, mediaType}` (Movie/Show/Season/Episode). Target languages: `GET /api/Setting/target_languages` returns a JSON *string* `[{name,code}]`. Schedule: `GET /api/Schedule/jobs`, `POST /api/Schedule/job/start {jobName}`. Media: `/api/Media/movies|shows` (radarrId/sonarrId). Stats `/api/Statistics`, `/api/Statistics/daily/{days}`. Logs: `GET /api/Logs/stream` is SSE with PascalCase entries (`LogLevelString`, `Message`, `Timestamp`, `Category`), 100 recent then new ones every 2 s. Episode titles are "Show - S01E01 - Title".

**Stage 11: Recyclarr v9 (verified from the OpenAPI document in the v9.0.0 source, `src/Recyclarr.Server/Recyclarr.Server.json`):**
- Recyclarr 9 is an **HTTP server** (Docker image port **7982**; management port 7983 serves anonymous `/livez`). Auth: `Authorization: Bearer <RECYCLARR_API_KEY>` (env var, **32+ characters**), 401 otherwise. No version endpoint and no instance-list endpoint (ADR-012), so ArrHub learns instance names from jobs/results. Connection check = `GET /api/v1/sync/schedule` (404 → "needs Recyclarr 9 or newer").
- `GET /api/v1/sync/jobs?status&trigger` → `{jobs:[{id,status,trigger,createdAt}]}` oldest first, no preview flag; the last 50 terminal jobs are kept. `GET /sync/jobs/{id}` → status (PascalCase: Pending/Running/Succeeded/Partial/Failed/Interrupted/Skipped), trigger (Manual/Scheduled), `preview`, `instances`, `progress[{name,status}]`, `startedAt`, `finishedAt`, `scheduledFor`, `skippedBecause`. Poll at 1 s (Retry-After).
- `POST /sync/jobs {service?, instances?, preview}` → 202 `{id,status,createdAt}`; 400 with `unknownInstances`/`availableInstances`; 409 when no instances are configured.
- `GET /sync/jobs/{id}/results` (409 while active or when skipped) → `instances[]` with discriminator `service`, optional `failure` category (`serviceUnauthenticated` etc.), `planningOutcomes`, and `pipelines` `customFormats` / `qualityProfiles` / `qualitySizes` / `naming` / `mediaManagement`, each with `status` (succeeded/partial/failed/blocked), `outcomes`, `blockedBy`, `items[{action: create|update|unchanged, …planned values {current,desired,changed}}]` and `deletes`.
- `GET /sync/schedule` → `{enabled,cron,timeZone,previousOccurrence,nextOccurrence}` (set in `settings.yml` → `server.schedule`, read-only via API). `GET /diagnostics` → `{diagnostics:[{id,code,severity,message,data}]}`.
- `GET /config-templates` → `{items:[{id,service,profileName,profileTrashId,trashUrl}]}`; `GET /config-templates/{id}` → `application/yaml`.
- `GET /instances/{name}/custom-formats`, `DELETE /instances/{name}/custom-formats/{id}` (204; 502 when Sonarr/Radarr fails). Config itself cannot be written through the API (by design).

**Stage 11b: TRaSH Guides JSON and the Sonarr/Radarr write rules (verified against the TRaSH-Guides/Guides repo and the Recyclarr source):**
- Data lives in `docs/json/{radarr,sonarr}/`: `cf/*.json` (`trash_id`, `name`, `trash_scores {default, <score set>}`, `includeCustomFormatWhenRenaming`, `specifications[{name, implementation, negate, required, fields:{value}}]`), `cf-groups/*.json` (`default` is the *string* "true"; `custom_formats[{trash_id, required, default}]`; `quality_profiles.include {profile name: profile trash_id}`), `quality-profiles/*.json` (`items` highest-first, groups have `items`; `formatItems {name: cf trash_id}`; `trash_score_set`; `language`; `cutoff`/`minFormatScore`/`cutoffFormatScore`/`minUpgradeFormatScore`), `quality-size/*.json` (`type`, `qualities[{quality, min, preferred, max}]`), `naming/{svc}-naming.json`, `conflicts.json`, `quality-profile-groups/groups.json`.
- Snapshot (Dec 2026): Radarr 39 profiles / 242 CFs / 40 groups, size sets anime, movie, sqp-streaming, sqp-uhd; Sonarr 23 profiles / 235 CFs / 38 groups, size sets anime, series. **Radarr profiles don't name a size set** (`trash_quality_definition` absent); Sonarr's do. ArrHub suggests anime for anime profiles, none for SQP, otherwise movie/series.
- Fetch: `GET api.github.com/repos/{repo}/commits/{branch}` → tree → `docs` → `json?recursive=1` (one call, ~630 blobs); only changed blobs are downloaded from `raw.githubusercontent.com/{repo}/{sha}/docs/json/{path}` and checked against the git blob sha (`sha1("blob <len>\0" + data)`). 3 API calls per check, well under the 60/h anonymous limit.
- Sonarr/Radarr: profile `items` are **lowest-first** in the API (reverse recursively); every CF appears in every profile's `formatItems`; CF `fields` is a list `[{name, value}]`; sizes `PUT /api/v3/qualitydefinition/update` (bulk; per-item PUT fallback), with "unlimited" sent as null above the version limit (Radarr ≥ 5.9.0.9049: max 2000/preferred 1999, else 400/399; Sonarr ≥ 4.0.8.2158: 1000/995, else 400/395); naming `PUT /api/v3/config/naming/{id}`.

**Stage 13 endpoints (*unverified* live: from documentation and app source):**
- TMDB v3: API key as `api_key` or read token as Bearer; `/trending/all/week`, `/movie|tv/popular`, `/discover/movie|tv?with_genres`, `/search/multi`, `/list/{id}`. Trakt: headers `trakt-api-version: 2`, `trakt-api-key: <client id>`; `/users/{u}/lists/{l}/items`, `/users/{u}/watchlist`, `/movies|shows/{chart}`.
- *arr writes used: history by `downloadId`, `DELETE /queue/{id}?removeFromClient&blocklist`, `/command` searches, `POST /downloadclient`, media management `copyUsingHardlinks`; Prowlarr `POST /applications`.

---

## 5. Decisions log
| # | Decision | Status |
|---|---|---|
| D1 | App "logos" are accent-tinted lucide icon tiles, not trademarked logos | ✅ **Approved by owner** (keep icon tiles) |
| D2 | Enable/disable and drag-reorder apply instantly with an **Undo** toast instead of a confirmation dialog. Form saves show a before/after diff. Destructive actions require typing a name. Apply the same pattern to future quick, reversible toggles | ✅ **Approved by owner** |
| D3 | Type-to-confirm uses the **human-readable title** (series/movie title), not the release name. Bulk actions require typing `remove N`. Apply the same convention to future destructive actions (e.g. torrent delete in Stage 5) | ✅ **Approved by owner** |
| D4 | Library grid/list choice is remembered globally (one choice for all instances) | ✅ **Approved by owner** |
| D5 | Unbuilt tabs show "Coming in Stage N" plus **Open native UI**. Never fake functionality | Agreed |
| D6 | Lingarr: implement only what its source confirms | Agreed |
| D7 | Notifiarr: **no dedicated integration.** Use it only as a possible Apprise delivery target (verify Apprise support in Stage 12) | Recommended to owner |
| D8 | Docker image avoids `apt` (python:slim already has tzdata/CA certs; `setpriv`/`usermod` from base). Zombie reaping via compose `init: true` instead of tini | Done |
| D9 | Alert thresholds fixed for now (disk ≥85%, RAM ≥90%, storage low <15% free). Duration-based rules ("stuck > 30 min", "indexer failing > 1 h") deferred to Stage 12 rules engine | Done (Stage 2); superseded by the Stage 12 rules editor (defaults unchanged) |
| D10 | Summary strip is computed server-side. Heavy library calls memoized (Sonarr/Radarr lists 5 min, Plex section counts and Jellyfin counts 10 min). Speed history = last 60 samples per download client | Done |
| D11 | Home layout and Home settings stored as **per-user prefs** (`home_layout`, `home_settings`) | Done |
| D12 | Manual Import only submits **paths returned by a scan in the last hour** (per-integration memo), so ArrHub can't be used to import arbitrary paths | Done (Stage 4) |
| D14 | Download clients: removing **without** files is a plain confirm; removing **with** files requires typing `remove N` (even for one item), because torrent/NZB names are long release names (D3 spirit). Pause/resume, alt speed, global pause and the SAB speed limit apply instantly with **Undo** (D2) | Done (Stage 5) · ✅ **Approved by owner** |
| D15 | A download's owning *arr instance comes from that app's own download-client settings (matching implementation + host/port + category). A name-based guess (`sonarr`/`tv`, `radarr`/`movie`) is used only with exactly one instance of that type and is marked with `?` | Done (Stage 5) |
| D16 | Prowlarr **indexer and app tests are diagnostics**: allowed in read-only mode, not audited. Enabling/disabling an indexer is a write (instant + Undo per D2, blocked in read-only, audited). "Sync now" asks for confirmation because Full-sync apps get edits and removals | Done (Stage 6) · ✅ **Approved by owner** |
| D17 | Media-server writes: **library scan** and **Run task** are harmless and start instantly with a toast; **Refresh all metadata** is heavy, so it asks to confirm. **Stop/terminate/message** a viewer always asks to confirm (not reversible), and only appears when the integration's toggle is on (also enforced by the server, 403). Seerr approve/decline always confirm (approval triggers downloads) | Done (Stage 7) · ✅ **Approved by owner** |
| D18 | Seerr posters are TMDB images fetched by ArrHub's backend (browsers never contact TMDB); the source is configurable with `ARRHUB_TMDB_IMAGE_BASE`. Without internet on the ArrHub LXC, posters fall back to a placeholder | Done (Stage 7) |
| D19 | **Media Timeline** is computed live (no ArrHub database of media). Matching order: TMDB → TVDB → IMDb → exact title + year. Steps only appear for configured, enabled apps; an app that's offline or errors shows an **Unknown** step plus a banner instead of failing the page. Download-client state is matched by the *arr's `downloadId` (torrent hash / nzo_id). Lingarr per-title status waits for Stage 10 | Done (Stage 8) · ✅ **Approved by owner** |
| D20 | **Global search** runs in parallel across apps with a 6 s per-app budget and returns grouped results (max 8 per app); selecting a media result opens its Timeline, a download opens it in the client tab. Debounced 250 ms, ≥ 2 characters | Done (Stage 8) · ✅ **Approved by owner** |
| D21 | **Activity feed** merges each app's recent history, cached 30 s server-side; max 8 events per app and 3 per download client, so a busy torrent client doesn't drown imports and plays | Done (Stage 8) · ✅ **Approved by owner** |
| D22 | Proxmox power actions offered: **Start, Shutdown (graceful), Reboot** only. No hard Stop and never node power. All are **off by default** and enabled per Proxmox integration; also enforced server-side (403) and audited | ✅ **Approved by owner** (Stage 9) |
| D23 | Power actions use a **plain confirmation dialog** (before/after state, no typing). This is an owner-approved exception to the brief's type-to-confirm rule for destructive actions | ✅ **Approved by owner** (Stage 9) |
| D24 | ArrHub's own LXC (chosen in Settings): Shutdown/Reboot are **allowed with a strong warning** that ArrHub will go offline (and must then be started from Proxmox for Shutdown). Same plain confirm, no typing (owner confirmed after being asked) | ✅ **Approved by owner** (Stage 9) |
| D25 | When power actions are enabled, apps mapped to an LXC get a **Restart LXC** button in their header; full controls live in the Proxmox "Containers & VMs" tab | ✅ **Approved by owner** (Stage 9) |
| D26 | Lingarr live logs: the **backend relays Lingarr's SSE log stream** to the browser (ArrHub's first streaming endpoint; same pattern reused for Recyclarr output in Stage 11). Keys stay server-side | ✅ **Approved by owner** (Stage 10) |
| D27 | Lingarr translations can be started from a **Lingarr Media tab** and from the **Media Timeline's Translated step** ("Translate…"). Uses `POST /api/Translate/bulk`, so Lingarr finds the subtitle and source language itself | ✅ **Approved by owner** (Stage 10) |
| D28 | **Recyclarr runs in its own LXC** (official v9+ image, which is now an HTTP server) and is added in Integrations like any other app (URL + API key, `Authorization: Bearer`). ArrHub only uses Recyclarr's API. This replaces the earlier plan of bundling the Recyclarr binary in the ArrHub image (owner first chose "bundle + import config", then re-decided once v9's API was found) | ✅ **Approved by owner** (Stage 11) |
| D29 | **Sync = preview, then confirm.** "Sync now" first runs a preview job, shows what would change per instance (custom formats, scores, quality profiles, sizes, naming), and writes nothing until the owner confirms. Recyclarr's own scheduled runs need no confirmation. Preview alone is allowed on read-only integrations (it changes nothing) | ✅ **Approved by owner** (Stage 11) |
| D30 | **Schedule is owned by Recyclarr** (`settings.yml` → `server.schedule`, default daily `0 0 * * *`, owner wanted daily by default). The API can't change it, so ArrHub shows the schedule, last/next run and alerts on failed or partial runs | ✅ **Approved by owner** (Stage 11) |
| D31 | **Config stays in Recyclarr's config folder** (the API is read-only for config by design). The guided editor / YAML editor / config import are dropped; ArrHub shows Recyclarr's starter templates (generated from the TRaSH Guides) with Copy, plus config problems from `/diagnostics` | ✅ **Approved by owner** (Stage 11) |
| D32 | **Built-in TRaSH engine** in ArrHub (no Recyclarr needed); Recyclarr stays available as an option. **Architecture change:** ArrHub downloads the TRaSH Guides data from **GitHub** (the only non-LAN traffic, read-only, guides only), refreshed daily and on demand, keeping the **last good copy cached** in `/config` so it keeps working offline. ArrHub then writes to Sonarr/Radarr through their own APIs | ✅ **Approved by owner** (after Stage 11) |
| D33 | **One global TRaSH engine switch:** Built-in, Recyclarr or Off (not per instance). Only the selected engine can sync, so the two never overwrite each other | ✅ **Approved by owner** |
| D34 | Built-in engine manages the **full set**: TRaSH quality profiles (chosen from the guide's profiles), custom formats with scores, quality sizes and naming | ✅ **Approved by owner** |
| D35 | Built-in updates: **daily auto-apply** of the saved TRaSH selection (no confirmation, like Recyclarr's schedule), with alerts on failure or partial runs. Manual syncs still preview, then confirm | ✅ **Approved by owner** |
| D36 | Sequencing: **Stage 11b = built-in TRaSH** (verified and pushed on its own), then Stage 12, which reuses its profile/custom-format code | ✅ **Approved by owner** |
| D37 | Notifications: **Apprise built in** (Python library, Apprise URLs in Settings) **plus an optional external Apprise API** integration | ✅ **Approved by owner** |
| D38 | Settings export/import: **everything** (integrations with credentials, Home layout, alert rules, notification targets, appearance, TRaSH selection), **passphrase-encrypted**; import shows what will change before applying | ✅ **Approved by owner** |
| D40 | ArrHub self-update: **versioned releases** (tag → CI tests → GHCR image → GitHub release), daily **update check** against GitHub releases with an alert/notification, and an **opt-in Update now** button that asks a **Watchtower sidecar** (nickfedor fork, compose profile `updater`, label-enable, HTTP API only) to update ArrHub. ArrHub never gets the Docker socket | ✅ **Approved by owner** (after Stage 12) |
| D39 | Sonarr/Radarr settings editing: **all areas**: Media Management + Naming, Root folders, Download clients + Indexers (forms from the app's field schema), Quality profiles + custom-format score table. Every save shows a before/after diff and is audited | ✅ **Approved by owner** |
| D41 | **Brain** (`services/brain`): eight cross-app rules, each Off / Ask me / Automatic. Defaults: every rule Ask me, player scan and Search all missing Off; cleanup at ratio 1 **or** 168 h, private trackers kept, tag `keep` protected. A torrent is removable only on import evidence from the owning app's history; re-checked right before acting; max 25 automatic actions per rule and run; read-only respected | Decided by Claude on the owner's "make all decisions"; owner may adjust |
| D42 | **Discover**: TMDB (own key) first, Seerr as fallback; requests go to Seerr if present, else straight to Radarr/Sonarr with the most used profile/folder | Same |
| D43 | **Lists** (Trakt public lists/watchlists/charts, TMDB lists/charts) live in ArrHub, not as *arr import lists, so they work with Seerr and never bring back a removed title. Trakt uses a Client ID only (no OAuth), so private lists aren't supported. A list's `mode` is `auto` (requests by itself) or `manual` (only shows its titles, to request by hand) | Same |
| D44 | **Connections**: network scan limited to private ranges ≤ /24 without credentials; keys learned from other apps stay server-side; links are only written after confirm | Same |
| D45 | No household accounts or request approval in ArrHub: Seerr already does this | Same |
| D46 | **Statistics** rely on the media servers themselves, never on plugins. ArrHub keeps its own `plays` table: `seen` rows are timed from the poller's sessions (exact, with device and method), `server` rows come hourly from Jellyfin's played data (last play only) or Plex's history (every play), as long as the title is. A play is never counted twice. Three or more titles of one person that "started" within a minute of each other were marked as watched: they count as watched, not as watch time. Numbers that aren't known are left out or shown as a dash, never as zero. Per-person numbers are for admins only (`require_admin`) | Decided with owner |
| D13 | Manual Import pre-selects only fully matched files without *permanent* rejections. Import mode labels: Auto (client decides) / Move / Copy-hardlink. Confirmation shows file → target · quality (no type-to-confirm, since importing isn't destructive) | Done (Stage 4) · ✅ **Approved by owner** |

---

## 6. Stage tracker

| Stage | Scope | Status |
|---|---|---|
| 1 | Layout shell, design system, auth, Settings → Integrations (registry, catalog, test connection), dynamic sidebar | ✅ `d07839c` (+ Lingarr verified API `57c7b0e`) |
| 2 | Home (summary strip, widgets, customizable layout) + Notifications Center (basic) | ✅ `6fb1988` |
| 3 | Sonarr/Radarr status, queue, library (+ logs, actions) | ✅ `d7ed6e6` |
| 4 | Manual Import | ✅ (see git log, "Stage 4") |
| 5 | Download clients (qBittorrent, SABnzbd) | ✅ (git log "Stage 5") |
| 6 | Prowlarr | ✅ (git log "Stage 6") |
| 7 | Seerr + Jellyfin + Plex | ✅ (git log "Stage 7") |
| 8 | Media Timeline + deep links + global search + Home activity feed | ✅ (git log "Stage 8") |
| 9 | Proxmox + LXC mapping (power actions) | ✅ (git log "Stage 9") |
| 10 | Bazarr + Lingarr | ✅ (git log "Stage 10") |
| 11 | Recyclarr / TRaSH | ✅ |
| 11b | Built-in TRaSH engine (Recyclarr optional) | ✅ |
| 12 | App-settings editing + alert rules + Apprise + settings export/import | ✅ |
| 12b | Releases, update notices, opt-in Update now (Watchtower) | ✅ |
| 13 | Discover, Lists, Brain, Connections (D41–D45) | ✅ |

### 6.1 Done in detail

**Stage 1**
- First run: create admin → Home welcome state → "Add your first app".
- Catalog of 11 connectors, a form generated from `FieldSpec` (masked secrets with show/hide, "Where do I find this?" tooltips, live URL preview, inline validation), and Test connection showing version + latency + a typed error.
- Multi-instance with unique names, enable/disable + Undo, dnd reorder + Undo, edit with diff confirm, type-name delete.
- Dynamic sidebar (sections hidden when empty, TRaSH only with Sonarr/Radarr, live status dots), collapsible + mobile drawer, command palette (navigate, add integration, refresh, theme, logout, settings).
- Account: change password (other sessions revoked), sessions list/revoke, audit log viewer. Appearance: theme + density.

**Stage 2**
- `fetch_summary()` for all 11 connectors.
- Home: summary strip (health, download speed, now playing, pending requests, lowest free storage), per-type widgets (S/M/L, container-responsive), customize mode (drag, resize, hide, reset + undo), Issues section, auto-refresh (configurable) + manual refresh.
- Alerts engine: connection, health, blocked imports, disk, failing indexers, missing subtitles, throttled providers, pending requests, errored torrents, Proxmox RAM/storage/guest RAM, dependency alerts ("X can't search: Prowlarr offline", "X can't download: no download client reachable"). Persistent with ack/snooze/history (14 days). Bell shows active warning+error count.
- Notifications page with filters. Settings → Home. Poster image proxy (allow-listed paths only).
- LXC mapping in widgets via `proxmox_vmid` (dropdown since Stage 9).

**Stage 3**
- Generic app API (§2.2).
- Sonarr/Radarr tabs:
  - **Status:** health + wiki, system, update badge, disks, recent warn/errors.
  - **Logs:** latest 200, level/text filter.
  - **Queue:** filters with counts, search, sort, expandable rows, bulk Grab / Blocklist & search / Remove with options, link to the download client tab.
  - **Library:** virtualized poster grid + list, filters, sort, deep-linkable drawer `?item=`, season stats, Search/Refresh/Rescan/Monitor.
- Header Actions menu (RSS Sync, Search missing, Search cutoff unmet, Refresh/Rescan all, Check finished downloads) with command-progress toasts. LXC chip + read-only badge in the header.

**Stage 4**
- Manual Import tab (Sonarr & Radarr):
  - Source **From a download** (queue items, blocked first) or **Browse a folder**, using the *arr host's filesystem (paths as the app sees them) with root-folder and download-folder shortcuts. Deep links `?downloadId=` / `?folder=`.
  - Results table: rejections (permanent red / temporary amber), searchable series/movie combobox, multi-episode picker (merges scan matches with the series' episode list), quality and multi-language pickers, release group, bulk "apply quality/language to selected", inline validation.
  - Import mode Auto/Move/Copy, wide confirm dialog (file → target · quality), progress toast via `followCommand`, rescan after.
- Queue integration: **Import manually** in the row menu and inside expanded blocked rows. Scan results open under the line they belong to, here and in Manual Import.
- Server: path allow-list from recent scans, read-only guard, audit (`manual_import` with files → targets).

**Stage 5**
- **qBittorrent (Queue tab):**
  - Live speed chart (seeded from poller history, extended every 2.5 s) and the client limits.
  - Alternative speed toggle and Pause all / Resume all (instant + Undo).
  - Status filters with counts (downloading, seeding, completed, paused, stalled, queued, checking, errored), category filter and search.
  - Sortable, **virtualized** table: size, progress, status, ↓/↑, ETA, ratio, seeds/peers, tags, owner link.
  - Expandable rows (added, completed, tracker, save path, hash).
  - Per-row and bulk Pause/Resume (Undo), Force recheck, Reannounce, and Remove (optionally with files: `remove N`).
- **SABnzbd:**
  - Queue tab with the same layout, a global *Downloading* switch, speed-limit presets (Off/75/50/25%, Undo), per-item pause/resume, and remove.
  - **History** tab (new `has_history` capability): Completed/Failed filter, fail message, retry failed, delete with or without files, day/week/total sizes.
- **Cross-app:**
  - Each download links to its owning Sonarr/Radarr instance (D15).
  - Sonarr/Radarr queue → client deep link `?id=<hash|nzo_id>` scrolls to, highlights and expands the exact item.
- **Backend safety:** allow-listed actions, hash/nzo-id validation, qBittorrent v4/v5 verb detection, **no retries on SAB writes**, read-only guard, audit (`download.*`, `client.*`).
- **Bug fix:** app tabs could render blank on a full page load (deep link rendered before the catalog loaded, then the relative catch-all redirect looped). Tabs now wait for the catalog and all fallback redirects are absolute. Regression test added.

**Stage 6**
- **Prowlarr tabs** (from new capabilities `has_stats`, `has_linked_apps`): Status (reuses the Servarr status: health with wiki links, update badge, warnings/errors; no disk card), **Indexers**, **Stats**, **Apps**, Logs.
- **Indexers:**
  - Summary (enabled/total, failing, today's queries and grabs).
  - Filters (All/Enabled/Failing/Disabled with counts, protocol), sort, search.
  - Card grid: health pill, protocol and privacy, today's queries/grabs/avg response, and an explanation for failing ones ("paused after failures since…, retries at…").
  - Per-card **Test** and **Test all** with Prowlarr's own failure reasons; enable/disable switch (instant + Undo).
- **Stats:** 7/14/30-day range; 4 charts (queries per day split into successful/failed, grabs per day, average response time, busiest indexers); **Charts/Table** toggle; per-indexer table with success rate; "Who's searching" (user agents).
- **Apps:** last sync status, **Sync now** (confirm + progress toast), app health warnings, and per-app sync level, health (from Prowlarr health), a link to the matching ArrHub integration, and **Test connection** with the reason on failure.
- **Header Actions** for Prowlarr: Sync apps, Run health check.
- **Refactor:** status, logs and commands moved to the shared Servarr base class (Prowlarr reuses them).
- **Fixes found in testing:**
  - The validation-failure parser could crash (500) on a non-list payload; it now handles list, object or plain text.
  - `StatGrid` didn't adapt outside Home widgets (it now provides its own container).
  - Chart y-axis labels were skipped or wrapped.

**Stage 7**
- **Seerr:**
  - Status (generic info sections + update/restart notices).
  - **Requests**: filters with counts (All/Pending/Approved/Processing/Available/Failed), poster cards with title/year, Movie/Series + 4K, seasons, requester and time, request and media status, Approve/Decline (confirmed with before/after), bulk select pending, paging, open in Seerr.
  - **Library** = recently added posters.
  - **Users** & quotas: read-only, no emails.
  - The Home widget now shows titles, and posters at M/L size.
- **Jellyfin / Plex:**
  - Status (info sections: server, library counts, paths; Plex remote access, Plex Pass, update).
  - **Now Playing**: shared StreamCard with poster, progress and times, Direct play / Direct stream / Transcode, HW, quality, bitrate, LAN/Remote, expandable video/audio decisions and "why it's transcoding". Stop/Message (Jellyfin) and Terminate (Plex) only with the toggle.
  - **Library**: library cards with counts (+ episodes), locations, scanning state, Scan, Refresh metadata (confirm), Scan all, and recently added per library.
  - **Tasks**: Jellyfin scheduled tasks with live progress and last result/error; Plex butler tasks; Run now.
  - **Logs** (Jellyfin): log files with the last 400 lines, filter, and error/warning colouring.
- **Merged Now Playing:** new sidebar tool (shown only when Jellyfin or Plex is configured) with a server filter; one failing server never hides the others.
- **Fixes:**
  - `is_lan` used Python's `is_private`, which treats documentation ranges as LAN; it now uses explicit private networks.
  - Library cards had nested interactive elements (a11y); now a select button plus sibling actions.
  - Stream cards no longer stretch their row; "Reported bandwidth" explains Jellyfin's direct-play gap.

- **Stage 8 (cross-app):**
  - Backend `services/crossapp.py` + `routers/crossapp.py`: `GET /api/timeline?type&tmdb&tvdb&imdb&title&year`, `GET /api/search?q`, `GET /api/activity?limit`. Per-app failures come back in `errors[]`; links are built server-side (`href` = ArrHub route, `external` = app web UI).
  - Connector ops: `find_by_ids`, `history_events`, `queue_for`, `activity`, `search` (Sonarr/Radarr via `TimelineMixin`); Seerr `media_detail`/`search`/`activity`; Jellyfin/Plex `find`/`search`/`activity`; qBittorrent/SABnzbd `find_download`/`search`/`activity`; Bazarr `subtitles_for`/`activity`; Proxmox `activity` (`/cluster/tasks`).
  - Frontend: `/timeline` page (vertical stepper, state icon + text label per step, progress bars, ArrHub/app links, full history, partial-data banner), links from the library drawer, Seerr request cards and activity rows; async grouped media search in the command palette; Home "Recent activity" card next to Issues.

- **Stage 9 (Proxmox):**
  - Connector ops: `app_status` (node, PVE version, kernel, CPU model/threads, load, uptime, memory/swap/root disk, storage pools), `guests`, `node_rrd`/`guest_rrd`, `tasks`, `guest_power`, `task_status`. Capabilities `has_power_actions` + `has_tasks`.
  - Routes: `GET /api/apps/{id}/guests` (adds mapped ArrHub apps and `is_arrhub`), `/rrd?timeframe`, `/guests/{vmid}/rrd`, `/power-task?upid`, `POST /guests/{vmid}/power {action}`. Power is 403 unless the integration's `allow_power_actions` is on (and never on a read-only integration); every call is audited as `power.{action}`.
  - ArrHub's own container: a global setting `system:arrhub_guest` (`GET/PUT /api/settings/arrhub-guest`), chosen in the Containers & VMs tab; cleared when that Proxmox integration is deleted. Drives the D24 warning.
  - Frontend tabs: **Status** (node card, CPU/memory/network charts with Hour/Day/Week/Month, storage), **Containers & VMs** (filters, search, mapped-app links, CPU/RAM/disk, expandable per-guest charts, Start/Shutdown/Reboot with plain confirm, before/after state and affected apps, task followed to completion in a toast), **Tasks** (All/Power/Backups/Problems).
  - Integration form: the LXC/VM ID field is now a dropdown of Proxmox guests (falls back to a number field with no Proxmox).
  - **Restart LXC** in mapped app headers when power is enabled (D25).

- **Stage 10 (Bazarr + Lingarr):**
  - Bazarr connector: `app_status` (health + throttled-provider notices), `providers`/`providers_reset`, `profiles`, `wanted` (+ running jobs with progress), `search_subtitle` (one language, validated), `search_all`, `subtitle_history`/`history_stats`, `tasks`/`task_run`, `logs`. Routes `/wanted`, `/subtitle-history`, `/subtitle-stats`, `/providers`, `/profiles`, `POST /providers/reset`, `/subtitles/search`, `/subtitles/search-all` (all audited as `subtitles.*`).
  - Lingarr connector: `jobs`/`job_detail`/`job_action` (cancel/retry/resume/remove), `stats`, `media`, `languages`, `translate` (target checked against Lingarr's list), `tasks`/`task_run`, `log_stream`, `translation_for`, `activity`. Routes `/jobs`, `/jobs/{id}`, `POST /jobs/{id}/{action}`, `/translation-stats`, `/media`, `/languages`, `POST /translate` (audited as `translation.*`).
  - **SSE relay (D26):** `GET /api/apps/{id}/logs/stream`: keepalive ping every 15 s, 30-minute cap, `event: end` / `event: app_error`. The browser never talks to Lingarr. Reuse for Recyclarr output in Stage 11.
  - Timeline: the Translated step now uses Lingarr per title (done / translating with % / failed / pending) with **Translate…** (D27).
  - Frontend: Bazarr tabs Status (providers, profiles) / Wanted / History (chart + table) / Tasks / Logs; Lingarr tabs Status / Translations (filters, details, actions; Cancel and Remove use plain confirm) / Library (Translate…) / Stats / Tasks / Logs (live, pause/resume, level filter). Activity feed shows `translated` events.

- **Stage 11 (Recyclarr / TRaSH, D28–D31):**
  - Connector `recyclarr` (nav "tools", no native web UI, port 7982, Bearer key): `jobs` (newest first, details fetched concurrently, terminal jobs memoized), `job`, `job_results` → normalized per instance and section with `changes[{action create|update|delete, name, details[{field, from, to}]}]`, outcomes, blocked steps and plain-language failures; `start_sync`, `schedule`, `diagnostics`, `instances` (learned), `templates` / `template`, `custom_formats` / `delete_custom_format`, `fetch_summary`, `app_status`, `activity` (`sync` events).
  - Routes: `GET /api/apps/{id}/sync-jobs?limit`, `/sync-jobs/{job}`, `/sync-jobs/{job}/results`, `POST /sync {preview, service?, instances?, preview_job?, changes?}` (read-only only blocks real syncs; audited `trash.preview` / `trash.sync`, the sync linked to its preview and change count), `/schedule`, `/diagnostics`, `/instances`, `/templates`, `/templates/{id}`, `/custom-formats?instance`, `POST /custom-formats/delete` (audited `trash.custom_format_delete`).
  - Alerts: the latest non-preview run that failed / was partly applied / was interrupted raises `trash-sync:{job}` (error or warning) linking to that run in History.
  - Frontend: Tools → **TRaSH Profiles** opens the Recyclarr app (or a setup guide with a compose example and **Add Recyclarr**, which opens the form via `?add=recyclarr`). Tabs **Status** (scope All/Sonarr/Radarr + instance, Preview changes, Sync now → preview → confirm dialog listing every change with before → after, live progress per instance, result; schedule card in words; config problems), **History** (All/Syncs/Previews/Problems, expandable results, skipped runs explained; failed/partial instances open by default), **Templates** (per service, YAML with Copy/Download), **Custom formats** (per instance, delete requires typing the name). Home widget (last sync, next run, problems, Sync now), command palette "Sync TRaSH now", activity feed `sync` events.
  - Fixes found in testing: `AnimatePresence mode="wait"` in `AppShell` remounted the current page whenever app statuses refreshed, wiping in-page state (it could reset any page); removed, keyed `motion.div` kept. Home widget cards navigated to the app on **any** inner click, so inner links/buttons (e.g. Sync now, Retry) were hijacked; the card now ignores clicks on links/buttons.

- **Stage 11b (built-in TRaSH engine, D32–D36):**
  - `services/trash/guides.py`: incremental, verified GitHub download into `/config/trash-guides` (staging dir + atomic swap, last good copy kept when GitHub fails), parsed into a per-service catalog.
  - `services/trash/engine.py`: selection model (profiles with optional groups, extra CFs, score overrides, name override; quality-size set; naming; delete unused), validation incl. TRaSH conflicts, snapshot → plan → apply in Recyclarr's order (CFs, profiles, sizes, naming, deletes). Ports Recyclarr's quality-item organizer and CF matching (stored id, then case-insensitive name). Only CFs ArrHub created or adopted are ever deleted.
  - `services/trash/runs.py`: `TrashRun` table (last 100), runner with per-instance progress, results in the same normalized shape as Recyclarr's (so the Stage 11 views are reused), daily scheduler (default on, 04:00 local; refreshes the guides first, then applies), alerts for failed/partial runs and stale guides.
  - Routes `/api/trash/*`: overview, engine (global: builtin / recyclarr / off; pinned on first save), schedule, guides refresh, catalog, per-instance selection + default profile, jobs/results, sync (`for_sync` previews use the sync's scope). All writes audited.
  - Engine gate: only the selected engine can do real syncs (the Recyclarr route returns 409 otherwise; built-in too). Warnings when Recyclarr's own schedule is still on. The Recyclarr Home widget hides **Sync now** unless Recyclarr is the engine.
  - Frontend: Tools → TRaSH Profiles with the engine switch (confirm + diff) and tabs **Sync** (preview → confirm → sync, schedule card, guide card), **Profiles** (per instance; editor with profile picker, optional groups, required CFs locked, score overrides, size set, naming with preview, conflicts blocking save), **History**.
  - Found in testing: the guide's Radarr profiles carry no size set (suggestion fallback added); the preview behind a Sync confirmation counted read-only instances that the sync then skips (fixed with `for_sync`).
  - Verified: 138 backend tests, 60 frontend tests, E2E `e2e11b` against a fake GitHub serving the real guide JSON and stateful Sonarr/Radarr mocks (sync then re-sync = "already in sync"), regressions e2e11/e2e10.

- **Stage 12 (settings editing, alert rules, Apprise, export/import, D37–D39):**
  - Sonarr/Radarr settings (`connectors/arr_settings.py`, routes `/api/apps/{id}/settings/*`): Media management + Naming (typed fields, known enums as selects; save = fresh GET, merge only the changed keys, PUT), Root folders (add/remove), Download clients / Indexers / Import lists / Connections (forms built from each provider's field schema; secrets replaced by a placeholder and never sent to the browser, kept when unchanged; Test; add from the app's schema; delete), Quality profiles (allowed qualities, cutoff, upgrades, format scores, custom-format score table; TRaSH-managed profiles show a warning). Servarr validation errors (HTTP 400 lists) become a readable 422. Read-only instances: view only, 403 on writes. Audited `settings.*` (secret diffs without values).
  - Alert rules (`alerts:rules`): on/off, "wait" duration (0–1440 min, alert only after the condition lasts that long) and thresholds (disk, host RAM, guest RAM) per rule. Defaults keep Stage 2 behavior.
  - Notifications (`services/notify.py`, `NotificationTarget` table): **built-in Apprise** (library, URLs) or **Apprise API** container (`/notify/{key}` or stateless URLs). Per target: minimum severity, categories, also-on-resolve, on/off. Opened (and optionally resolved) alerts are dispatched with a 15-minute per-target cooldown; last 50 deliveries logged with URLs scrubbed. Optional ArrHub address adds a link to each message. Targets' URLs/keys encrypted, never returned.
  - Export/import (`services/backup.py`, `/api/backup/*`): everything (integrations with credentials, settings, TRaSH choices, rules, targets, the user's preferences), scrypt + AES-256-GCM with the header as AAD, 12+ char passphrase; export and import both require the account password. Import = preview diff → confirm → full restore keeping integration ids. Not included: users, sessions, audit, alert/run history.
  - Frontend: Sonarr/Radarr **Settings** tab (sections, before/after confirm on every save, type-to-confirm deletes); Settings → **Notifications** (rules table, targets with Send test, links address, delivery log) and **Backup**; Appearance: **sidebar section order** (pref `sidebar`) and **per-app accents**; command palette app actions: RSS Sync / Check finished downloads / Sync apps / Run health check per writable app, **Test all indexers** (Prowlarr), **Restart LXC: app** (opens the app's restart confirmation via `?restart=1`; only when power actions are enabled).
  - Verified: 147 backend tests, 64 frontend tests, E2E `e2e12` (stateful Sonarr/Radarr settings mocks; a real Apprise `json://` delivery to a local webhook, including a live "app unreachable" alert with link; export → change → import restoring a deleted app with its working key), regressions e2e11b, e2e11, e2e10, e2e9, e2e8.

- **Installer scripts:** `scripts/proxmox-install.sh` (run on the PVE host: whiptail menu with Default/Advanced settings (storage with free space, bridges, VLAN, DHCP/static, password, SSH keys, Update now helper), summary + confirm; or env + `--yes`; update mode when run inside an installed LXC; downloads the newest debian-12-standard template, creates an unprivileged LXC with nesting+keyctl, waits for network, pushes and runs `install.sh`) and `scripts/install.sh` (any Debian/Ubuntu: Docker via get.docker.com, clone to /opt/arrhub, `.env` with generated secret key and host TZ, optional Watchtower token, pull + up, waits for `/api/health`; re-run keeps `.env`). Tested against stand-in `pct`/`pveam`/`pvesm`/`pvesh` with the real install running in the sandbox; not yet run on a real Proxmox host. Release builds: frontend stage built on `$BUILDPLATFORM` (arm64 `npm ci` hung under QEMU), plus `image.yml` building both architectures on every push.
- **Stage 12b (self-update, D40):**
  - `version.py` (version from the image's `ARRHUB_VERSION`, "dev" for source builds; semver compare incl. prereleases). `services/updates.py`: daily + on-demand check of `GET {github_api}/repos/mousawm/arrhub/releases/latest` (last known release kept on failure), alert rule `arrhub_update` (category `update`, sent to every target regardless of severity filter unless its categories exclude it), Watchtower test (unauthenticated call must be refused) and trigger (POST `/v1/update` with the shared bearer token; quick answers within 4 s = wrong token / unreachable / nothing newer; otherwise "started" while the call continues), pending/last outcome resolved at startup. Routes `/api/system/update` (status, `/check`, `/settings`, `/watchtower/test`, `/apply` — off by default, 403/409 guards), all audited; update state excluded from exports.
  - Packaging: `docker-compose.yml` uses `ghcr.io/mousawm/arrhub:${ARRHUB_TAG:-latest}` (still buildable), label for Watchtower, `watchtower` service in profile `updater` (`--http-api-endpoints update --label-enable --cleanup`). `.github/workflows/ci.yml` (backend ruff + pytest, frontend test + build) and `release.yml` (tag `v*.*.*` → tests → multi-arch image → GitHub release).
  - Frontend: Settings → **Updates** (version, check, notes, daily switch, Watchtower status/test/setup steps, allow switch with confirm, Update now with before/after confirm, waiting dialog that polls `/api/health` and reloads; a dropped connection counts as "restarting"), sidebar **Update: x.y.z** item.
  - Verified with the **real** `nickfedor/watchtower` 1.24.3 and a local registry: release found → alert + Apprise message → "nothing newer yet" path → publish 1.2.0 → Update now → Watchtower replaced the container, ArrHub back on 1.2.0 in ~3 s, page reloaded, settings kept (`e2e13`). Found: the fork deprecates `--http-api-update` (now `--http-api-endpoints update`) and answers GET with 405. 150 backend / 64 frontend tests; e2e12 regression.

- **Stage 13 (Discover, Lists, Brain, Connections, D41–D45):**
  - Backend: `connectors/arr_automation.py` (writes the Brain and Connections need), `services/kv.py`, `sources.py` (TMDB/Trakt clients, encrypted keys, cache), `catalog.py` (charts, search, library status, requests), `lists.py`, `wiring.py` (links, fixes, learned keys, scan), `services/brain/{rules,engine,log}.py` (new tables `brain_actions`, `brain_memory`). Routers `/api/discover`, `/api/lists`, `/api/brain`, `/api/connect`. New rule: subclass `Rule`, declare `needs` and `params`, implement `propose()` + the action; the UI is generated from it.
  - Frontend: `pages/discover/*`, `pages/brain/*`, `ConnectionsPage`, Home Brain strip, sidebar entries with waiting badge, palette "Find … to request". Shared `ui/chip.tsx` and `ui/select.tsx`; older pages still carry their own copies.
  - Verified in a browser against stateful stand-ins (Radarr, Sonarr, qBittorrent, Prowlarr, Bazarr, TMDB, Trakt): scan → add → fix links → request → list sync → Brain on automatic, in dark, light, mobile and right-to-left. **Not yet run against real apps, TMDB or Trakt.**

### 6.2 Remaining stages: scope checklist (from the original brief)

**Stage 4: Manual Import (Sonarr/Radarr)**: ✅ done (kept for reference)
- Browse a path (`GET /api/v3/filesystem?path=` or start from a queue item's `outputPath`/`downloadId`).
- List candidate files: `GET /api/v3/manualimport?folder=…` or `?downloadId=…&filterExistingFiles=true`, showing rejections, series/movie, season/episode, quality, language, release group, size.
- Let the user pick series/movie, episode(s), quality and language per file (lookups via `/series`, `/episode?seriesId=`, `/qualityprofile`/`/qualitydefinition`, `/language`).
- Submit: `POST /api/v3/command {name:"ManualImport", files:[…], importMode:"auto|move|copy"}`.
- Handle "import pending / stuck / blocked" queue items: an **Import manually** action from the Queue row opens Manual Import prefilled with `downloadId`.
- Confirm with diff (files → destination), audit, read-only guard. Tests + E2E.

**Stage 5: Download clients**: ✅ done (kept for reference)
- **qBittorrent:** global speeds chart, torrents table (state, progress, ratio, category, size, ETA, seeds/peers), pause/resume/recheck, delete with or without files (type-to-confirm), alternative speed limit toggle, category filter.
- **SABnzbd:** queue, history, speed, pause/resume (global and per item), speed limit, delete.
- Show the owning *arr app via category with a deep link. Accept `?id=<hash|nzo_id>` from Sonarr/Radarr queue links (already emitted) to highlight the item.

**Stage 6: Prowlarr**: ✅ done (kept for reference)
- Indexers grid (status, enable/disable, Test / Test all), stats charts (queries, grabs, failures, response times), linked apps sync status + trigger sync, health and log errors.

**Stage 7: Seerr + Jellyfin + Plex**: ✅ done (kept for reference)
- **Seerr:** requests with filters (pending/approved/processing/available/failed), approve/decline, titles + posters (TMDB lookups via Seerr `/movie/{id}`, `/tv/{id}`), users and quotas (read-only), recently added. Request details link to the Media Timeline.
- **Jellyfin:** Now Playing (user, device, progress, direct vs transcode, bitrate), stop-playback / send-message (behind toggle), recently added per library, library counts, scheduled tasks + trigger library scan, server info + update availability.
- **Plex:** Now Playing (transcode reason, video/audio decision, HW, local vs remote bandwidth), optional terminate session (Plex Pass, off by default), libraries with counts + scan/refresh per section, recently added, server info (version, platform, update, remote access, transcoder sessions), butler tasks where available.
- Shared views (Now Playing, Timeline "Available") merge Plex and Jellyfin.

**Stage 8: Cross-app**: ✅ done (kept for reference)
- **Unified Media Timeline:** Requested (Seerr) → Grabbed (Prowlarr/*arr history) → Downloading (client, progress) → Imported (*arr) → Subtitles (Bazarr) → Translated (Lingarr) → Available/Watched (Jellyfin/Plex). Match by TMDB/TVDB/IMDb IDs and download hashes/IDs. Omit steps for unconfigured apps.
- **Deep links** everywhere (movie → torrent, subtitles, request, Jellyfin/Plex item).
- **Global search** across configured apps with grouped results, in the command palette.
- **Home activity feed:** merged, time-ordered events (grabbed, imported, subtitle downloaded, request approved, started playing, LXC restarted).

**Stage 9: Proxmox**: ✅ done (kept for reference)
- Node overview (CPU, RAM, load, uptime, storage pools).
- All LXCs/VMs with CPU/RAM/disk/network and **RRD charts**.
- Start / shutdown / reboot (no hard stop, no node power): **disabled by default**, enabled per integration, plain confirm (D22–D24). Recent tasks/backups.
- **LXC/VM ID dropdown** in each integration's form (replaces the text field). Restart button in mapped app headers when power actions are enabled.
- Document minimal permissions (already in README).

**Stage 10: Bazarr + Lingarr**: ✅ done (kept for reference)
- **Bazarr:** status/health/system tasks, Wanted (movies/episodes) with Search / Search all, history, provider status, language profiles.
- **Lingarr:** per verified API (§4). Status, translation jobs/queue (active, history, cancel/retry/resume/remove), statistics, trigger translation, schedule jobs, live logs (SSE). Unsupported features show "Not supported by Lingarr API" + Open Lingarr. Verify DTO field names against a live instance first.

**Stage 11: Recyclarr / TRaSH**: ✅ done (scope revised by D28–D31)
- Recyclarr 9 in its own LXC, used through its API (not bundled). Config stays in Recyclarr's config folder; no YAML editor or config import (the API can't write config). Starter templates with Copy instead.
- Preview, Sync all / per service / per instance, with preview → confirm. Live per-instance progress from job polling (Recyclarr has no output stream, so no SSE terminal), run history with full results, schedule and next run (owned by Recyclarr).
- Home widget: last sync, result, next run, Sync now. Failed or partial runs become alerts. Custom formats per instance with delete.

**Stage 12: Settings & alerting**: ✅ done (kept for reference)
- App-settings editing for Sonarr/Radarr: Media Management, Download Clients, Indexers, Root Folders, Naming (forms from API field schemas); Profiles & Custom Formats (quality profiles + custom format scores table).
- Alert rules engine (thresholds + durations: disk > 85%, LXC RAM > 90%, indexer failing > 1 h, import stuck > 30 min, …).
- **Apprise** targets (Telegram, Discord, email, ntfy; check Notifiarr).
- Settings export/import as an **encrypted file**.
- Appearance: sidebar section order, accent overrides.
- Command palette app actions ("Sync TRaSH", "Test all indexers", "Restart LXC: radarr", "RSS Sync Sonarr").

---

## 7. Open items / follow-ups
- Stage 13: re-verify against live TMDB, Trakt and real *arr apps (hosts not reachable from the sandbox). SABnzbd isn't covered by the cleanup and storage rules (usenet has no seeding).
- D1–D4 and D13–D25 approved by the owner (D13, D14, D16, D17, D19, D20, D21 confirmed after Stage 8: keep current behavior).
- Add **Alembic migrations** before the first schema change to an existing table.
- Queue "time left" shows `0m` for completed items. Consider "–".
- Manual Import: no interactive "reprocess" of a single file and no episode auto-suggest by filename when Sonarr can't parse it. Revisit if needed.
- Docker Hub rate limits (429) hit the sandbox build intermittently. Stage 4 image was built with the prebuilt-frontend fallback; the lockfile is unchanged since Stage 3, whose full build succeeded.
- Starlette TestClient deprecation warning (`httpx2`). Harmless; revisit when upgrading.
- Verified against real Sonarr/Radarr (linuxserver images, Forms auth on): `/MediaCover/...` ignores the API key and redirects to `/login`; `/api/v3/mediacover/{id}/{file}` serves the same files with `X-Api-Key`. The image proxy now uses the API route (posters were blank on real installs; mocks hadn't modelled the redirect).
- Secret fields (app API keys/tokens) are plain text inputs masked with CSS plus password-manager ignore attributes, so Bitwarden/1Password/etc. don't treat the app form as a login; falls back to type=password where CSS masking isn't supported.
- Self-update: no release has been published yet (first tag `v1.0.0` pending owner); GHCR package must be made public once. CI workflows not yet observed running on GitHub.
- Accessibility pass (WCAG AA contrast audit, focus order in dialogs) before release.
- Recyclarr: DTO field names come from the v9.0.0 OpenAPI document; re-verify against a live instance. Instances only appear after their first job (no instance-list endpoint).
- Built-in TRaSH: Sonarr v5's per-profile quality sizes aren't handled (v4 global definitions only). Recyclarr's `reset_unmatched_scores` "except" lists and `min_format_score` overrides aren't exposed. Needs outbound HTTPS to api.github.com and raw.githubusercontent.com from the ArrHub LXC.
- Stage 12: Sonarr/Radarr settings cover the areas in D39; host/UI/security config, metadata, delay profiles, release profiles and custom-format *specifications* stay in the app (Open native UI). Connections/import-list forms are generic (schema-driven), so a few exotic field types may show as plain text.
- Apprise delivery needs outbound access from the ArrHub LXC to each service (or to the Apprise API container). Notifiarr: use its Apprise URL (`notifiarr://`) if wanted (D7).
- Recyclarr results: an instance with problems but no changes shows "No changes" in its header; the problem is visible once expanded (it opens by default). Consider a problem count in the header.

---

## 8. Development & verification workflow

### Local commands
```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/pytest
```
```bash
cd frontend && npm ci && npx tsc -b && npm test && npm run build
```
```bash
cp .env.example .env   # set ARRHUB_SECRET_KEY
docker compose up -d --build
```

### Per-stage definition of done
1. Backend tests (`pytest`) + lint for undefined names (`ruff --select F,E9`).
2. Frontend `tsc -b` + `vitest`.
3. Docker image builds; `docker compose up` reports **healthy**.
4. Playwright E2E against **mock apps** (stateful fakes of each API on the Docker bridge gateway, e.g. `172.18.0.1:<port>`), with screenshots reviewed in dark, light and mobile.
5. README + **this plan.md** updated, then commit + push to the working branch.

### Cloud sandbox quirks (Claude Code session, not the owner's LXC)
- `dockerd` is not running by default: start it with `dockerd > /tmp/dockerd.log 2>&1 &`.
- Container builds need the sandbox CA: use a scratch copy of the Dockerfile with `COPY --from=ca ca-bundle.crt` + `PIP_CERT` / `NODE_EXTRA_CA_CERTS`, built with `--network host --build-context ca=/root/.ccr`. **The repo Dockerfile stays clean.**
- Docker Hub can rate-limit (429). Fallback: build the frontend locally (`npm ci && npm run build` from the lockfile) and use a scratch Dockerfile with `FROM scratch AS frontend` + `--build-context fe=frontend/dist`.
- GitHub raw/API for third-party repos is blocked from the shell. Use the web-fetch agent to read external docs/source.
