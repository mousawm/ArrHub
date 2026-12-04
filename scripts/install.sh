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
set -euo pipefail

REPO_URL="${ARRHUB_REPO_URL:-https://github.com/mousawm/ArrHub.git}"
DIR="${ARRHUB_DIR:-/opt/arrhub}"
PORT="${ARRHUB_PORT:-8765}"
UPDATER="${ARRHUB_UPDATER:-0}"
REF="${ARRHUB_REF:-main}"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m OK\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "Run this as root (or with sudo)."
command -v apt-get >/dev/null || die "This installer supports Debian/Ubuntu (apt) only."

detect_tz() {
  if [ -n "${ARRHUB_TZ:-}" ]; then echo "$ARRHUB_TZ"; return; fi
  local tz=""
  tz=$(timedatectl show -p Timezone --value 2>/dev/null || true)
  [ -z "$tz" ] && [ -r /etc/timezone ] && tz=$(cat /etc/timezone)
  echo "${tz:-UTC}"
}
TZ_VALUE=$(detect_tz)

say "Installing base packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq ca-certificates curl git openssl >/dev/null
ok "curl, git, openssl"

if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  ok "Docker already installed ($(docker --version | cut -d, -f1))"
else
  say "Installing Docker (get.docker.com)"
  curl -fsSL https://get.docker.com | sh >/dev/null
  systemctl enable --now docker >/dev/null 2>&1 || true
  docker compose version >/dev/null 2>&1 || die "Docker Compose isn't available after installing Docker."
  ok "$(docker --version | cut -d, -f1)"
fi

if [ -d "$DIR/.git" ]; then
  say "Updating the existing download in $DIR"
  git -C "$DIR" pull -q --ff-only || say "Couldn't update the files (local changes?); continuing with what's there"
else
  [ -e "$DIR" ] && [ -n "$(ls -A "$DIR" 2>/dev/null)" ] && die "$DIR exists and isn't an ArrHub download. Move it away or set ARRHUB_DIR."
  say "Downloading ArrHub to $DIR"
  git clone -q --depth 1 --branch "$REF" "$REPO_URL" "$DIR"
fi
ok "ArrHub files in $DIR"

cd "$DIR"
set_env() {  # set_env KEY VALUE: replace (commented or not) or append
  if grep -qE "^#? ?$1=" .env; then sed -i "s|^#\? \?$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
if [ -f .env ]; then
  ok "Keeping your existing .env"
else
  say "Creating .env"
  cp .env.example .env
  chmod 600 .env
  set_env ARRHUB_SECRET_KEY "$(openssl rand -base64 48 | tr -d '\n')"
  set_env ARRHUB_PORT "$PORT"
  set_env TZ "$TZ_VALUE"
  ok ".env created (secret key generated, TZ=$TZ_VALUE, port $PORT)"
fi
grep -qE '^ARRHUB_SECRET_KEY=.+' .env || die ".env has no ARRHUB_SECRET_KEY. Add one (openssl rand -base64 48) and run again."

PROFILE=()
if [ "$UPDATER" = 1 ]; then
  grep -qE '^WATCHTOWER_HTTP_API_TOKEN=.+' .env || set_env WATCHTOWER_HTTP_API_TOKEN "$(openssl rand -hex 32)"
  PROFILE=(--profile updater)
  ok "Update now button: Watchtower will be started (turn it on in Settings → Updates)"
fi

say "Downloading and starting ArrHub"
docker compose "${PROFILE[@]}" pull -q
docker compose "${PROFILE[@]}" up -d
PORT=$(sed -n 's/^ARRHUB_PORT=//p' .env); PORT=${PORT:-8765}

say "Waiting for ArrHub to answer"
version=""
for _ in $(seq 1 60); do
  version=$(curl -fs "http://127.0.0.1:${PORT}/api/health" 2>/dev/null | sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' || true)
  [ -n "$version" ] && break
  sleep 2
done
[ -n "$version" ] || die "ArrHub didn't answer on port $PORT. Check: docker compose -f $DIR/docker-compose.yml logs"
ok "ArrHub $version is running"

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
cat <<EOF

  ArrHub is ready:  http://${IP:-<this-machine-ip>}:${PORT}

  Open it now and create your admin account (the first visitor creates it).
  Files: $DIR  (settings and database in $DIR/config)
  Keep a copy of ARRHUB_SECRET_KEY from $DIR/.env: it decrypts your saved API keys.
  Update later: cd $DIR && docker compose pull && docker compose up -d

EOF
