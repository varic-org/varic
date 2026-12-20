#!/usr/bin/env bash
# Look after a box from the box itself: is it working, restart it, take it off this machine.
#
#   sudo varic-box status
#   sudo varic-box restart
#   sudo varic-box uninstall [--keep-data]
#
# Installed root-owned at /usr/local/bin/varic-box by install_host_agent.sh, and run from the
# bundle by /box/status.sh, /box/restart.sh and /box/uninstall.sh, so a box installed before
# this file existed has all three too.
#
# UNINSTALL REMOVES ONLY WHAT THE INSTALLER PUT HERE, BY EXACT NAME. Every path below is a
# constant the installer names (infra/scripts/install_host_agent.sh; test_box_ctl.py holds the
# two in step). Nothing is read from host.env into an `rm`, and no pattern is ever expanded
# into one: a substring match on `varic-` once removed a whole varic deployment that shared
# the host with a box (work.BOX_CONTAINER). A workspace root someone moved with
# --workspace-root is named and LEFT.
#
# What it leaves, on purpose: the container runtime, node, git, gh, the model CLIs npm
# installed globally, and pulled images. Other things on the machine may use them.
set -euo pipefail

AGENT_USER="varic-host"
RUNNER_USER="varic-runner"
AGENT_UNIT="varic-host-agent"
EGRESS_UNIT="varic-cage-egress"
CAGE_NET="varic-setup-cage"
ENV_FILE="/etc/varic-host/host.env"
# The agent writes "<unix time> <http status>" here after every answer from the server.
CONTACT_FILE="/run/varic-host/last-contact"
# The agent asks for work every few seconds; this long without an answer is a lost connection.
CONTACT_STALE_S=120
WORKSPACE_ROOT_DEFAULT="/var/lib/varic-host/workspaces"
# The containers a box makes (work.BOX_CONTAINER): a setup cage, a setup box with Docker,
# an agent sandbox, a relay.
BOX_CONTAINER='^varic-(setup-[0-9]+-[0-9]+|setup-p[a-z0-9-]+-w[0-9]+|agent-.+|relay(-net)?(-[0-9a-f]{10})?)$'

# The software and its config. Gone on every uninstall.
PROGRAM_PATHS="
/etc/systemd/system/varic-host-agent.service
/etc/systemd/system/varic-box-runner@.service
/etc/systemd/system/varic-box-runner@.service.d
/etc/systemd/system/varic-box.slice
/etc/systemd/system/varic-box.slice.d
/etc/systemd/system/varic-cage-egress.service
/usr/local/sbin/varic-cage-egress
/etc/sudoers.d/varic-host
/run/varic-cage-egress.ok
/run/varic-host
/opt/varic-host
/opt/varic-box
/etc/varic-host
/etc/varic-box-runner
"
# What the work left behind: clones, agent chats, logs. Kept with --keep-data.
DATA_PATHS="
/var/log/varic-box
/var/lib/varic-host
/var/lib/varic-runner
"
SELF="/usr/local/bin/varic-box"
# The server's, not the box's (infra/scripts/selfhost/box_isolation.sh): never removed here.
ISOLATION="/usr/local/sbin/varic-box-isolation"

# A test points this at a scratch directory; on a box it is empty and the paths are the real ones.
ROOT="${VARIC_BOX_ROOT:-}"
case "$ROOT" in ''|/*) ;; *) echo "varic-box: VARIC_BOX_ROOT must be an absolute path" >&2; exit 2 ;; esac
ROOT="${ROOT%/}"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '  \033[32mok\033[0m   %s\n' "$*"; }
warn() { printf '  \033[33mwarn\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }
die()  { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

need_root() { [ "$(id -u)" -eq 0 ] || die "Run it with sudo: sudo varic-box $1"; }
installed() { [ -e "$ROOT$ENV_FILE" ] || [ -e "$ROOT/etc/systemd/system/$AGENT_UNIT.service" ]; }
setting() {  # name — one value from host.env, never the token
  [ "$1" != VARIC_HOST_TOKEN ] || return 0
  sed -n "s/^$1=//p" "$ROOT$ENV_FILE" 2>/dev/null | head -1 || true
}

# ── status ────────────────────────────────────────────────────────────────────
ago() {  # seconds — "12 seconds", "3 minutes", "2 hours"
  if [ "$1" -lt 90 ]; then echo "$1 seconds"
  elif [ "$1" -lt 5400 ]; then echo "$(( $1 / 60 )) minutes"
  else echo "$(( $1 / 3600 )) hours"; fi
}

reachable() {  # url — 0: the server gave an HTTP answer just now; 1: it did not; 2: cannot tell
  command -v curl >/dev/null 2>&1 || return 2
  # curl has a different exit code for every way of failing (6 no such host, 7 refused,
  # 28 timed out, ...): all of them are "did not answer".
  curl -s -m "${VARIC_BOX_PROBE_S:-8}" -o /dev/null "$1/" >/dev/null 2>&1 || return 1
}

contact() {  # url — did the server answer lately, and did it accept this box
  # The agent's own record first: it knows whether the TOKEN was accepted. An agent that
  # cannot reach its server exits and is restarted every few seconds, so "how long has it
  # been up" says nothing; when the record is missing or old, this machine asks the server
  # itself.
  local at="" code="" age="" can=0
  if [ -r "$ROOT$CONTACT_FILE" ]; then read -r at code < "$ROOT$CONTACT_FILE" || true; fi
  case "$at" in ''|*[!0-9]*) age="" ;; *) age=$(( $(date +%s) - at )); [ "$age" -ge 0 ] || age=0 ;; esac
  if [ -z "$age" ] || [ "$age" -gt "$CONTACT_STALE_S" ]; then
    reachable "$1" || can=$?
    if [ "$can" = 1 ]; then
      bad "this machine cannot reach $1 — check the network, the address and that the server is up"
      return 1
    fi
    if [ -z "$age" ]; then
      warn "no answer from the server recorded yet (the agent has just started, or was installed before this check)"
      return 0
    fi
    bad "the agent has had no answer from $1 for $(ago "$age") — restart it: sudo varic-box restart"
    return 1
  fi
  case "$code" in
    401|403) bad "$1 refused this worker's token $(ago "$age") ago — reinstall it: Settings → Worker → Reinstall gives the command to run here"; return 1 ;;
    404) bad "$1 answered $(ago "$age") ago, but does not serve workers — check the address"; return 1 ;;
  esac
  ok "the server answered $(ago "$age") ago"
}

cmd_status() {
  installed || die "No varic worker is installed on this machine."
  [ -r "$ROOT$ENV_FILE" ] || need_root status
  local rc=0 state enabled url name min free runners version
  state="$(systemctl is-active "$AGENT_UNIT" 2>/dev/null || true)"
  enabled="$(systemctl is-enabled "$AGENT_UNIT" 2>/dev/null || true)"
  url="$(setting VARIC_URL)"; name="$(setting VARIC_HOST_NAME)"
  min="$(setting VARIC_HOST_MIN_FREE_GB)"; min="${min:-10}"
  say "varic worker${name:+ $name}"
  if [ "$state" = active ]; then
    ok "agent running (starts at boot: ${enabled:-unknown})"
  else
    bad "agent ${state:-not running} — start it with: sudo varic-box restart"; rc=1
  fi
  [ -n "$url" ] && ok "linked to $url" || { bad "not linked to a varic server ($ENV_FILE)"; rc=1; }
  if [ "$state" = active ] && [ -n "$url" ]; then contact "$url" || rc=1; fi
  runners="$(systemctl list-units --no-legend --state=active 'varic-box-runner@*' 2>/dev/null | grep -c . || true)"
  ok "$runners ticket or scan run(s) in progress"
  free="$(df -Pk "$ROOT/" 2>/dev/null | awk 'NR == 2 {print int($4 / 1048576)}' || true)"
  if [ -n "$free" ] && [ "$free" -lt "$min" ]; then
    bad "$free GB free — the worker stops taking work below $min GB"; rc=1
  elif [ -n "$free" ]; then
    ok "$free GB free (stops taking work below $min GB)"
  fi
  version="$(sed -n 's/^release=//p' "$ROOT/etc/varic-host/versions" 2>/dev/null | head -1 || true)"
  if [ -n "$version" ]; then ok "varic v$version"; fi
  version="$(sed -n 's/^runner=//p' "$ROOT/etc/varic-host/versions" 2>/dev/null | head -1 || true)"
  if [ -n "$version" ]; then ok "runner version $(printf '%s' "$version" | cut -c1-12)"; fi
  [ "$rc" -eq 0 ] || printf '\nLogs: sudo journalctl -u %s -n 50\n' "$AGENT_UNIT"
  return "$rc"
}

# ── restart ───────────────────────────────────────────────────────────────────
# Ticket and scan runs are their own units, outside the agent's cgroup: they keep running and
# the restarted agent adopts them. A setup or an agent turn in progress is cut off.
cmd_restart() {
  need_root restart
  installed || die "No varic worker is installed on this machine."
  say "restarting the varic worker agent"
  systemctl daemon-reload || true
  systemctl restart "$AGENT_UNIT" || die "The agent did not restart. Logs: sudo journalctl -u $AGENT_UNIT -n 50"
  # The setup container's firewall reads VARIC_PRIVATE_ALLOW from host.env too (R797): an edit
  # there takes effect with this restart, not only at the next boot.
  if [ -f "$ROOT/etc/systemd/system/$EGRESS_UNIT.service" ]; then
    systemctl restart "$EGRESS_UNIT" || warn "The setup container firewall did not apply, so setup containers stay off the network. Logs: sudo journalctl -u $EGRESS_UNIT -n 50"
  fi
  # Long enough for an agent that refuses its config to have exited (it is then "activating",
  # waiting to be restarted): its own last line says why, e.g. a bad VARIC_PRIVATE_ALLOW entry.
  sleep "${VARIC_BOX_SETTLE_S:-5}"
  if [ "$(systemctl is-active "$AGENT_UNIT" 2>/dev/null || true)" != active ]; then
    local why
    why="$(journalctl -u "$AGENT_UNIT" -n 50 --no-pager -o cat 2>/dev/null \
      | grep -vE "^$AGENT_UNIT\.service: |^(Started|Starting|Stopped|Stopping) " | tail -n1 || true)"
    bad "the agent did not stay up${why:+: $why}"
    die "Fix $ENV_FILE, then: sudo varic-box restart. Logs: sudo journalctl -u $AGENT_UNIT -n 50"
  fi
  cmd_status
}

# ── uninstall ─────────────────────────────────────────────────────────────────
remove() {  # one path from the lists above, and nothing else
  local path="$1"
  case "$path" in /etc/*|/opt/*|/usr/local/*|/var/log/*|/var/lib/*|/run/*) ;; *) die "varic-box: refusing to remove $path" ;; esac
  [ -e "$ROOT$path" ] || [ -L "$ROOT$path" ] || return 0
  rm -rf -- "$ROOT$path"
  ok "removed $path"
}

stop_unit() {  # unit — stop and disable, quietly when it was never there
  systemctl stop "$1" >/dev/null 2>&1 || true
  systemctl disable "$1" >/dev/null 2>&1 || true
}

box_containers() {  # runtime-as-argv... — remove the containers a box made, by exact name
  local id name
  "$@" ps -a --format '{{.ID}} {{.Names}}' 2>/dev/null | while read -r id name; do
    [ -n "$id" ] && printf '%s' "$name" | grep -Eq "$BOX_CONTAINER" || continue
    "$@" rm --force "$id" >/dev/null 2>&1 && ok "removed container $name"
  done
}

drop_chain() {  # parent, chain, subnet — the cage's egress guard (varic_cage_egress.sh)
  command -v iptables >/dev/null 2>&1 || return 0
  [ -z "$3" ] || iptables -D "$1" -s "$3" -j "$2" >/dev/null 2>&1 || true
  iptables -F "$2" >/dev/null 2>&1 || true
  iptables -X "$2" >/dev/null 2>&1 || true
}

remove_user() {  # user, keep-home(0|1)
  id "$1" >/dev/null 2>&1 || return 0
  pkill -KILL -u "$1" >/dev/null 2>&1 || true
  if [ "$2" = 1 ]; then userdel "$1" >/dev/null 2>&1 || true; else userdel -r "$1" >/dev/null 2>&1 || userdel "$1" >/dev/null 2>&1 || true; fi
  id "$1" >/dev/null 2>&1 && warn "could not remove the user $1" || ok "removed the user $1"
}

cmd_uninstall() {
  local keep=0 path custom="" subnet=""
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --keep-data) keep=1; shift ;;
      *) die "unknown option: $1 (uninstall takes only --keep-data)" ;;
    esac
  done
  need_root uninstall
  [ "$(uname -s)" = Linux ] || die "Workers run on Linux."
  local url name
  url="$(setting VARIC_URL)"; name="$(setting VARIC_HOST_NAME)"
  custom="$(setting VARIC_WORKSPACE_ROOT)"
  [ "$custom" = "$WORKSPACE_ROOT_DEFAULT" ] && custom=""

  say "stopping the worker"
  stop_unit "$AGENT_UNIT"
  systemctl stop 'varic-box-runner@*' >/dev/null 2>&1 || true
  stop_unit "$EGRESS_UNIT"
  ok "agent and runs stopped"

  say "removing its containers and network"
  if command -v docker >/dev/null 2>&1; then
    # Each step stands alone: a docker daemon that is down must not stop the uninstall.
    box_containers docker || true
    subnet="$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' "$CAGE_NET" 2>/dev/null | awk '{print $1}' || true)"
    drop_chain DOCKER-USER VARIC-CAGE "$subnet"
    drop_chain INPUT VARIC-CAGE-IN "$subnet"
    if docker network rm "$CAGE_NET" >/dev/null 2>&1; then ok "removed network $CAGE_NET"; fi
  fi
  if command -v podman >/dev/null 2>&1 && id "$AGENT_USER" >/dev/null 2>&1; then
    # Rootless: the agent's containers are its own user's, and root's podman cannot see them.
    (cd / && box_containers runuser -u "$AGENT_USER" -- podman) || true
  fi

  say "removing the software"
  for path in $PROGRAM_PATHS; do remove "$path"; done
  systemctl daemon-reload >/dev/null 2>&1 || true
  systemctl reset-failed "$AGENT_UNIT" "$EGRESS_UNIT" >/dev/null 2>&1 || true

  if [ "$keep" = 1 ]; then
    say "keeping the data (--keep-data)"
    for path in $DATA_PATHS; do
      if [ -e "$ROOT$path" ]; then warn "left $path"; fi
    done
  else
    say "removing clones, chats and logs"
    for path in $DATA_PATHS; do remove "$path"; done
  fi
  remove_user "$RUNNER_USER" "$keep"
  remove_user "$AGENT_USER" "$keep"
  # A varic server on this machine keeps its own guard; only this box's users leave it.
  if [ -x "$ROOT$ISOLATION" ]; then
    if "$ROOT$ISOLATION" rules >/dev/null 2>&1; then ok "the server's guard no longer names this worker's users"
    else warn "could not refresh the server's guard: sudo $ISOLATION rules"; fi
  fi
  [ -z "$custom" ] || warn "left $custom — this worker's workspaces were moved there; remove it by hand"
  remove "$SELF"

  printf '\n\033[32mThe varic worker is off this machine.\033[0m\n'
  printf 'Left in place: the container runtime, node, git, gh and the model CLIs.\n'
  # The app offers removal only for a box that is offline (onboardingState.boxAdminActions),
  # which this one now is.
  printf 'In varic, %s still lists this server, now as offline. A workspace admin removes it there:\n' \
    "${url:-your workspace}${name:+ ($name)}"
  printf 'open a project, then its checklist, Worker → Change → Remove.\n'
}

CMD="${1:-}"; [ "$#" -gt 0 ] && shift || true
case "$CMD" in
  status) cmd_status ;;
  restart) cmd_restart ;;
  uninstall) cmd_uninstall "$@" ;;
  *) echo "usage: varic-box {status|restart|uninstall [--keep-data]}" >&2; exit 2 ;;
esac
