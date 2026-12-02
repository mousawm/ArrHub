#!/bin/sh
# Starts as root only long enough to align the runtime user with PUID/PGID and fix
# /config ownership, then drops privileges. Runs fully non-root if started with --user.
set -eu
PORT="${ARRHUB_PORT:-8765}"
CMD="uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips=* --no-server-header --log-level warning"

if [ "$(id -u)" = "0" ]; then
  PUID="${PUID:-1000}"; PGID="${PGID:-1000}"
  [ "$(id -g arrhub)" = "$PGID" ] || groupmod -o -g "$PGID" arrhub
  [ "$(id -u arrhub)" = "$PUID" ] || usermod -o -u "$PUID" arrhub
  mkdir -p /config
  chown -R arrhub:arrhub /config
  echo "ArrHub: running as uid=${PUID} gid=${PGID}, TZ=${TZ:-UTC}, port ${PORT}"
  exec setpriv --reuid="$PUID" --regid="$PGID" --init-groups -- $CMD
fi
exec $CMD
