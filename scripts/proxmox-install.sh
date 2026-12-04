#!/usr/bin/env bash
# ArrHub: Proxmox VE LXC installer.
#
# On the Proxmox host shell (as root):
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mousawm/ArrHub/main/scripts/proxmox-install.sh)"
#
# Opens a menu: Default Settings (recommended sizes, DHCP) or Advanced Settings (choose
# every option). Then creates an unprivileged Debian 12 LXC with Docker and installs
# ArrHub in it. Run the same command inside an existing ArrHub LXC to update it.
#
# Unattended: set any of these and pass --yes (no menus):
#   CTID CT_HOSTNAME CORES MEMORY SWAP DISK STORAGE TEMPLATE_STORAGE BRIDGE VLAN
#   IP (dhcp, or e.g. 192.168.1.50/24) GATEWAY ROOT_PASSWORD SSH_KEY_FILE
#   ARRHUB_PORT ARRHUB_UPDATER (0/1)
set -Eeuo pipefail

APP="ArrHub"
RAW_BASE="${ARRHUB_RAW_BASE:-https://raw.githubusercontent.com/mousawm/ArrHub/main}"
BACKTITLE="ArrHub - Proxmox VE installer"
YES=0
for a in "$@"; do
  case "$a" in
    -y|--yes) YES=1 ;;
    -h|--help) sed -n '2,16p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done
INTERACTIVE=0
if [ "$YES" = 0 ] && [ -t 0 ] && [ -t 1 ] && command -v whiptail >/dev/null; then INTERACTIVE=1; fi

# ---------- output ----------
if [ -t 1 ]; then
  YW=$'\033[33m'; GN=$'\033[1;92m'; RD=$'\033[01;31m'; BL=$'\033[36m'; DGN=$'\033[32m'; CL=$'\033[m'; BOLD=$'\033[1m'; CLR=$'\r\033[K'
else
  YW=""; GN=""; RD=""; BL=""; DGN=""; CL=""; BOLD=""; CLR=""
fi
CM="${GN}✔${CL}"; CROSS="${RD}✖${CL}"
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
msg_error() { spin_stop; printf '%s  %s %s%s%s\n' "$CLR" "$CROSS" "$RD" "$1" "$CL" >&2; }
die() { msg_error "$1"; exit 1; }
on_error() { local code=$? ; msg_error "Failed (exit $code) at line $1: $2"; exit "$code"; }
trap 'on_error $LINENO "$BASH_COMMAND"' ERR
trap spin_stop EXIT

header_info() {
  [ -t 1 ] && clear
  cat <<'EOF'
     _              _   _       _
    / \   _ __ _ __| | | |_   _| |__
   / _ \ | '__| '__| |_| | | | | '_ \
  / ___ \| |  | |  |  _  | |_| | |_) |
 /_/   \_\_|  |_|  |_| |_|\__,_|_.__/

EOF
  echo "  One control center for your media stack · Proxmox VE installer"
  echo
}

# ---------- dialogs ----------
cancelled() { [ -t 1 ] && clear; echo "  Cancelled. Nothing was changed."; exit 0; }
wt_input()  { whiptail --backtitle "$BACKTITLE" --title "$1" --inputbox "$2" 10 64 "$3" 3>&1 1>&2 2>&3; }
wt_pass()   { whiptail --backtitle "$BACKTITLE" --title "$1" --passwordbox "$2" 11 64 3>&1 1>&2 2>&3; }
wt_msg()    { whiptail --backtitle "$BACKTITLE" --title "$1" --msgbox "$2" 10 64 >&2; }
wt_yesno()  { whiptail --backtitle "$BACKTITLE" --title "$1" --yesno "$2" "${3:-10}" 64 >&2; }

valid_num()  { [[ "$1" =~ ^[0-9]+$ ]] && [ "$1" -ge "${2:-1}" ] && [ "$1" -le "${3:-999999}" ]; }
valid_host() { [[ "$1" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$ ]]; }
valid_cidr() {
  [[ "$1" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})/([0-9]{1,2})$ ]] || return 1
  local o; for o in 1 2 3 4; do [ "${BASH_REMATCH[$o]}" -le 255 ] || return 1; done
  [ "${BASH_REMATCH[5]}" -le 32 ]
}
valid_ip()   { valid_cidr "$1/32"; }
ct_exists()  { pct status "$1" >/dev/null 2>&1 || qm status "$1" >/dev/null 2>&1; }
valid_ct_id() { valid_num "$1" 100 999999999 && ! ct_exists "$1"; }
valid_cores() { valid_num "$1" 1 512; }
valid_mem()   { valid_num "$1" 256; }
valid_swap()  { valid_num "$1" 0; }
valid_disk()  { valid_num "$1" 2; }
valid_port()  { valid_num "$1" 1 65535; }
valid_vlan()  { [ -z "$1" ] || valid_num "$1" 1 4094; }

# ask_until TITLE TEXT DEFAULT VALIDATOR ERRORTEXT -> prints the accepted value
ask_until() {
  local v="$3"
  while :; do
    v=$(wt_input "$1" "$2" "$v") || cancelled
    if "$4" "$v"; then printf '%s' "$v"; return; fi
    wt_msg "$1" "$5"
  done
}

# ---------- update mode (run inside an existing ArrHub LXC) ----------
if ! command -v pct >/dev/null && [ -d "${ARRHUB_DIR:-/opt/arrhub}/.git" ]; then
  header_info
  if [ "$INTERACTIVE" = 1 ]; then
    wt_yesno "Update $APP" "$APP is installed here (${ARRHUB_DIR:-/opt/arrhub}).\n\nUpdate it to the latest release now? Your settings are kept." 11 || cancelled
  fi
  if command -v arrhub-update >/dev/null; then arrhub-update; else
    cd "${ARRHUB_DIR:-/opt/arrhub}" && git pull -q --ff-only && docker compose pull -q && docker compose up -d
  fi
  msg_ok "$APP updated"
  exit 0
fi

# ---------- host checks ----------
header_info
[ "$(id -u)" = 0 ] || die "Run this as root on the Proxmox host."
{ command -v pct >/dev/null && command -v pveam >/dev/null; } || die "Run this on a Proxmox VE host shell (pct/pveam not found)."

next_id=$(pvesh get /cluster/nextid 2>/dev/null || echo 150)
storage_rows() {  # storage_rows CONTENT -> "name type free" for each active storage
  pvesm status -content "$1" 2>/dev/null | awk 'NR>1 && $3=="active" {printf "%s %s %.1fG\n", $1, $2, $6/1024/1024}'
}
mapfile -t ROOT_STORES < <(storage_rows rootdir)
mapfile -t TMPL_STORES < <(storage_rows vztmpl)
[ ${#ROOT_STORES[@]} -gt 0 ] || die "No active storage can hold containers (content 'rootdir')."
[ ${#TMPL_STORES[@]} -gt 0 ] || die "No active storage can hold templates (content 'vztmpl')."
pick_default() { local want=$1 r; shift; for r in "$@"; do [ "${r%% *}" = "$want" ] && { echo "$want"; return; }; done; echo "${1%% *}"; }
default_storage=$(pick_default local-lvm "${ROOT_STORES[@]}")
default_tstorage=$(pick_default local "${TMPL_STORES[@]}")
mapfile -t BRIDGES < <(ip -o link show type bridge 2>/dev/null | awk -F': ' '{print $2}' | cut -d@ -f1 | sort)
default_bridge=vmbr0
if [ ${#BRIDGES[@]} -gt 0 ] && ! printf '%s\n' "${BRIDGES[@]}" | grep -qx vmbr0; then default_bridge=${BRIDGES[0]}; fi

# ---------- settings ----------
set_defaults() {
  CTID=${CTID_IN:-$next_id}; CT_HOSTNAME=${CT_HOSTNAME_IN:-arrhub}
  CORES=${CORES_IN:-2}; MEMORY=${MEMORY_IN:-1024}; SWAP=${SWAP_IN:-512}; DISK=${DISK_IN:-8}
  STORAGE=${STORAGE_IN:-$default_storage}; TEMPLATE_STORAGE=${TEMPLATE_STORAGE_IN:-$default_tstorage}
  BRIDGE=${BRIDGE_IN:-$default_bridge}; VLAN=${VLAN_IN:-}; IP=${IP_IN:-dhcp}; GATEWAY=${GATEWAY_IN:-}
  ARRHUB_PORT=${ARRHUB_PORT_IN:-8765}; ARRHUB_UPDATER=${ARRHUB_UPDATER_IN:-0}
  ROOT_PASSWORD=${ROOT_PASSWORD_IN:-}; SSH_KEY_FILE=${SSH_KEY_FILE_IN:-}
}
# remember what came from the environment, so "Back" restores it
for v in CTID CT_HOSTNAME CORES MEMORY SWAP DISK STORAGE TEMPLATE_STORAGE BRIDGE VLAN IP GATEWAY \
         ARRHUB_PORT ARRHUB_UPDATER ROOT_PASSWORD SSH_KEY_FILE; do
  printf -v "${v}_IN" '%s' "${!v:-}"
done

validate_all() {
  valid_num "$CTID" 100 999999999 || die "Container ID must be a number of 100 or more (got '$CTID')."
  ! ct_exists "$CTID" || die "ID $CTID is already used by a container or VM. Choose another."
  valid_host "$CT_HOSTNAME" || die "Hostname may contain only letters, digits and '-' (got '$CT_HOSTNAME')."
  valid_cores "$CORES" || die "CPU cores must be a number (got '$CORES')."
  valid_mem "$MEMORY" || die "Memory must be at least 256 MB (got '$MEMORY')."
  valid_swap "$SWAP" || die "Swap must be a number (got '$SWAP')."
  valid_disk "$DISK" || die "Disk size must be at least 2 GB (got '$DISK')."
  valid_port "$ARRHUB_PORT" || die "Port must be 1-65535 (got '$ARRHUB_PORT')."
  valid_vlan "$VLAN" || die "VLAN tag must be 1-4094 (got '$VLAN')."
  [[ "$ARRHUB_UPDATER" =~ ^[01]$ ]] || die "ARRHUB_UPDATER must be 1 or 0."
  if [ "$IP" != dhcp ]; then
    valid_cidr "$IP" || die "IP must be 'dhcp' or like 192.168.1.50/24 (got '$IP')."
    [ -n "$GATEWAY" ] || GATEWAY=$(echo "${IP%/*}" | awk -F. '{print $1"."$2"."$3".1"}')
    valid_ip "$GATEWAY" || die "Gateway must be an IPv4 address (got '$GATEWAY')."
  fi
  [ -z "$ROOT_PASSWORD" ] || [ "${#ROOT_PASSWORD}" -ge 5 ] || die "The root password needs at least 5 characters."
  [ -z "$SSH_KEY_FILE" ] || [ -r "$SSH_KEY_FILE" ] || die "SSH key file not found: $SSH_KEY_FILE"
}

show_settings() {
  local net="$IP"; [ "$IP" != dhcp ] && net="$IP via $GATEWAY"
  echo "  ${BOLD}Using $1 Settings${CL}"
  echo "  🆔  Container ID:   ${BL}$CTID${CL}"
  echo "  🏠  Hostname:       ${BL}$CT_HOSTNAME${CL}"
  echo "  🧠  CPU / RAM:      ${BL}$CORES cores, $MEMORY MB RAM, $SWAP MB swap${CL}"
  echo "  💾  Disk:           ${BL}$DISK GB on $STORAGE${CL}"
  echo "  🌉  Network:        ${BL}$BRIDGE${VLAN:+, VLAN $VLAN}, $net${CL}"
  echo "  🔌  ArrHub port:    ${BL}$ARRHUB_PORT${CL}"
  echo "  🔄  Update now:     ${BL}$([ "$ARRHUB_UPDATER" = 1 ] && echo "helper installed (switch it on in the app)" || echo "not set up")${CL}"
  echo "  🔑  Root password:  ${BL}$([ -n "$ROOT_PASSWORD" ] && echo "your choice" || echo "generated, shown at the end")${CL}"
  if [ -n "$SSH_KEY_FILE" ]; then echo "  🗝   SSH keys:       ${BL}$SSH_KEY_FILE${CL}"; fi
  echo
}

storage_menu() {  # storage_menu TITLE DEFAULT ROWS... -> chosen name
  local title=$1 def=$2 r name type free; shift 2
  if [ $# -eq 1 ]; then echo "${1%% *}"; return; fi
  local items=()
  for r in "$@"; do
    read -r name type free <<<"$r"
    items+=("$name" "$type, $free free" "$([ "$name" = "$def" ] && echo ON || echo OFF)")
  done
  whiptail --backtitle "$BACKTITLE" --title "$title" --radiolist "Use the arrow keys and Space to choose, Enter to confirm." 16 64 8 "${items[@]}" 3>&1 1>&2 2>&3
}

advanced_settings() {
  CTID=$(ask_until "Container ID" "Container ID (unused, 100 or higher)" "$CTID" \
    valid_ct_id "That ID is invalid or already used by a container or VM.")
  CT_HOSTNAME=$(ask_until "Hostname" "Hostname for the container" "$CT_HOSTNAME" valid_host \
    "Use only letters, digits and '-' (no spaces).")
  local pw1 pw2
  while :; do
    pw1=$(wt_pass "Root password" "Root password for the container.\n\nLeave empty to have a strong one generated (shown at the end).") || cancelled
    if [ -z "$pw1" ]; then ROOT_PASSWORD=""; break; fi
    if [ "${#pw1}" -lt 5 ]; then wt_msg "Root password" "Use at least 5 characters."; continue; fi
    pw2=$(wt_pass "Root password" "Repeat the password.") || cancelled
    if [ "$pw1" = "$pw2" ]; then ROOT_PASSWORD=$pw1; break; fi
    wt_msg "Root password" "The passwords don't match. Try again."
  done
  CORES=$(ask_until "CPU" "Number of CPU cores (2 is plenty)" "$CORES" valid_cores "Enter a number from 1.")
  MEMORY=$(ask_until "Memory" "RAM in MB (1024 recommended)" "$MEMORY" valid_mem "Enter at least 256.")
  SWAP=$(ask_until "Swap" "Swap in MB" "$SWAP" valid_swap "Enter a number (0 for none).")
  DISK=$(ask_until "Disk" "Disk size in GB (8 recommended)" "$DISK" valid_disk "Enter at least 2.")
  STORAGE=$(storage_menu "Disk storage" "$STORAGE" "${ROOT_STORES[@]}") || cancelled
  TEMPLATE_STORAGE=$(storage_menu "Template storage" "$TEMPLATE_STORAGE" "${TMPL_STORES[@]}") || cancelled
  if [ ${#BRIDGES[@]} -gt 1 ]; then
    local items=() b
    for b in "${BRIDGES[@]}"; do items+=("$b" "bridge" "$([ "$b" = "$BRIDGE" ] && echo ON || echo OFF)"); done
    BRIDGE=$(whiptail --backtitle "$BACKTITLE" --title "Network bridge" --radiolist "Bridge for the container's network" 14 64 6 "${items[@]}" 3>&1 1>&2 2>&3) || cancelled
  fi
  VLAN=$(ask_until "VLAN" "VLAN tag (leave empty for none)" "$VLAN" valid_vlan "Enter 1-4094, or leave it empty.")
  local mode
  mode=$(whiptail --backtitle "$BACKTITLE" --title "IP address" --default-item "$([ "$IP" = dhcp ] && echo dhcp || echo static)" \
    --menu "How should the container get its IPv4 address?" 13 64 2 \
    "dhcp" "Automatic (reserve it on your router)" \
    "static" "Fixed address (recommended for ArrHub)" 3>&1 1>&2 2>&3) || cancelled
  if [ "$mode" = static ]; then
    IP=$(ask_until "IP address" "Address with prefix, e.g. 192.168.1.50/24" "$([ "$IP" = dhcp ] || echo "$IP")" valid_cidr \
      "Enter an address like 192.168.1.50/24.")
    [ -n "$GATEWAY" ] || GATEWAY=$(echo "${IP%/*}" | awk -F. '{print $1"."$2"."$3".1"}')
    GATEWAY=$(ask_until "Gateway" "Gateway (usually your router)" "$GATEWAY" valid_ip "Enter an address like 192.168.1.1.")
  else
    IP=dhcp; GATEWAY=""
  fi
  ARRHUB_PORT=$(ask_until "ArrHub port" "Port for the ArrHub web page" "$ARRHUB_PORT" valid_port "Enter 1-65535.")
  if wt_yesno "Update now button" "Also install the optional helper (Watchtower) behind the 'Update now' button in Settings → Updates?\n\nIt stays switched off in ArrHub until you turn it on there. You can always update from the shell with: arrhub-update" 13; then
    ARRHUB_UPDATER=1
  else
    ARRHUB_UPDATER=0
  fi
  if [ -z "$SSH_KEY_FILE" ] && [ -s /root/.ssh/authorized_keys ]; then
    if wt_yesno "SSH keys" "Copy this host's root SSH keys (/root/.ssh/authorized_keys) into the container, so you can SSH in with your key?" 10; then
      SSH_KEY_FILE=/root/.ssh/authorized_keys
    fi
  fi
}

set_defaults
if [ "$INTERACTIVE" = 1 ]; then
  wt_yesno "$APP LXC" "This will create a new $APP container on this Proxmox host:\nan unprivileged Debian 12 LXC with Docker, running $APP.\n\nProceed?" 12 || cancelled
  while :; do
    choice=$(whiptail --backtitle "$BACKTITLE" --title "Settings" --menu "Choose an option:" 14 72 3 \
      "1" "Default Settings  (2 cores, 1 GB RAM, 8 GB disk, DHCP)" \
      "2" "Advanced Settings (choose every option)" \
      "3" "Exit" 3>&1 1>&2 2>&3) || cancelled
    case "$choice" in
      1) MODE=Default ;;
      2) advanced_settings; MODE=Advanced ;;
      *) cancelled ;;
    esac
    validate_all
    header_info
    show_settings "$MODE"
    if wt_yesno "Ready to create" "Create the $APP container with these settings?\n\nID $CTID, $CT_HOSTNAME, $CORES cores, $MEMORY MB RAM, $DISK GB on $STORAGE\nNetwork: $BRIDGE, $([ "$IP" = dhcp ] && echo DHCP || echo "$IP via $GATEWAY")\n\n'No' goes back to the settings menu." 14; then
      break
    fi
    set_defaults
  done
else
  validate_all
  show_settings "$([ "$YES" = 1 ] && echo Unattended || echo Default)"
fi

GENERATED_PW=0
if [ -z "$ROOT_PASSWORD" ]; then ROOT_PASSWORD=$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-20); GENERATED_PW=1; fi
net="name=eth0,bridge=${BRIDGE},ip=${IP}"
if [ "$IP" != dhcp ]; then net+=",gw=${GATEWAY}"; fi
if [ -n "$VLAN" ]; then net+=",tag=${VLAN}"; fi

# ---------- template ----------
msg_info "Finding the newest Debian 12 template"
arch=$(dpkg --print-architecture 2>/dev/null || echo amd64)
pveam update >/dev/null 2>&1 || true
template=$(pveam available --section system 2>/dev/null | awk '{print $2}' | grep -E "^debian-12-standard_.*_${arch}\.tar\.(zst|gz|xz)$" | sort -V | tail -1 || true)
if [ -z "$template" ]; then  # offline: use one already downloaded
  template=$(pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '{print $1}' | sed 's|.*/||' | grep -E "^debian-12-standard_.*_${arch}" | sort -V | tail -1 || true)
fi
[ -n "$template" ] || die "Couldn't find a debian-12-standard template (is the host online?)."
if pveam list "$TEMPLATE_STORAGE" 2>/dev/null | grep -q "/${template}"; then
  msg_ok "Template $template is ready"
else
  msg_info "Downloading template $template"
  pveam download "$TEMPLATE_STORAGE" "$template" >/dev/null
  msg_ok "Downloaded template $template"
fi

# ---------- container ----------
msg_info "Creating LXC container $CTID"
# shellcheck disable=SC2054  # commas inside --features are intended
create=(pct create "$CTID" "${TEMPLATE_STORAGE}:vztmpl/${template}"
  --hostname "$CT_HOSTNAME" --cores "$CORES" --memory "$MEMORY" --swap "$SWAP"
  --rootfs "${STORAGE}:${DISK}" --unprivileged 1 --features nesting=1,keyctl=1
  --net0 "$net" --onboot 1 --ostype debian --tags arrhub
  --description "ArrHub · http://<ip>:${ARRHUB_PORT}")
if [ -n "$SSH_KEY_FILE" ]; then create+=(--ssh-public-keys "$SSH_KEY_FILE"); fi
"${create[@]}" --password "$ROOT_PASSWORD" >/dev/null
msg_ok "Created LXC container $CTID ($CT_HOSTNAME)"
msg_info "Starting the container"
pct start "$CTID"
msg_ok "Started the container"

msg_info "Waiting for the container's network"
net_ok() {
  pct exec "$CTID" -- sh -c 'getent hosts github.com >/dev/null 2>&1 ||
    { command -v curl >/dev/null && curl -fsS -o /dev/null --max-time 5 https://github.com; }' >/dev/null 2>&1
}
for _ in $(seq 1 60); do net_ok && break; sleep 2; done
net_ok || die "Container $CTID has no internet/DNS. Check the bridge, IP and gateway, then run scripts/install.sh inside it (pct enter $CTID)."
msg_ok "Network is up"

# ---------- ArrHub ----------
installer=$(mktemp)
trap 'spin_stop; rm -f "$installer"' EXIT
self="${BASH_SOURCE[0]:-}"
if [ -n "$self" ] && [ -f "$self" ] && [ -f "$(dirname "$self")/install.sh" ]; then  # run from a checkout
  cp "$(dirname "$self")/install.sh" "$installer"
else
  curl -fsSL "$RAW_BASE/scripts/install.sh" -o "$installer" || die "Couldn't download install.sh."
fi
pct push "$CTID" "$installer" /root/arrhub-install.sh --perms 0755
host_tz=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || echo UTC)
pct exec "$CTID" -- env TERM="${TERM:-xterm}" ARRHUB_PORT="$ARRHUB_PORT" ARRHUB_UPDATER="$ARRHUB_UPDATER" \
  ARRHUB_TZ="$host_tz" ARRHUB_CALLED_FROM_PVE=1 bash /root/arrhub-install.sh

ct_ip=$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}')
pct set "$CTID" --description "ArrHub · http://${ct_ip:-<ip>}:${ARRHUB_PORT}" >/dev/null 2>&1 || true
msg_ok "Completed successfully"

echo
echo "  ${GN}🚀 ${APP} is ready!${CL} Open it and create your admin account (the first visitor creates it):"
echo "     ${BOLD}${BL}http://${ct_ip:-<container-ip>}:${ARRHUB_PORT}${CL}"
echo
if [ "$GENERATED_PW" = 1 ]; then
  echo "  🔑 Root login:  ${BOLD}root${CL} / ${BOLD}${ROOT_PASSWORD}${CL}   ${YW}(generated: save it now, it isn't shown again)${CL}"
else
  echo "  🔑 Root login:  root / the password you chose"
fi
echo "  💻 Shell:       pct enter $CTID"
echo "  🔄 Update:      run ${DGN}arrhub-update${CL} in the container, or use Settings → Updates in ArrHub"
if [ "$IP" = dhcp ]; then echo "  📌 Tip:         the IP came from DHCP. Reserve it on your router so the address doesn't change."; fi
echo
