# ArrHub

A self-hosted control center for a homelab media stack (Sonarr, Radarr, Prowlarr, Bazarr, Lingarr, Seerr, Jellyfin, Plex, qBittorrent, SABnzbd) and the Proxmox host it runs on.

ArrHub runs as one Docker container inside **its own Proxmox LXC** and talks to every app **over the LAN by IP:port**, through each app's HTTP API. It doesn't need shared Docker networks, container hostnames, or access to another app's files.

All configuration happens in the web UI (**Settings**). There are no config files to edit. An app appears in the sidebar and on Home only after you add it, under **Settings → Integrations** or with **Connections → Find my apps**.

On top of managing each app, ArrHub ties them together: **[Discover](#discover-find-it-request-it)** to find and request, the **[Brain](#brain-your-apps-working-as-one)** to handle the chores between apps, and **[Connections](#connections-set-up-in-minutes)** to find and link them.

> **Build status: all 12 stages complete.** ArrHub includes the app shell, authentication, Settings → Integrations, the dynamic sidebar, a live **Home** dashboard (summary strip, per-app widgets, customizable layout), a basic **Notifications Center**, full **Sonarr/Radarr tabs** (status, queue, library, logs, actions), **Manual Import**, the **qBittorrent / SABnzbd** download client tabs, **Prowlarr** (indexers, stats, linked apps), **Seerr** (requests, users) and **Jellyfin / Plex** (Now Playing, libraries, tasks) with a combined **Now Playing** page, the cross-app **Media Timeline** with global search and a Home activity feed, **Proxmox** (node and guest monitoring, charts, opt-in power actions), and **Bazarr / Lingarr** (wanted subtitles, history, providers, translation jobs, on-demand translation, live logs), **TRaSH Guides sync** (built in, or through Recyclarr), **Sonarr/Radarr settings editing**, configurable **alert rules** with **Apprise** delivery, and an **encrypted settings export/import**. See the [Roadmap](#roadmap).

### Home and Notifications at a glance
- **Needs attention:** every current problem in one list, worst first, with a button that takes you to the fix. A problem that several apps report (the same failing indexers, the same full disk) is one line. It also shows problems whose alert rule is off, and says so; turn that off in Settings → Home. The numbers beside your apps in the sidebar count the same problems.
- **Summary strip:** stack health, combined download speed with how many downloads run and wait, now playing (Jellyfin + Plex), pending Seerr requests, and the lowest free storage across Proxmox pools and the *arr root folders that hold media. An item only appears when an app that provides it is configured.
- **Widgets:** one per enabled app, with key stats, a status dot, version, response time, and the mapped LXC's CPU/RAM when you set a Proxmox ID on the integration. Click **Customize** to drag, resize (S/M/L) or hide widgets. The layout is saved to your account, and **Reset layout** lives in Settings → Home.
- **Data source:** everything comes from ArrHub's background poller cache, so opening Home never calls your apps directly. Heavy lists (full movie/series libraries, Plex section counts) are re-read at most every 5–10 minutes.
- **Notifications Center:** collects connection failures, *arr health warnings, blocked or failed imports, failing indexers, missing subtitles, pending requests, disks over 85% and RAM over 90% (node and LXC). It also flags dependencies, e.g. "Radarr can't search: Prowlarr offline". You can acknowledge, snooze (1 h to 1 week) or filter alerts. Resolved alerts stay in History for 14 days. Rules, thresholds and Apprise delivery are configured in *Settings → Notifications*.

---

### Discover: find it, request it
- **Browse** what's trending, popular and coming to cinemas, filter by genre, or search any movie or show. Every title shows whether you already have it, have part of it, or it's downloading.
- **Request with one click.** Requests go to Seerr if you have it, otherwise straight to Radarr and Sonarr, with the quality profile and folder you use most (change this in *Discover → Settings*). For shows you can pick seasons. `Ctrl K`, a title, and **Find "…" to request** works from any page.
- **Lists:** paste a public Trakt list, watchlist or chart, or a TMDB list, and choose what happens with its titles. Filter by rating and year either way, and switch whenever you like.
  - **Request automatically:** new titles are requested a few at a time. A preview shows exactly what will be requested before you add the list. Each title is handled once: if you delete it later, the list doesn't bring it back.
  - **I'll pick:** nothing is requested on its own. Open the list, see what you already have, and request what you want.
- **Keys:** charts need a free [TMDB API key](https://www.themoviedb.org/settings/api), or Seerr. Trakt lists need a free Trakt Client ID. Without either, searching still works through your own apps. Keys are encrypted and never sent to the browser.

### Brain: your apps, working as one
The Brain checks every 5 minutes and handles the chores between apps. Each rule is **Off**, **Ask me** (shows what it would do and waits for you) or **Automatic**. Out of the box nothing happens without your OK.

| Rule | What it does | Default limits (all adjustable) |
|---|---|---|
| Remove finished torrents | Deletes a torrent and its files once Sonarr/Radarr has imported it and it has seeded enough | Ratio 1 **or** 7 days; private trackers kept |
| Replace stuck downloads | Gives up on torrents that make no progress, blocklists the release and searches for another | 12 h, or 2 h without metadata |
| Clear dead imports | Replaces fakes and empty downloads, lets go of ones you already have in better quality | After 3 h |
| Search all missing | Has Radarr and Sonarr search for everything missing at once, on a schedule. Off until you turn it on | Every 7 days |
| Keep looking for missing titles | Searches a few titles at a time so indexers aren't flooded | 5 per app every 6 h |
| Find subtitles, then translate | Asks Bazarr first; what still can't be found is translated by Lingarr | Translate after 24 h |
| Pause downloads when the disk is nearly full | Pauses torrents when the download disk or a folder that holds your media runs low, and resumes the same ones when there's room | Below 25 GB free |
| Show new imports in your player | Asks Plex/Jellyfin to scan after an import | Off |

- **Safety:** a torrent is only removed if an app's own history says it was imported. Files another torrent still uses are kept, and your library files are never touched. Everything is checked again right before it happens. Read-only apps are never changed, and a rule does at most 25 things per check.
- **Never touch:** protect torrents by qBittorrent tag (`keep` by default), category or tracker.
- **Seeding** shows every finished torrent and exactly why it can go or has to stay. **Log** shows everything the Brain did, and why.

### Connections: set up in minutes
- **Find my apps** scans your own network for known apps and fills in the form for you. It only opens their start pages and never sends a password. When an app you already added knows another app's API key (Bazarr knows Sonarr's and Radarr's), ArrHub can use it, so there's nothing to copy.
- **How they work together** checks the links between apps: indexers (Prowlarr), download clients, subtitles (Bazarr), requests (Seerr) and hardlinks. **Fix** sets up what's missing after you confirm.

---

### Sonarr & Radarr tabs
- **Status:** health checks with wiki links, system info, an update-available badge, disk space (media disks marked), and recent warnings and errors with expandable stack traces. The **Logs** tab shows the latest 200 entries with level and text filters.
- **Queue:** filter by *Downloading / Needs attention / Importing / Waiting*, search, sort, expand a row for status messages, output path and download ID, and select rows for bulk actions:
  - **Grab now** for delayed releases.
  - **Blocklist & search again** to reject a bad release and look for another one.
  - **Remove**, optionally deleting the download from the client.
  The client name opens that exact download in the qBittorrent/SABnzbd tab, if that client is configured in ArrHub.
- **Library:** virtualized poster grid or list (thousands of items stay smooth), search, filters (monitored, missing, complete, continuing/ended), and sorting. Click a title to open a drawer with seasons, file and quality details, links to TMDB/IMDb/TVDB, and **Search / Refresh / Rescan / Monitor** actions.
- **Actions menu** in the header: RSS Sync, Search missing, Search cutoff unmet, Refresh/Rescan all, and Check finished downloads. A toast follows each command until it finishes.
- **Write safety:**
  - Every write action asks for confirmation with a before/after summary.
  - Deleting or removing something means holding the button down for a second, everywhere in ArrHub. Every write action is recorded in the audit log.
  - Setting an integration to **Read-only** hides all write controls and is also enforced by the server.
- **Manual Import:**
  - **Scan** a download or a folder as Sonarr/Radarr see it, and what was found opens right under that line. **Import manually** in the Queue does the same there. Download folders and root folders are offered as shortcuts.
  - Each file shows why it was rejected. Match it to a series and episodes (or a movie), quality and languages, singly or in bulk, then choose Auto, Move or Copy.
  - ArrHub only submits files that came from a recent scan.
- **LXC mapping:** pick the app's Proxmox container from a dropdown in its integration settings. The tab header then shows that container's live CPU and RAM, plus a **Restart LXC** button if power actions are enabled for Proxmox.

### qBittorrent & SABnzbd tabs
- **Live view:** a speed chart, client limits, and status filters with counts (downloading, seeding, stalled, paused, errored…), plus category filter, search, and a sortable table that stays fast with thousands of torrents.
- **Quick controls apply instantly, with Undo:**
  - qBittorrent: alternative speed limits, pause/resume all.
  - SABnzbd: pause the whole queue, speed limit presets (75/50/25%).
  - Pausing or resuming single items.
- **Actions:** recheck and reannounce (qBittorrent), retry failed jobs and clear history (SABnzbd), and remove, with or without the files. You hold the button down to remove.
- **Ownership:** each download shows which Sonarr/Radarr instance owns it (read from that app's own download-client settings). Clicking the client in a Sonarr/Radarr queue opens the exact torrent or NZB, highlighted.
- Works with qBittorrent 4 and 5 (the API renamed pause/resume to stop/start in v5).

### Prowlarr tabs
- **Indexers:** each indexer as a card with health, protocol, privacy and today's queries, grabs and response time. Failing indexers explain why and when Prowlarr will retry them. **Test** one or **Test all** to see Prowlarr's exact failure reason, and enable or disable an indexer instantly (with Undo).
- **Stats:** queries (successful vs failed), grabs and response time per day over 7, 14 or 30 days, the busiest indexers, and which apps are searching. Every chart has a table view.
- **Apps:** see which Sonarr/Radarr instances Prowlarr feeds, their sync level and health, open them in ArrHub, test the connection, and **Sync now**.
- Testing indexers or apps changes nothing, so it also works in read-only mode.

### Seerr, Jellyfin & Plex
- **Seerr requests:**
  - Poster cards with title, year, season(s), 4K and the requester.
  - Filter by Pending, Approved, Processing, Available or Failed, and **approve or decline** one at a time or in bulk.
  - Users and quotas are shown read-only, along with recently added titles.
  - Posters come from TMDB, fetched by ArrHub's backend so your browser never contacts TMDB. Point `ARRHUB_TMDB_IMAGE_BASE` elsewhere if you need a mirror.
- **Now Playing:**
  - Each stream shows who's watching what and on which device, with progress.
  - It shows **Direct play / Direct stream / Transcode** (with hardware acceleration), quality, bitrate, LAN vs remote, and *why* it's transcoding.
  - **Tools → Now Playing** merges every Jellyfin and Plex server into one view.
  - Stopping a stream or messaging a viewer only appears after you turn on *Allow stopping playback* (Jellyfin) or *Allow terminating sessions* (Plex) for that integration.
- **Libraries:** item and episode counts, folders, and recently added. **Scan** a library (or all of them) or refresh its metadata.
- **Tasks:** run Jellyfin scheduled tasks (with live progress and the last result) or Plex maintenance tasks on demand.
- **Status:** versions, available updates, Plex remote access and Plex Pass, plus Jellyfin log files with a filter.

### Media Timeline, search & activity
- **Media Timeline:** follow one movie or episode across the whole stack: requested (Seerr) → added → grabbed (indexer) → downloading (qBittorrent/SABnzbd) → imported → subtitles (Bazarr) → translated (Lingarr) → available (Jellyfin/Plex). Each step has an icon and a text label, and links into ArrHub or the app. If an app is offline, the step shows as unknown with a banner instead of breaking the page.
- **Media journey:** what needs you, what's on its way, and what arrived in the last 21 days, in that order. A download that can't be imported, or a grab that never arrived, goes to **Needs attention**. When a download is an upgrade of something you already have, it says so, names the file it replaces and follows its own steps: on disk, new release, download, replace file. Open a title to see whether it's ready to watch, which step it's at, and fix it right there: approve a request, import by hand, block a release and search for another, pause or resume a download, retry a translation, or request a title you don't have yet. The **Movies** and **Shows** tabs list your whole library with what each title has and misses. **Search all missing** starts a search for every missing movie and episode in all your Radarr and Sonarr apps at once, after showing you how many there are.
- **Manage a title:** the **⋯** menu on a poster shows what that title is missing and how to get it. **Manage** in that menu, or on the title's journey, opens a panel with its quality profile, whether it's monitored, and a switch for each season, including seasons where only some episodes are monitored. You see every change before it's saved. Search, refresh and rescan are there too.
- **Choose a release:** see every release your indexers have for a movie, a season or one episode, and pick one yourself. Each one shows its quality, size, age, indexer, seeders, languages and custom format score. What Radarr or Sonarr would skip is listed apart with its own reasons, and can still be downloaded after you confirm it. It's on the title's journey and in **Manage**. For a longer anime season, or the specials, you pick one episode: Sonarr would search for every episode in turn, which can use up its memory.
- **Replace a bad file:** for a movie or an episode that is broken, mislabelled or in the wrong language. ArrHub looks up which release the file came from, deletes the file, blocks that release and has Radarr or Sonarr search for another one. If the release isn't known, it says so before anything is deleted.
- **Delete a title everywhere:** **Delete** on a title's journey takes it out of every app at once: its downloads in qBittorrent and SABnzbd, its files and entry in Radarr or Sonarr, its requests in Seerr, and Jellyfin's entry. You see the full list first, with what stays and why, and nothing goes until you hold the button down. A title is only matched by its TMDB, TVDB or IMDb id, a download that also holds another title is kept, and read-only apps are left alone.
- **Delete only the files:** delete a movie's file, or the files of one episode, a season or a whole show, from **In your library** on its journey. The title stays in Radarr or Sonarr. You see every file that goes, and you choose whether it may be downloaded again.
- **Upload subtitles in bulk:** pick or drop the subtitle files of an episode, a season or a whole show on its journey, and ArrHub hands them to Bazarr. Each file is matched to its video by name, season and episode, or absolute number, and its language is read from the name or the text. You see which video every file goes with and can correct it before anything is sent. **Only send what's missing** is on by default, so a subtitle you already have is never replaced unless you ask for it. Movies take several languages at once.
- **Why something is wrong:** wherever ArrHub shows a problem, it says why in plain words, what to do about it, and what the app itself said. That covers stuck imports, failed and stalled downloads, failing indexers, paused subtitle providers, failed requests, translations and tasks, and apps that can't be reached. Notifications carry the reason too. A queued download says what it's waiting for: its place in line, the client's limit, and whether anyone has the full file. A message ArrHub doesn't recognise is shown as the app wrote it.
- **Statistics** (Tools → Statistics), without any media server plugin:
  - **Everyone** and **Per person**: watch time, movies and episodes watched, the most watched titles, the hours people watch, direct play against transcoding, and devices, for the last 7, 30 or 90 days or all time. Only admins see who watched what.
  - **Library**: what's on disk and where, quality, titles added and downloads per month, missing subtitles, what nobody has ever watched (biggest first), and how many requests were watched.
  - ArrHub times what plays from the moment it's installed and keeps that history itself. For the time before, it uses what the media server remembers. Jellyfin only keeps the last time each person watched a title, so older plays can be missing, and the page says so. The watch history isn't part of the settings export, and it's deleted when you remove the media server from ArrHub.
- **Global search:** the command palette (`Ctrl K`) searches titles across every configured app, grouped by app.
- **Recent activity** on Home: grabs, imports, subtitles, approved requests, playback starts and LXC power events, newest first.

### Proxmox
- **Status:** node CPU, memory, root disk, uptime and load, storage pools (inactive and shared pools flagged), and CPU / memory / network charts for the last hour, day, week or month.
- **Containers & VMs:** every LXC and VM with status, CPU, RAM, disk and the ArrHub apps mapped to it. Filter, search, and expand any guest to see its own charts. Tell ArrHub which container it runs in, so it can warn you before an action takes ArrHub itself offline.
- **Power actions (off by default):** Start, Shutdown (graceful) and Reboot only. No hard stop and no node power. Turn on *Allow LXC/VM power actions* in the Proxmox integration first; the server refuses power calls until you do. Each action asks for confirmation, shows the before/after state and the affected apps, follows the Proxmox task to completion, and is recorded in the audit log.
- **Tasks:** recent Proxmox tasks, filterable by power, backups, or problems.

### Bazarr & Lingarr
- **Bazarr Status:** health warnings, provider status (with **Reset throttled providers**), and language profiles.
- **Wanted:** missing subtitles for episodes and movies, one **Search** button per missing language, or **Search all**. Bazarr runs searches as background jobs; their progress shows above the list.
- **History:** downloaded, upgraded, synced and translated subtitles, with a chart (or table) of activity over time.
- **Tasks & Logs:** Bazarr's scheduled tasks with next run and **Run now**; logs newest first with a level filter.
- **Lingarr Translations:** every translation job with its status as text, progress, errors and a step-by-step history. Cancel, Retry, Resume or Remove depending on status.
- **Translate on demand:** from Lingarr's **Library** tab or the **Translated** step of the Media Timeline. Pick a target language; Lingarr finds the source subtitle itself.
- **Stats, Tasks and live Logs:** translation totals and per-day chart, Lingarr's scheduled jobs, and a live log stream you can pause. The stream is relayed by the ArrHub backend, so your browser never connects to Lingarr directly.

### TRaSH Profiles
- **Built-in TRaSH engine:** pick TRaSH quality profiles, optional custom-format groups, score overrides, quality sizes and naming per Sonarr/Radarr; ArrHub applies them itself, daily or on demand, with no Recyclarr needed.
- **Or Recyclarr:** one switch hands TRaSH syncing to your Recyclarr 9 server instead (Stage 11 views: history, templates, custom formats).
- Every sync previews first and lists each change before anything is written.

### Settings, alerts and backup
- **Edit Sonarr/Radarr settings in ArrHub:** media management, naming, root folders, download clients, indexers, import lists, connections and quality profiles with custom-format scores. Every save shows a before/after table first.
- **Alert rules:** turn rules on or off, set thresholds (disk, RAM) and a "wait" so short blips stay quiet.
- **Notifications through Apprise** (Telegram, Discord, ntfy, email and 100+ more), built in or via your own Apprise API container, with test, filters and a delivery log.
- **Encrypted export/import** of everything, with a preview of every change before restoring.
- Sidebar section order, per-app accent colors, and app actions in the command palette (RSS Sync, Test all indexers, Restart LXC).
- **Update notices** for ArrHub itself, and an optional one-click **Update now** (via Watchtower).

> Project plan, decisions log and stage-by-stage scope: see [plan.md](plan.md).

## Contents
0. [Quick install (Proxmox)](#quick-install-proxmox)
1. [Create the ArrHub LXC on Proxmox](#1-create-the-arrhub-lxc-on-proxmox)
2. [Install and start ArrHub](#2-install-and-start-arrhub)
3. [Network: static IPs and reachability](#3-network-static-ips-and-reachability)
4. [Where to find each API key / token](#4-where-to-find-each-api-key--token) (and [TRaSH Guides sync](#trash-guides-sync))
5. [Proxmox API token with minimal permissions](#5-proxmox-api-token-with-minimal-permissions)
6. [Updating ArrHub](#6-updating-arrhub)
7. [Backup and restore](#7-backup-and-restore)
8. [Security model](#8-security-model)
9. [Development](#9-development)
10. [Roadmap](#roadmap)

---

## Quick install (Proxmox)

On the **Proxmox host shell** (Datacenter → your node → **Shell**), run:
```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mousawm/ArrHub/main/scripts/proxmox-install.sh)"
```
A menu opens (arrow keys, Space and Enter):
- **Default Settings**: 2 cores, 1 GB RAM, 512 MB swap, 8 GB disk, DHCP, a generated root password.
- **Advanced Settings**: choose the container ID, hostname, root password, CPU/RAM/swap/disk, storage (with free space shown), bridge, VLAN, DHCP or a static IP and gateway, the ArrHub port, the optional **Update now** helper, and whether to copy the host's SSH keys.

You see a summary and confirm before anything is created. The script then downloads the newest Debian 12 template, creates an unprivileged container (with *nesting* and *keyctl*, starts on boot, tagged `arrhub`), installs Docker and ArrHub with a fresh secret key, and prints the address and root login. Open the address and create your admin account.

- **Update later:** run `arrhub-update` inside the container, or run the same command inside it (it detects the existing install). Or use *Settings → Updates* in ArrHub.
- **Unattended:** set variables such as `CTID=150 IP=192.168.1.50/24 GATEWAY=192.168.1.1` and add `--yes` (the full list is at the top of the script).
- **Existing Debian/Ubuntu LXC or VM:** run this **inside** it instead:
```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/mousawm/ArrHub/main/scripts/install.sh)"
```
Both scripts are short enough to read before running, and re-running `install.sh` keeps your `.env`. Prefer to do it by hand? Follow §1 and §2 below.

## 1. Create the ArrHub LXC on Proxmox

Recommended size: **1–2 vCPU, 1 GB RAM, 8 GB disk**, Debian 12, unprivileged.

**Using the web UI:** Datacenter → your node → **Create CT**
- *General:* hostname `arrhub`, keep **Unprivileged container** checked, set a root password or SSH key.
- *Template:* `debian-12-standard` (download it first under *local → CT Templates → Templates* if needed).
- *Disks:* 8 GB. *CPU:* 2 cores. *Memory:* 1024 MB, swap 512 MB.
- *Network:* bridge `vmbr0`, **IPv4 static** (e.g. `192.168.1.50/24`, gateway `192.168.1.1`), or DHCP with a reservation (see §3).
- Finish without starting, then open **Options → Features** and enable **nesting** and **keyctl** (Docker needs both in an unprivileged LXC).

**Or, from the Proxmox host shell:**
```bash
pct create 150 local:vztmpl/debian-12-standard_12.7-1_amd64.tar.zst \
  --hostname arrhub --cores 2 --memory 1024 --swap 512 \
  --rootfs local-lvm:8 --unprivileged 1 --features nesting=1,keyctl=1 \
  --net0 name=eth0,bridge=vmbr0,ip=192.168.1.50/24,gw=192.168.1.1 \
  --onboot 1 --start 1 --password
```
(`--password` asks for the container's root password. Without it root has no password and you can only get in with `pct enter 150`.) (Adjust the template file name to what `pveam list local` shows, and the ID/IP to your network.)

## 2. Install and start ArrHub

Inside the LXC (`pct enter 150` or SSH), install Docker:
```bash
apt update && apt install -y ca-certificates curl git
```
```bash
curl -fsSL https://get.docker.com | sh
```
```bash
docker compose version
```

Get ArrHub and create your `.env`:
```bash
git clone https://github.com/mousawm/ArrHub.git /opt/arrhub && cd /opt/arrhub
```
```bash
cp .env.example .env
```
```bash
sed -i "s|^ARRHUB_SECRET_KEY=.*|ARRHUB_SECRET_KEY=$(openssl rand -base64 48 | tr -d '\n')|" .env
```

Start ArrHub (downloads the published image):
```bash
docker compose pull && docker compose up -d
```
Prefer to build from source instead? `docker compose up -d --build` (that copy reports version "dev" and can't tell which release it matches).

Open `http://<arrhub-ip>:8765`. On first run you create the admin account, then land on Home with an **Add your first app** button.

`.env` holds bootstrap settings only:

| Variable | Default | Purpose |
|---|---|---|
| `ARRHUB_PORT` | `8765` | Host port |
| `TZ` | `Asia/Amman` | Timezone |
| `PUID` / `PGID` | `1000` | Owner of `./config` on the host; the app runs as this non-root user |
| `ARRHUB_SECRET_KEY` | (required) | Encrypts stored API keys/tokens at rest. **Keep it safe; if it changes, stored credentials can't be decrypted and you have to re-enter them.** |
| `ARRHUB_COOKIE_SECURE` | `false` | Set `true` when served over HTTPS behind a reverse proxy |
| `ARRHUB_TAG` | `latest` | Pin a release (e.g. `1.2.0`) instead of following the latest |
| `WATCHTOWER_HTTP_API_TOKEN` | (empty) | Only for the optional **Update now** button (see [§6](#6-updating-arrhub)) |

Persistent data lives in `./config` (`arrhub.db`, SQLite). The container has a health check on `/api/health`, so `docker ps` shows `healthy`.

## 3. Network: static IPs and reachability

ArrHub stores each app as `IP:port`, so every app LXC needs a **stable address**:
- Give each LXC a static IP in its Proxmox network settings, **or** create a DHCP reservation for each LXC's MAC address on your router. (Find the MAC under *CT → Network*.)
- Do the same for ArrHub's own LXC.

Check reachability **from the ArrHub LXC** before adding an app:
```bash
curl -s -o /dev/null -w "%{http_code}\n" http://192.168.1.21:8989/api/v3/system/status
```
`401` means reachable (no key sent). A timeout or `000` means a network or firewall problem.

Firewall notes:
- If the **Proxmox firewall** is enabled on an app's LXC, allow inbound TCP on that app's port from ArrHub's IP (*CT → Firewall → Add*).
- Check any firewall inside the app's LXC (`ufw`, `nftables`).
- qBittorrent: if you enabled *Bypass authentication for clients in whitelisted IP subnets*, include ArrHub's IP, or enter the Web UI username and password in ArrHub.
- Outbound: the built-in TRaSH engine needs HTTPS (443) from ArrHub to `api.github.com` and `raw.githubusercontent.com`, and update checks need `api.github.com`. Discover and lists need `api.themoviedb.org` (with a TMDB key), `api.trakt.tv` (with a Trakt key) and, for posters, `image.tmdb.org` and `artworks.thetvdb.com`. Without a key, the first two are never contacted.
- Proxmox API: port **8006** on the host, HTTPS with a self-signed certificate by default. Leave **Verify TLS** off unless you installed a trusted certificate.

When a test fails, ArrHub tells you which of these went wrong: **unreachable**, **timed out**, **TLS error**, **invalid credentials**, **API not found** (usually a wrong URL base), or **unexpected response** (wrong app or port).

## 4. Where to find each API key / token

Every credential field in ArrHub has a **"Where do I find this?"** tooltip. In summary:

| App | Default port | Credential | Where |
|---|---|---|---|
| Sonarr | 8989 | API key | Settings → General → Security → API Key |
| Radarr | 7878 | API key | Settings → General → Security → API Key |
| Prowlarr | 9696 | API key | Settings → General → Security → API Key |
| Bazarr | 6767 | API key | Settings → General → Security → API Key |
| Lingarr | 9876 | API key (optional) | Generate one in Lingarr's settings (authentication section). Not needed if you turned authentication off during Lingarr's onboarding |
| Seerr | 5055 | API key | Settings → General → API Key |
| Jellyfin | 8096 | API key | Dashboard → Advanced → API Keys → **+** (name it `ArrHub`) |
| Plex | 32400 | X-Plex-Token | In Plex Web: any item → ⋯ → **Get Info → View XML**; copy the `X-Plex-Token=` value from the URL. Or read `PlexOnlineToken` in the server's `Preferences.xml`. |
| qBittorrent | 8080 | Username / password | Tools → Options → Web UI → Authentication |
| SABnzbd | 8080 | API key | Config → General → Security → **API Key** (not the NZB key) |
| Proxmox VE | 8006 | API token | See §5 |
| Recyclarr 9+ | 7982 | API key | The `RECYCLARR_API_KEY` environment variable you set on the Recyclarr container (32+ characters). See [TRaSH Guides sync](#trash-guides-sync) (only for the Recyclarr engine) |

If an app runs under a sub-path (e.g. behind a reverse proxy at `/sonarr`), put that in **URL base**.

### TRaSH Guides sync

**Tools → TRaSH Profiles** has one engine switch for the whole install:

- **Built-in (default):** ArrHub downloads the [TRaSH Guides](https://github.com/TRaSH-Guides/Guides) data from GitHub and applies it to Sonarr/Radarr itself. No extra LXC needed.
- **Recyclarr:** use your own Recyclarr 9 server (below). Pick this if you already maintain Recyclarr configs.
- **Off.**

Only the selected engine can sync, so the two never overwrite each other. Switching changes nothing in Sonarr/Radarr.

#### Built-in engine
1. Open **TRaSH Profiles → Sync** and click **Download now** (ArrHub also does this on its own at startup and daily). It needs outbound HTTPS from the ArrHub LXC to `api.github.com` and `raw.githubusercontent.com`. Only changed files are downloaded, each one checked against GitHub's hash; if GitHub can't be reached, ArrHub keeps using its last good copy.
2. **Profiles** tab → choose a Sonarr/Radarr → **Choose TRaSH profiles**: add TRaSH quality profiles (optionally rename them), tick optional custom-format groups, override any score, pick the quality-size set and naming. Conflicting formats (per TRaSH) are blocked with a reason.
3. **Sync** → **Sync now** previews first and lists every change (custom formats, scores, profiles, sizes, naming); nothing is written until you confirm.
4. **Daily automatic sync** (on by default, 04:00 in ArrHub's time zone) refreshes the guides and applies your saved choices. A failed or partly applied run raises an alert linking to it in **History**.

ArrHub only deletes custom formats it created or adopted, and only if *Remove custom formats ArrHub added that you no longer use* is on. Your own custom formats are never touched. A read-only Sonarr/Radarr integration can be previewed but is left out of syncs.

> If you switch from Recyclarr to Built-in, turn off `server.schedule` in Recyclarr's `settings.yml`, or Recyclarr will keep applying its own config. ArrHub warns you while it's on.

#### Recyclarr engine
ArrHub can instead apply TRaSH Guides through **Recyclarr 9 or newer**, which runs as a small server in **its own LXC** like your other apps. ArrHub only uses Recyclarr's API.

```yaml
services:
  recyclarr:
    image: ghcr.io/recyclarr/recyclarr:9
    container_name: recyclarr
    restart: unless-stopped
    ports:
      - "7982:7982"
    environment:
      - TZ=Asia/Amman
      - RECYCLARR_API_KEY=<a random key, 32+ characters>   # e.g. openssl rand -hex 24
    volumes:
      - ./config:/config
```

1. Put your Recyclarr config in its `configs` folder, with each Sonarr/Radarr `base_url` and `api_key`. ArrHub's **Templates** tab offers Recyclarr's starter configs to copy. ArrHub can't edit the config: Recyclarr's API doesn't allow it.
2. The automatic schedule is set in Recyclarr's `settings.yml` (`server.schedule`, a cron expression; daily is a good default). ArrHub shows it, the next run and the last result, and raises an alert when a run fails or is only partly applied.
3. Add Recyclarr in **Settings → Integrations** with its LAN IP, port 7982 and the same key.

**Sync now** always previews first and shows every change (custom formats, scores, quality profiles, sizes, naming) before anything is written.

## 5. Proxmox API token with minimal permissions

Create a dedicated user and a token, and grant **read-only** access. Run on the Proxmox host:

```bash
pveum user add arrhub@pve --comment "ArrHub dashboard"
```
```bash
pveum acl modify / --users arrhub@pve --roles PVEAuditor
```
```bash
pveum user token add arrhub@pve arrhub --privsep 0
```

The last command prints the token **secret once**. In ArrHub, enter:
- **Token ID:** `arrhub@pve!arrhub`
- **Token secret:** the UUID it printed
- **Node name:** optional (e.g. `pve`)

**Power actions** (start, shutdown, reboot) are off by default. To allow them, create a small role and assign it, then turn on *Allow LXC/VM power actions* for the integration in ArrHub. Without this privilege ArrHub shows a clear "token lacks VM.PowerMgmt" error instead of failing silently:
```bash
pveum role add ArrHubPower --privs "VM.PowerMgmt"
```
```bash
pveum acl modify /vms --users arrhub@pve --roles ArrHubPower
```

(With `--privsep 0` the token inherits the user's permissions. If you prefer privilege separation, use `--privsep 1` and assign the same roles to the token itself: `--tokens 'arrhub@pve!arrhub'`.)

## 6. Updating ArrHub

ArrHub checks GitHub once a day for a newer release (*Settings → Updates*; you can turn this off). When one is out you see **Update: x.y.z** in the sidebar, the release notes in Settings → Updates, and an "ArrHub update available" alert that also goes to your notification targets. Your data in `./config` and your `.env` are kept across updates.

**Update by hand** (always works):
```bash
cd /opt/arrhub && docker compose pull && docker compose up -d
```
```bash
docker image prune -f
```

**Or turn on the Update now button (optional).** A small [Watchtower](https://github.com/nicholas-fedor/watchtower) container (the maintained fork; the original containrrr/watchtower was archived in 2025 and doesn't work with Docker 29) does the update when ArrHub asks it to.

1. Add a token to `.env`:
```bash
echo "WATCHTOWER_HTTP_API_TOKEN=$(openssl rand -hex 32)" >> /opt/arrhub/.env
```
2. Start ArrHub together with the updater:
```bash
cd /opt/arrhub && docker compose --profile updater up -d
```
3. In *Settings → Updates*, press **Test connection**, then switch on **Allow updating from ArrHub** (off by default).

From then on, **Update now** downloads the new image, restarts ArrHub (about a minute) and the page reconnects by itself. How it's contained:
- Watchtower, not ArrHub, gets the Docker socket. It only touches containers labelled `com.centurylinklabs.watchtower.enable=true` (just ArrHub), only when asked (no schedule), and its API isn't published outside the compose network.
- ArrHub only sends the shared token; the token stays in `.env` and is never stored in the database, shown, logged or exported.
- Every update start, finish or failure is in the audit log.

**Publishing releases (for the repository owner).** Set the new version in the `VERSION` file (e.g. `1.2.0`, or `1.2.0-beta.1` for a pre-release) and merge that change into `main`. The *Release* workflow runs the tests, builds `ghcr.io/mousawm/arrhub:{1.2.0,1.2,latest}` (amd64 + arm64), and only then tags the commit `v1.2.0` and creates the GitHub release that running ArrHubs look for. A version that is already tagged is skipped. Pushing a tag by hand still works too:
```bash
git tag v1.2.0 && git push origin v1.2.0
```
After the first release, make the package public once: GitHub → your profile → *Packages* → **arrhub** → *Package settings* → *Change visibility* → Public (otherwise the LXC can't pull it without logging in).

## 7. Backup and restore

ArrHub's state lives in two places: **`./config/`** (SQLite database) and **`.env`** (in particular `ARRHUB_SECRET_KEY`, which is required to decrypt the stored credentials).

**File-level backup:**
```bash
cd /opt/arrhub && docker compose stop
```
```bash
tar czf ~/arrhub-backup-$(date +%F).tar.gz config .env
```
```bash
docker compose start
```
To restore, extract the archive into `/opt/arrhub` on a fresh install and run `docker compose up -d`.

**Proxmox LXC backup:** the simplest option is to back up the whole ArrHub container with Proxmox (*Datacenter → Backup*, or `vzdump 150 --mode snapshot`). It captures Docker, `.env` and `./config` together.

**In-app export/import (*Settings → Backup*):** downloads one encrypted `.arrhub` file with *everything* ArrHub is configured with: every app with its address and API key, TRaSH choices, alert rules, notification targets, and your Home/sidebar layout. It's encrypted with a passphrase you choose (at least 12 characters; scrypt + AES-256-GCM), and ArrHub asks for your account password first. Keep the passphrase safe: the file can't be opened without it.

Import shows every change (apps added, changed or removed, settings, targets) before anything is written, then asks for your account password again. It's a full restore: apps that aren't in the file are removed. User accounts, sessions, the audit log and history are not part of the file. Unlike the file-level backup, an export doesn't depend on `ARRHUB_SECRET_KEY`, so you can move your setup to a fresh install.

## 8. Security model

- **Use ArrHub on your LAN, or behind a reverse proxy that adds its own authentication** (Authelia, Authentik, Cloudflare Access, etc.). Don't expose it directly to the internet.
- A login is required. Passwords are hashed with **bcrypt**, and the login endpoint is rate-limited (5 attempts per minute per IP and username).
- Sessions use an **httpOnly, SameSite=Strict** cookie. Mutating API calls also require an `X-Requested-With` header, so another site can't forge them.
- The **backend is the only component that talks to your apps.** API keys and tokens are encrypted at rest (Fernet, key derived from `ARRHUB_SECRET_KEY`) and are **never sent to the browser**. The UI only learns whether a secret is set.
- Secrets are never logged. Every write action is recorded in the **audit log** (Settings → Account & Security) with secrets redacted.
- Destructive or power actions (Proxmox power, stopping Jellyfin/Plex playback) are **disabled by default** per integration. Actions that delete or remove something have to be held down to confirm; Proxmox power actions use a plain confirmation dialog with the before/after state (owner's choice), with an extra warning when the target is ArrHub's own container.
- TRaSH sync: **Sync now** runs a preview and writes nothing until you confirm the listed changes. Read-only integrations can be previewed but never synced. Only the engine selected in TRaSH Profiles can sync; the switch is audited. The built-in engine only reaches GitHub for public guide data (no credentials) and verifies every downloaded file's hash. Deleting a custom format by hand means holding the button down.
- Editing Sonarr/Radarr settings: every save shows a before/after table first; passwords and API keys inside download clients, indexers and connections are never sent to the browser (left blank = unchanged). Read-only integrations can be viewed but not changed.
- Notifications: Apprise URLs and Apprise API keys are encrypted at rest and never shown again; the delivery log hides addresses. Messages leave your LAN only to the services you add (or to your own Apprise API container).
- Settings export/import requires your account password, and the file is encrypted with your passphrase. The audit log records exports, imports and refused attempts.
- Updates: ArrHub only reads GitHub's public release list. The optional Update now button is off by default and works through a separate Watchtower container (see [§6](#6-updating-arrhub)); ArrHub itself never gets Docker access.
- Brain: nothing is automatic until you choose it. Changing a rule that deletes to Automatic asks for confirmation, read-only apps are never written to, and every action is in the Brain's log and the audit log.
- Find my apps only scans private addresses (at most 256 per range), sends no credentials, and API keys learned from your other apps stay on the server.
- The container runs as a **non-root** user (`PUID`/`PGID`).

## 9. Development

```
backend/   FastAPI app (connectors, poller, auth, API) + pytest suite
frontend/  React + Vite + TypeScript + Tailwind + Radix (shadcn-style) + TanStack Query
docker/    entrypoint
```

**Adding a new app type** takes one connector file in `backend/app/connectors/` (metadata, form fields, capabilities, `fetch_version()`), registered in `connectors/__init__.py`. The Settings catalog, connection form, sidebar entry, Home widget and sub-tabs are all generated from that metadata. App-specific views then get their own tab component and Home widget.

Backend:
```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```
```bash
cd backend && .venv/bin/pytest
```
```bash
cd backend && ARRHUB_CONFIG_DIR=../config .venv/bin/uvicorn app.main:app --port 8765 --reload
```

Frontend (proxies `/api` to port 8765):
```bash
cd frontend && npm ci && npm run dev
```
```bash
cd frontend && npm test && npm run build
```

## Roadmap

| Stage | Scope | Status |
|---|---|---|
| 1 | Layout shell, design system, auth, Settings → Integrations (registry, catalog, test connection), dynamic sidebar | ✅ |
| 2 | Home (summary strip, per-app widgets, customizable layout) and Notifications Center (basic) | ✅ |
| 3 | Sonarr/Radarr status, queue, library | ✅ |
| 4 | Manual Import | ✅ |
| 5 | qBittorrent, SABnzbd | ✅ |
| 6 | Prowlarr | ✅ |
| 7 | Seerr, Jellyfin, Plex | ✅ |
| 8 | Media Timeline, deep links, global search, activity feed | ✅ |
| 9 | Proxmox and LXC mapping | ✅ |
| 10 | Bazarr, Lingarr (translation jobs, statistics, trigger translation, live logs) | ✅ |
| 11 | Recyclarr / TRaSH sync (preview → confirm, history, schedule, templates, custom formats, alerts) | ✅ |
| 11b | Built-in TRaSH engine (guides from GitHub, profile picker, daily sync); Recyclarr optional | ✅ |
| 12 | App-settings editing, alert rules, Apprise notifications, encrypted settings export/import, sidebar order and accents, palette app actions | ✅ |
| 12b | Versioned releases (CI + GHCR images), update notices, opt-in **Update now** via Watchtower | ✅ |
| 13 | Discover and requests, synced Trakt/TMDB lists, the Brain, Connections | ✅ |

## License
MIT. See [LICENSE](LICENSE).
