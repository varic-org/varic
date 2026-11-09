#!/usr/bin/env bash
# Keep a box that shares this machine with the varic server off the server's insides (R680).
#
#   sudo bash box_isolation.sh apply     # rules now + varic-box-isolation.service for boots
#   sudo bash box_isolation.sh refresh   # apply again, only where it was applied (varic update)
#   sudo bash box_isolation.sh remove    # every rule, the unit and the installed copy
#   sudo bash box_isolation.sh check     # exit 0 only when every rule is in place
#   varic-box-isolation rules            # what the unit runs: rebuild the rules, install nothing
#
# What it walls off: the server's compose network (postgres, redis, backend, boxlink, renderer:
# every compose network labelled `core`, or VARIC_SERVER_NETWORKS). Two doors in, both closed
# but for the front door, nginx's published 80/443 (a DNAT'd connection to port 80 or 443):
#   DOCKER-USER  any container NOT on that network: setup cages, the agent relay, sandboxes,
#                anything else docker runs here. The server's own containers are untouched.
#   OUTPUT       the box's users (varic-host, varic-runner): an agent with the sandbox off and
#                every ticket run on the host itself, which would otherwise dial 172.x:5432.
# Replies (ESTABLISHED,RELATED) pass, and so does the internet: neither chain matches it.
#
# What it does NOT do, on purpose (docs/SELF_HOSTING.md, Boxes): stop a user in the docker
# group. varic-host is in it, so the box is root over the server's data on this machine. That
# is accepted for a trial or a small team; a team runs its box on a separate machine.
#
# Idempotent and never unguarded: the chain is built whole as VARIC-SERVER-NEW, jumped to, and
# only then is the old one let go and the new one renamed. IPv4 only: the compose network has
# IPv6 off. A network re-created outside varic (a new subnet) is unguarded until the next
# `refresh` or reboot; `check` says so.
set -euo pipefail

CHAIN=VARIC-SERVER
UNIT_NAME=varic-box-isolation
# A test points this at a scratch directory; on a server it is empty and the paths are real.
ROOT="${VARIC_ISOLATION_ROOT:-}"
BIN="/usr/local/sbin/varic-box-isolation"
UNIT="/etc/systemd/system/$UNIT_NAME.service"
BOX_USERS="${VARIC_BOX_USERS:-varic-host varic-runner}"
FRONT_DOOR="80,443"

say()  { printf '==> %s\n' "$*"; }
ok()   { printf '  ok   %s\n' "$*"; }
bad()  { printf '  FAIL %s\n' "$*"; }
die()  { printf 'box-isolation: %s\n' "$*" >&2; exit 1; }
need_root() { [ "$(id -u)" = 0 ] || die "run it as root: sudo bash $0 $1"; }

networks() {
  if [ -n "${VARIC_SERVER_NETWORKS:-}" ]; then
    # shellcheck disable=SC2086  # a word list
    printf '%s\n' $VARIC_SERVER_NETWORKS
  else
    docker network ls -q --filter label=com.docker.compose.network=core
  fi
}

subnets() {  # IPv4 subnets of the server's networks, one a line
  local net
  for net in $(networks); do
    docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' "$net" 2>/dev/null || true
  done | tr ' ' '\n' | grep -E '^[0-9.]+/[0-9]+$' | sort -u || true
}

uids() {  # the box users that exist here
  local u
  for u in $BOX_USERS; do id -u "$u" 2>/dev/null || true; done
}

jumps() {  # chain — every jump to it, as `parent spec...`, one a line
  local parent
  for parent in DOCKER-USER OUTPUT; do
    iptables -S "$parent" 2>/dev/null | awk -v p="$parent" -v c="$1" \
      '$1 == "-A" && $2 == p && $NF == c && $(NF-1) == "-j" { $1 = ""; $2 = ""; sub(/^  /, ""); print p " " $0 }'
  done
}

drop_chain() {  # chain — its jumps, its rules, itself; quiet when it is not there
  local parent spec found
  found="$(jumps "$1")"
  set -f
  while read -r parent spec; do
    # shellcheck disable=SC2086  # a spec is its argument list
    [ -z "$parent" ] || iptables -D "$parent" $spec
  done <<<"$found"
  set +f
  iptables -F "$1" >/dev/null 2>&1 || true
  iptables -X "$1" >/dev/null 2>&1 || true
}

rules() {
  local nets uidlist s u
  nets="$(subnets)"
  uidlist="$(uids)"
  drop_chain "$CHAIN-NEW"
  if [ -z "$nets" ]; then
    drop_chain "$CHAIN"
    echo "box-isolation: no server network here — nothing to guard" >&2
    return 0
  fi
  # docker creates DOCKER-USER when it starts; the unit runs After=docker.service.
  iptables -N DOCKER-USER 2>/dev/null || true
  iptables -N "$CHAIN-NEW"
  iptables -A "$CHAIN-NEW" -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN
  iptables -A "$CHAIN-NEW" -p tcp -m multiport --dports "$FRONT_DOOR" -m conntrack --ctstate DNAT -j RETURN
  iptables -A "$CHAIN-NEW" -j DROP
  for s in $nets; do
    iptables -I DOCKER-USER 1 ! -s "$s" -d "$s" -j "$CHAIN-NEW"
    for u in $uidlist; do
      iptables -I OUTPUT 1 -d "$s" -m owner --uid-owner "$u" -j "$CHAIN-NEW"
    done
  done
  drop_chain "$CHAIN"
  iptables -E "$CHAIN-NEW" "$CHAIN"
  echo "box-isolation: only ports $FRONT_DOOR of $(echo "$nets" | tr '\n' ' ')reachable from other containers and uids [$(echo "$uidlist" | tr '\n' ' ' | sed 's/ $//')]"
}

write_unit() {
  mkdir -p "$ROOT$(dirname "$UNIT")"
  cat >"$ROOT$UNIT" <<EOF
# Written by infra/scripts/selfhost/box_isolation.sh apply. iptables rules do not survive a
# reboot and docker rebuilds its chains when it starts: PartOf brings them back with docker.
[Unit]
Description=varic: worker containers and worker users reach this server only through its front door
After=docker.service
Requires=docker.service
PartOf=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$BIN rules

[Install]
WantedBy=multi-user.target docker.service
EOF
}

applied() { [ -e "$ROOT$BIN" ] || [ -e "$ROOT$UNIT" ]; }

cmd_apply() {
  need_root apply
  command -v iptables >/dev/null 2>&1 || die "no iptables on this machine"
  mkdir -p "$ROOT$(dirname "$BIN")"
  [ "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")" = "$ROOT$BIN" ] \
    || install -m 755 "${BASH_SOURCE[0]}" "$ROOT$BIN"
  write_unit
  rules
  systemctl daemon-reload
  systemctl enable "$UNIT_NAME" >/dev/null 2>&1
}

cmd_remove() {
  need_root remove
  systemctl disable "$UNIT_NAME" >/dev/null 2>&1 || true
  drop_chain "$CHAIN-NEW"
  drop_chain "$CHAIN"
  rm -f "$ROOT$UNIT" "$ROOT$BIN"
  systemctl daemon-reload >/dev/null 2>&1 || true
  echo "box-isolation: removed"
}

published() {  # name and host ports of the server's containers, one container a line
  local net
  for net in $(networks); do
    docker ps --filter "network=$net" --format '{{.Names}} {{.Ports}}' 2>/dev/null || true
  done | sort -u
}

cmd_check() {
  local fail=0 nets uidlist s u name ports p
  need_root check
  say "worker isolation: can a worker on this machine reach the server's insides?"
  nets="$(subnets)"
  uidlist="$(uids)"
  if [ -z "$nets" ]; then bad "no server network found (VARIC_SERVER_NETWORKS?)"; return 1; fi
  if iptables -S "$CHAIN" 2>/dev/null | grep -qx -- "-A $CHAIN -j DROP"; then
    ok "$CHAIN drops all but replies and ports $FRONT_DOOR"
  else
    bad "$CHAIN missing — run: sudo bash $0 apply"; fail=1
  fi
  for s in $nets; do
    if iptables -C DOCKER-USER ! -s "$s" -d "$s" -j "$CHAIN" >/dev/null 2>&1; then
      ok "other containers -> $s guarded"
    else
      bad "other containers -> $s NOT guarded (a re-created network?) — run: sudo bash $0 apply"; fail=1
    fi
    for u in $uidlist; do
      if iptables -C OUTPUT -d "$s" -m owner --uid-owner "$u" -j "$CHAIN" >/dev/null 2>&1; then
        ok "uid $u -> $s guarded"
      else
        bad "uid $u -> $s NOT guarded — run: sudo bash $0 apply"; fail=1
      fi
    done
  done
  [ -n "$uidlist" ] || ok "no worker users on this machine (${BOX_USERS})"
  while read -r name ports; do
    [ -n "$name" ] || continue
    for p in $(printf '%s' "$ports" | grep -oE ':[0-9]+->' | tr -d ':>-' | sort -u); do
      case ",$FRONT_DOOR," in
        *",$p,"*) ;;
        *) bad "$name publishes port $p on the host: only $FRONT_DOOR may be published"; fail=1 ;;
      esac
    done
  done < <(published)
  if systemctl is-enabled "$UNIT_NAME" >/dev/null 2>&1; then
    ok "$UNIT_NAME.service enabled (back after a reboot)"
  else
    bad "$UNIT_NAME.service not enabled — the rules go at the next reboot"; fail=1
  fi
  return "$fail"
}

CMD="${1:-}"
case "$CMD" in
  apply) cmd_apply ;;
  refresh)
    if applied; then cmd_apply; else echo "box-isolation: not applied on this machine — nothing to refresh"; fi ;;
  remove) cmd_remove ;;
  check) cmd_check ;;
  rules) need_root rules; rules ;;
  *) echo "usage: $0 {apply|refresh|remove|check}" >&2; exit 2 ;;
esac
