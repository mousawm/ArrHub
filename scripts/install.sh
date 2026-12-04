#!/usr/bin/env bash
# ArrHub installer for a Debian/Ubuntu machine (an LXC, a VM or bare metal).
# Installs Docker if needed, downloads ArrHub to /opt/arrhub, creates .env with a fresh
# secret key and starts the published image. Safe to run again: an existing .env is kept.
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mousawm/ArrHub/main/scripts/install.sh)"
#
# Options (environment variables):
#   ARRHUB_DIR=/opt/arrhub   where ArrHub is installed
#   ARRHUB_PORT=8765         port the web UI is published on
#   ARRHUB_TZ=<host tz>      timezone (default: this machine's)
#   ARRHUB_UPDATER=0         1 = also set up the optional "Update now" button (Watchtower)
#   ARRHUB_REF=main          git branch or tag to download
set -Eeuo pipefail

REPO_URL="${ARRHUB_REPO_URL:-https://github.com/mousawm/ArrHub.git}"
DIR="${ARRHUB_DIR:-/opt/arrhub}"
PORT="${ARRHUB_PORT:-8765}"
UPDATER="${ARRHUB_UPDATER:-0}"
REF="${ARRHUB_REF:-main}"
LOG="${ARRHUB_LOG:-/var/log/arrhub-install.log}"

# ---------- output ----------
if [ -t 1 ]; then
  YW=$'\033[33m'; GN=$'\033[1;92m'; RD=$'\033[01;31m'; BL=$'\033[36m'; CL=$'\033[m'; BOLD=$'\033[1m'; CLR=$'\r\033[K'
else
  YW=""; GN=""; RD=""; BL=""; CL=""; BOLD=""; CLR=""
fi
CM="${GN}✔${CL}"; CROSS="${RD}✖${CL}"; INFO="${BL}ℹ${CL}"
SPIN_PID=""
spin_stop() { if [ -n "$SPIN_PID" ]; then kill "$SPIN_PID" 2>/dev/null || true; wait "$SPIN_PID" 2>/dev/null || true; SPIN_PID=""; fi; }
msg_info() {
  spin_stop
  if [ -t 1 ]; then
    local text=$1 cols; cols=$(tput cols 2>/dev/null || echo 80)
    [ "${#text}" -gt $((cols - 6)) ] && text="${text:0:$((cols - 9))}..."
    ( frames='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'; i=0
      while :; do printf '\r  %s %s%s%s ' "${frames:i++%${#frames}:1}" "$YW" "$text" "$CL"; sleep 0.1; done ) &
    SPIN_PID=$!
  else
    printf '  - %s\n' "$1"
  fi
}
msg_ok()    { spin_stop; printf '%s  %s %s%s%s\n' "$CLR" "$CM" "$GN" "$1" "$CL"; }
msg_note()  { spin_stop; printf '%s  %s %s\n' "$CLR" "$INFO" "$1"; }
msg_error() { spin_stop; printf '%s  %s %s%s%s\n' "$CLR" "$CROSS" "$RD" "$1" "$CL" >&2; }
die() { msg_error "$1"; exit 1; }
on_error() {
  local code=$? line=$1 cmd=$2
  msg_error "Failed (exit $code) at line $line: $cmd"
  if [ -s "$LOG" ]; then echo "  Last lines of $LOG:" >&2; tail -n 15 "$LOG" | sed 's/^/    /' >&2; fi
  exit "$code"
}
trap 'on_error $LINENO "$BASH_COMMAND"' ERR
trap spin_stop EXIT
run() { "$@" >>"$LOG" 2>&1; }  # quiet: output goes to the log

[ "$(id -u)" = 0 ] || die "Run this as root (or with sudo)."
command -v apt-get >/dev/null || die "This installer supports Debian/Ubuntu (apt) only."
: > "$LOG" 2>/dev/null || LOG=/tmp/arrhub-install.log
: > "$LOG"

detect_tz() {
  if [ -n "${ARRHUB_TZ:-}" ]; then echo "$ARRHUB_TZ"; return; fi
  local tz=""
  tz=$(timedatectl show -p Timezone --value 2>/dev/null || true)
  [ -z "$tz" ] && [ -r /etc/timezone ] && tz=$(cat /etc/timezone)
  echo "${tz:-UTC}"
}
TZ_VALUE=$(detect_tz)

# ---------- packages ----------
msg_info "Installing dependencies (curl, git, openssl)"
export DEBIAN_FRONTEND=noninteractive
run apt-get update
run apt-get install -y ca-certificates curl git openssl
msg_ok "Installed dependencies"

if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  msg_ok "Docker already installed ($(docker --version | cut -d, -f1 | sed 's/Docker version //'))"
else
  msg_info "Installing Docker (this takes a minute)"
  curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
  run sh /tmp/get-docker.sh
  rm -f /tmp/get-docker.sh
  run systemctl enable --now docker || true
  docker compose version >/dev/null 2>&1 || die "Docker Compose isn't available after installing Docker."
  msg_ok "Installed Docker $(docker --version | cut -d, -f1 | sed 's/Docker version //')"
fi

# ---------- files ----------
if [ -d "$DIR/.git" ]; then
  msg_info "Updating ArrHub files in $DIR"
  run git -C "$DIR" pull --ff-only || msg_note "Couldn't update the files (local changes?); using what's there"
  msg_ok "ArrHub files up to date"
else
  if [ -e "$DIR" ] && [ -n "$(ls -A "$DIR" 2>/dev/null)" ]; then
    die "$DIR exists and isn't an ArrHub download. Move it away or set ARRHUB_DIR."
  fi
  msg_info "Downloading ArrHub to $DIR"
  run git clone --depth 1 --branch "$REF" "$REPO_URL" "$DIR"
  msg_ok "Downloaded ArrHub to $DIR"
fi

cd "$DIR"
set_env() {  # set_env KEY VALUE: replace (commented or not) or append
  if grep -qE "^#? ?$1=" .env; then sed -i "s|^#\? \?$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
if [ -f .env ]; then
  msg_ok "Kept your existing settings (.env)"
else
  msg_info "Creating settings (.env)"
  cp .env.example .env
  chmod 600 .env
  set_env ARRHUB_SECRET_KEY "$(openssl rand -base64 48 | tr -d '\n')"
  set_env ARRHUB_PORT "$PORT"
  set_env TZ "$TZ_VALUE"
  msg_ok "Created settings: new secret key, timezone $TZ_VALUE, port $PORT"
fi
grep -qE '^ARRHUB_SECRET_KEY=.+' .env || die ".env has no ARRHUB_SECRET_KEY. Add one (openssl rand -base64 48) and run again."

PROFILE=()
if [ "$UPDATER" = 1 ] || grep -qE '^WATCHTOWER_HTTP_API_TOKEN=.+' .env; then
  grep -qE '^WATCHTOWER_HTTP_API_TOKEN=.+' .env || set_env WATCHTOWER_HTTP_API_TOKEN "$(openssl rand -hex 32)"
  PROFILE=(--profile updater)
fi

# A short command for later updates: `arrhub-update`
cat > /usr/local/bin/arrhub-update <<EOF
#!/bin/sh
# Updates ArrHub to the latest release (installed by scripts/install.sh).
set -e
cd "$DIR"
git pull -q --ff-only || echo "Note: couldn't update the compose files; continuing."
docker compose ${PROFILE[*]} pull
docker compose ${PROFILE[*]} up -d
docker image prune -f >/dev/null
echo "ArrHub updated."
EOF
chmod 755 /usr/local/bin/arrhub-update

# ---------- start ----------
msg_info "Downloading the ArrHub image"
run docker compose "${PROFILE[@]}" pull
msg_ok "Downloaded the ArrHub image"
msg_info "Starting ArrHub"
run docker compose "${PROFILE[@]}" up -d
PORT=$(sed -n 's/^ARRHUB_PORT=//p' .env); PORT=${PORT:-8765}
version=""
for _ in $(seq 1 60); do
  version=$(curl -fs "http://127.0.0.1:${PORT}/api/health" 2>/dev/null | sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' || true)
  [ -n "$version" ] && break
  sleep 2
done
[ -n "$version" ] || die "ArrHub didn't answer on port $PORT. Check: cd $DIR && docker compose logs"
msg_ok "Started ArrHub $version"
[ ${#PROFILE[@]} -gt 0 ] && msg_ok "Update now helper (Watchtower) running: turn it on in Settings → Updates"

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
if [ -z "${ARRHUB_CALLED_FROM_PVE:-}" ]; then
  echo
  echo "  ${GN}ArrHub is ready.${CL} Open it and create your admin account (the first visitor creates it):"
  echo "    ${BOLD}http://${IP:-<this-machine-ip>}:${PORT}${CL}"
  echo
  echo "  Files:   $DIR   (database and settings in $DIR/config)"
  echo "  Backup:  keep a copy of ARRHUB_SECRET_KEY from $DIR/.env; it decrypts your saved API keys"
  echo "  Update:  arrhub-update"
  echo
fi
