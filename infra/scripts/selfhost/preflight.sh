# shellcheck shell=bash
# Host checks + the packages setup needs. Sourced by infra/selfhost/varic; uses lib.sh.

install_deps() {
  export DEBIAN_FRONTEND=noninteractive
  say "packages: curl, openssl, certbot"
  # Fresh cloud VMs run unattended-upgrades in their first minutes and hold the dpkg lock;
  # every apt-get (ours and nodesource's) then failed at once with exit 100 (self-host e2e,
  # 2026-10-03). This makes apt WAIT for the lock instead. Harmless to leave in place.
  echo 'DPkg::Lock::Timeout "600";' > /etc/apt/apt.conf.d/90varic-lock-wait
  apt-get update -q
  apt-get install -y -q ca-certificates curl openssl certbot
  if ! command -v docker >/dev/null; then
    say "docker (get.docker.com)"
    curl -fsSL https://get.docker.com | sh
  fi
  systemctl enable --now docker
}

require_compose() {
  local v; v="$(docker compose version --short 2>/dev/null | sed 's/^v//')"
  [ -n "$v" ] || die "docker compose v2 plugin missing"
  [ "$(printf '%s\n2.24.0\n' "$v" | sort -V | head -n1)" = 2.24.0 ] || die "docker compose $v < 2.24; upgrade docker"
}

# Building the images on a 4 GB box needs headroom.
ensure_memory() {
  local mem_kb swap_kb
  mem_kb="$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)"
  swap_kb="$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)"
  [ "$mem_kb" -lt $((6 * 1024 * 1024)) ] && [ "$swap_kb" -lt $((2 * 1024 * 1024)) ] || return 0
  swapon --show=NAME --noheadings | grep -qx /swapfile && return 0
  say "RAM $((mem_kb / 1024)) MB, swap $((swap_kb / 1024)) MB → adding a 2G /swapfile"
  [ -f /swapfile ] || { fallocate -l 2G /swapfile; chmod 600 /swapfile; mkswap /swapfile >/dev/null; }
  swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >>/etc/fstab
}

# Our own nginx holding them is a re-run, not a conflict.
require_ports_free() {
  [ -n "$(dc ps -q nginx 2>/dev/null)" ] && return 0
  local busy; busy="$(ss -Hltnp '( sport = :80 or sport = :443 )' 2>/dev/null)"
  [ -z "$busy" ] || die "ports 80/443 are taken:
$busy"
}

check_dns() {
  local domain="$1" skip="$2" ip resolved
  ip="$(curl -fsS4 --max-time 10 https://api.ipify.org || true)"
  # getent exits 2 on an unknown name: under pipefail that must be an answer, not an exit.
  resolved="$({ getent ahostsv4 "$domain" || true; } | awk '{print $1}' | sort -u | tr '\n' ' ')"
  if [ -n "$ip" ] && [[ " $resolved" == *" $ip "* ]]; then say "DNS: $domain → $ip"; return 0; fi
  local msg
  if [ -z "$resolved" ]; then
    msg="DNS: $domain does not resolve, this host is ${ip:-unknown}."
  else
    msg="DNS: $domain resolves to [${resolved% }], this host is ${ip:-unknown}."
  fi
  msg="$msg Point an A record here; certbot fails until it does."
  [ "$skip" = 1 ] && { warn "$msg (--skip-dns-check: continuing)"; return 0; }
  die "$msg Re-run with --skip-dns-check to continue anyway."
}
