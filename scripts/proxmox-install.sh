#!/usr/bin/env bash
# Creates an ArrHub LXC on a Proxmox VE host and installs ArrHub inside it.
# Run on the Proxmox host shell (as root):
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mousawm/ArrHub/main/scripts/proxmox-install.sh)"
#
# It asks a few questions (Enter keeps the default shown in brackets). To skip the
# questions, set any of these and add --yes:
#   CTID CT_HOSTNAME CORES MEMORY SWAP DISK STORAGE TEMPLATE_STORAGE BRIDGE
#   IP (dhcp, or e.g. 192.168.1.50/24) GATEWAY VLAN ROOT_PASSWORD SSH_KEY_FILE
#   ARRHUB_PORT ARRHUB_UPDATER (0/1)
set -euo pipefail

RAW_BASE="${ARRHUB_RAW_BASE:-https://raw.githubusercontent.com/mousawm/ArrHub/main}"
YES=0
for a in "$@"; do
  case "$a" in
    -y|--yes) YES=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m OK\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

ask() {  # ask VAR "Question" default
  local var=$1 q=$2 def=$3 cur="${!1:-}"
  if [ -n "$cur" ]; then return; fi
  if [ "$YES" = 1 ] || [ ! -t 0 ]; then printf -v "$var" '%s' "$def"; return; fi
  local ans=""; read -r -p "$q [$def]: " ans || { echo; die "Cancelled (no input). Nothing was changed."; }
  printf -v "$var" '%s' "${ans:-$def}"
}

[ "$(id -u)" = 0 ] || die "Run this as root on the Proxmox host."
{ command -v pct >/dev/null && command -v pveam >/dev/null; } || die "This must run on a Proxmox VE host (pct/pveam not found)."

echo
echo "  ArrHub: Proxmox LXC installer"
echo "  Creates an unprivileged Debian 12 container with Docker and starts ArrHub in it."
echo

# ---------- defaults ----------
next_id=$(pvesh get /cluster/nextid 2>/dev/null || echo 150)
storages=$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active" {print $1}')
default_storage=$(echo "$storages" | grep -x 'local-lvm' || echo "$storages" | head -1)
tmpl_storages=$(pvesm status -content vztmpl 2>/dev/null | awk 'NR>1 && $3=="active" {print $1}')
default_tstorage=$(echo "$tmpl_storages" | grep -x 'local' || echo "$tmpl_storages" | head -1)
[ -n "$default_storage" ] || die "No active storage that can hold containers (content 'rootdir')."
[ -n "$default_tstorage" ] || die "No active storage that can hold templates (content 'vztmpl')."

ask CTID "Container ID" "$next_id"
pct status "$CTID" >/dev/null 2>&1 && die "Container $CTID already exists. Choose another ID."
ask CT_HOSTNAME "Hostname" "arrhub"
ask CORES "CPU cores" "2"
ask MEMORY "Memory (MB)" "1024"
ask SWAP "Swap (MB)" "512"
ask DISK "Disk size (GB)" "8"
ask STORAGE "Disk storage ($(echo "$storages" | tr ' ' ','))" "$default_storage"
ask TEMPLATE_STORAGE "Template storage" "$default_tstorage"
ask BRIDGE "Network bridge" "vmbr0"
ask VLAN "VLAN tag (empty = none)" ""
ask IP "IPv4: 'dhcp' or address/prefix, e.g. 192.168.1.50/24" "dhcp"
if [ "$IP" != dhcp ]; then
  [[ "$IP" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/[0-9]+$ ]] || die "IP must be 'dhcp' or like 192.168.1.50/24 (got '$IP')."
  ask GATEWAY "Gateway" "$(echo "$IP" | cut -d/ -f1 | awk -F. '{print $1"."$2"."$3".1"}')"
fi
ask ARRHUB_PORT "ArrHub web port" "8765"
ask ARRHUB_UPDATER "Set up the optional 'Update now' button (Watchtower)? 1=yes 0=no" "0"

num() { [[ "$2" =~ ^[0-9]+$ ]] || die "$1 must be a number (got '$2')."; }
num "Container ID" "$CTID"; num "CPU cores" "$CORES"; num "Memory" "$MEMORY"; num "Swap" "$SWAP"
num "Disk size" "$DISK"; num "Port" "$ARRHUB_PORT"
if [ -n "$VLAN" ]; then num "VLAN tag" "$VLAN"; [ "$VLAN" -ge 1 ] && [ "$VLAN" -le 4094 ] || die "VLAN tag must be 1-4094."; fi
[[ "$ARRHUB_UPDATER" =~ ^[01]$ ]] || die "Update now button: answer 1 or 0."
[[ "$CT_HOSTNAME" =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?$ ]] || die "Hostname may contain only letters, digits and '-'."

GENERATED_PW=0
ROOT_PASSWORD="${ROOT_PASSWORD:-}"
if [ -z "${ROOT_PASSWORD:-}" ]; then
  if [ "$YES" = 0 ] && [ -t 0 ]; then
    read -r -s -p "Root password for the container (Enter = generate one): " ROOT_PASSWORD; echo
    if [ -n "$ROOT_PASSWORD" ]; then
      read -r -s -p "Repeat it: " pw2; echo
      [ "$ROOT_PASSWORD" = "$pw2" ] || die "The passwords don't match."
    fi
  fi
  if [ -z "$ROOT_PASSWORD" ]; then ROOT_PASSWORD=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-20); GENERATED_PW=1; fi
fi
[ "${#ROOT_PASSWORD}" -ge 5 ] || die "Proxmox needs a root password of at least 5 characters."

net="name=eth0,bridge=${BRIDGE},ip=${IP}"
[ "$IP" != dhcp ] && net+=",gw=${GATEWAY}"
[ -n "$VLAN" ] && net+=",tag=${VLAN}"

echo
echo "  Container $CTID '$CT_HOSTNAME': ${CORES} cores, ${MEMORY} MB RAM, ${SWAP} MB swap, ${DISK} GB on $STORAGE"
echo "  Network: $BRIDGE, ${IP}${GATEWAY:+ via $GATEWAY}${VLAN:+, VLAN $VLAN}; ArrHub on port $ARRHUB_PORT"
echo "  Update now button: $([ "$ARRHUB_UPDATER" = 1 ] && echo set up || echo not set up)"
echo
if [ "$YES" = 0 ] && [ -t 0 ]; then
  read -r -p "Create it? [Y/n]: " go
  case "${go:-y}" in y|Y|yes|YES) ;; *) echo "Nothing was changed."; exit 0 ;; esac
fi

# ---------- template ----------
say "Finding the Debian 12 template"
arch=$(dpkg --print-architecture 2>/dev/null || echo amd64)
pveam update >/dev/null 2>&1 || true
template=$(pveam available --section system 2>/dev/null | awk '{print $2}' | grep -E "^debian-12-standard_.*_${arch}\.tar\.(zst|gz|xz)$" | sort -V | tail -1 || true)
if [ -z "$template" ]; then  # offline: use one already downloaded
  template=$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '{print $1}' | sed 's|.*/||' | grep -E "^debian-12-standard_.*_${arch}" | sort -V | tail -1 || true)
fi
[ -n "$template" ] || die "Couldn't find a debian-12-standard template (is the host online?)."
if pveam list "$TEMPLATE_STORAGE" 2>/dev/null | grep -q "/${template}"; then
  ok "Template $template already downloaded"
else
  say "Downloading $template"
  pveam download "$TEMPLATE_STORAGE" "$template" >/dev/null
  ok "Template downloaded"
fi

# ---------- container ----------
say "Creating container $CTID"
# shellcheck disable=SC2054  # commas inside --features are intended
create=(pct create "$CTID" "${TEMPLATE_STORAGE}:vztmpl/${template}"
  --hostname "$CT_HOSTNAME" --cores "$CORES" --memory "$MEMORY" --swap "$SWAP"
  --rootfs "${STORAGE}:${DISK}" --unprivileged 1 --features nesting=1,keyctl=1
  --net0 "$net" --onboot 1 --ostype debian
  --description "ArrHub: http://<ip>:${ARRHUB_PORT}  (installed by scripts/proxmox-install.sh)")
[ -n "${SSH_KEY_FILE:-}" ] && create+=(--ssh-public-keys "$SSH_KEY_FILE")
"${create[@]}" --password "$ROOT_PASSWORD" >/dev/null
ok "Container created"
pct start "$CTID"
ok "Container started"

say "Waiting for the container's network"
net_ok() {
  pct exec "$CTID" -- sh -c 'getent hosts github.com >/dev/null 2>&1 ||
    { command -v curl >/dev/null && curl -fsS -o /dev/null --max-time 5 https://github.com; }' >/dev/null 2>&1
}
for _ in $(seq 1 60); do net_ok && break; sleep 2; done
net_ok || die "Container $CTID has no internet/DNS. Check bridge/IP/gateway, then run scripts/install.sh inside it (pct enter $CTID)."
ok "Network is up"

# ---------- ArrHub ----------
say "Installing ArrHub inside the container"
installer=$(mktemp)
trap 'rm -f "$installer"' EXIT
self="${BASH_SOURCE[0]:-}"
if [ -n "$self" ] && [ -f "$self" ] && [ -f "$(dirname "$self")/install.sh" ]; then  # run from a checkout
  cp "$(dirname "$self")/install.sh" "$installer"
else
  curl -fsSL "$RAW_BASE/scripts/install.sh" -o "$installer" || die "Couldn't download install.sh."
fi
pct push "$CTID" "$installer" /root/arrhub-install.sh --perms 0755
host_tz=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)
pct exec "$CTID" -- env ARRHUB_PORT="$ARRHUB_PORT" ARRHUB_UPDATER="$ARRHUB_UPDATER" ARRHUB_TZ="$host_tz" \
  bash /root/arrhub-install.sh

ct_ip=$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}')
pct set "$CTID" --description "ArrHub: http://${ct_ip:-<ip>}:${ARRHUB_PORT}" >/dev/null 2>&1 || true

echo
echo "  Container $CTID is set up."
echo "  ArrHub:     http://${ct_ip:-<container-ip>}:${ARRHUB_PORT}   (create your admin account there now)"
if [ "$GENERATED_PW" = 1 ]; then
  echo "  Root login: root / $ROOT_PASSWORD   (generated; save it, it isn't shown again)"
else
  echo "  Root login: root / the password you chose"
fi
echo "  Shell:      pct enter $CTID"
[ "$IP" = dhcp ] && echo "  Tip: the IP came from DHCP. Reserve it on your router so ArrHub's address doesn't change."
echo
