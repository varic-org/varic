#!/usr/bin/env bash
# Run a worker box on THIS machine against THIS checkout's stack — the customer's server step,
# locally, so a cloud project's setup / tickets / rulebook scan run the way they do on uat.
#
#   bash infra/scripts/local_box.sh '<install command copied from the app>'   # enroll, then run
#   bash infra/scripts/local_box.sh                                           # run the last box again
#   bash infra/scripts/local_box.sh --check                                   # routes only, start nothing
#
# WHAT IS THE SAME AS A BOX. The install command is the one the app shows (Add a server), so its
# URL is PUBLIC_APP_URL: this checkout's front door (docker-compose.yml `front`), which routes
# /box/install.sh, /box/<bundle>, /box/ws|rpc/, /llm/ and /api/ from the same nginx snippets uat
# uses. The token is spent on the same POST /api/devtools/host/enroll/ install.sh makes. The
# agent's environment is what install_host_agent.sh writes into host.env, started from an EMPTY
# environment the way systemd starts the unit: no inherited CLAUDE_* session, no personal model
# key, and its own CLAUDE_CONFIG_DIR, so the CLI cannot find a personal login and send it to the
# /llm/ proxy instead of the job token (seen in the 2026-09-27 local e2e).
#
# The SOFTWARE is the box's too: the bundle is built from HEAD, fetched from the front door and
# installed the way install_host_agent.sh installs it -- the agent as a wheel in its own venv,
# the runner laid out with its RUNNER_PKGS in a venv holding only `requests` -- and run with no
# PYTHONPATH and not from inside the checkout. A module the bundle forgot fails here as it
# would on a customer's server (2026-09-27: setup died on every real box, never on a local one,
# because PYTHONPATH=services/ supplied the missing package). So an edit reaches this box when
# it is COMMITTED and the box restarted, as it reaches a real one on the next release.
#
# WHAT IS NOT. The launcher is `subprocess` (runner children as processes, pid and log files
# under .local-box/) because a Mac has no systemd.
#
# Everything it keeps is under .local-box/ (gitignored): the installed software and its venvs,
# and per box its token (600), workspaces, runner state and CLI config.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
. "$ROOT/infra/scripts/env_worktree.sh"
STATE="$ROOT/.local-box"

say()  { printf '%s\n' "$*"; }
die()  { printf '✗ %s\n' "$*" >&2; exit 1; }
code() { curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$@" 2>/dev/null || echo 000; }

CHECK=0
CMD=""
case "${1:-}" in
  --check) CHECK=1 ;;
  -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) CMD="${1:-}" ;;
esac

PUBLIC="$(sed -n 's/^PUBLIC_APP_URL=//p' "$ROOT/.env" 2>/dev/null | tail -n 1 || true)"
PUBLIC="${PUBLIC:-http://localhost:${VARIC_FRONT_PORT:-5175}}"

if [ -n "$CMD" ]; then
  URL="$(printf '%s' "$CMD" | sed -n 's#.*curl -fsSL \([^ ]*\)/box/install\.sh.*#\1#p')"
  TOKEN="$(printf '%s' "$CMD" | sed -n 's#.*--token \([^ ]*\).*#\1#p')"
  [ -n "$URL" ] && [ -n "$TOKEN" ] || die "not an install command: paste the whole 'curl -fsSL …/box/install.sh | sudo sh -s -- --token vbx_…' line."
  [ "$URL" = "$PUBLIC" ] || die "that command points at $URL, but this checkout's PUBLIC_APP_URL is $PUBLIC — it came from another stack, or the backend has a stale PUBLIC_APP_URL (docker compose up -d)."
elif [ -f "$STATE/current" ]; then
  URL="$(sed -n 's/^VARIC_URL=//p' "$STATE/$(cat "$STATE/current")/box.env")"
else
  URL="$PUBLIC"
  [ "$CHECK" = "1" ] || die "no box enrolled here yet. In the app: Add a server → copy the command → bash $0 '<command>'"
fi

# ── the front door answers every route a box uses, exactly as uat's nginx does ─────────
bash "$ROOT/infra/scripts/box_bundle.sh" "$ROOT/.box-releases"
c=$(code "$URL/box/install.sh"); [ "$c" = 200 ] || die "$URL/box/install.sh → $c. Is the front door up? docker compose up -d front"
curl -fsS "$URL/box/install.sh" | grep -qF "VARIC_URL=\"$URL\"" \
  || die "$URL/box/install.sh renders a different VARIC_URL — the backend's PUBLIC_APP_URL is stale (docker compose up -d)."
say "✓ $URL/box/install.sh renders VARIC_URL=$URL"
c=$(code "$URL/box/varic-host.tar.gz"); [ "$c" = 200 ] || die "$URL/box/varic-host.tar.gz → $c"
say "✓ $URL/box/varic-host.tar.gz"
# No token: boxlink's own refusal (401), not nginx's 404 or 502, proves the route reaches it.
c=$(code -X POST "$URL/llm/anthropic/v1/messages"); [ "$c" = 401 ] || die "$URL/llm/ → $c, want boxlink's 401"
say "✓ $URL/llm/ reaches boxlink (401 without a job token)"
c=$(code -X POST "$URL/box/rpc/poll/"); [ "$c" = 401 ] || die "$URL/box/rpc/ → $c, want boxlink's 401"
say "✓ $URL/box/rpc/ reaches boxlink (401 without a box token)"
[ "$CHECK" = "0" ] || exit 0

# ── enroll: the same POST install.sh makes, spending the single-use install token ──────
if [ -n "$CMD" ]; then
  ANSWER="$(curl -sS -X POST -H 'Content-Type: application/json' \
    -d "{\"install_token\":\"$TOKEN\",\"hostname\":\"$(hostname -s)\",\"os\":\"$(uname -s) $(uname -r) (local box)\"}" \
    -w '\n%{http_code}' "$URL/api/devtools/host/enroll/")"
  [ "$(printf '%s' "$ANSWER" | tail -n 1)" = 200 ] || die "enroll refused: $ANSWER"
  JSON="$(printf '%s' "$ANSWER" | sed '$d')"
  BOX_TOKEN="$(printf '%s' "$JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
  NAME="$(printf '%s' "$JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["box_name"])')"
  mkdir -p "$STATE/$NAME"
  ( umask 077; printf 'VARIC_URL=%s\nVARIC_HOST_TOKEN=%s\nVARIC_HOST_NAME=%s\n' "$URL" "$BOX_TOKEN" "$NAME" > "$STATE/$NAME/box.env" )
  printf '%s' "$NAME" > "$STATE/current"
  say "✓ enrolled as $NAME"
fi
NAME="$(cat "$STATE/current")"
BOX="$STATE/$NAME"

# ── the software: the bundle the front door just served, installed as the installer does ─
SW="$STATE/software"
rm -rf "$SW.new"; mkdir -p "$SW.new"
curl -fsS "$URL/box/varic-host.tar.gz" | tar -xzf - -C "$SW.new" 2>/dev/null || die "could not unpack $URL/box/varic-host.tar.gz"
rm -rf "$SW"; mv "$SW.new" "$SW"
PIP="-q --disable-pip-version-check --upgrade"
[ -x "$STATE/venv/bin/python" ] || python3 -m venv "$STATE/venv"
# shellcheck disable=SC2086
"$STATE/venv/bin/pip" install $PIP "$SW/services/host_agent" || die "pip install of the bundle's agent failed"
bash "$SW/infra/scripts/drop_sdk_bundled_cli.sh" "$STATE/venv/bin/python" \
  || die "the bundle's agent venv is not on the pinned claude-agent-sdk"
RUNNER="$STATE/runner"
RUNNER_PKGS="$(sed -n 's/^RUNNER_PKGS="\(.*\)"$/\1/p' "$SW/infra/scripts/install_host_agent.sh")"
[ -n "$RUNNER_PKGS" ] || die "the bundle's installer names no RUNNER_PKGS"
rm -rf "$RUNNER/src"; mkdir -p "$RUNNER/src/services"
for pkg in $RUNNER_PKGS; do cp -R "$SW/services/$pkg" "$RUNNER/src/services/"; done
cp -R "$SW/.claude" "$RUNNER/src/"
[ -x "$RUNNER/venv/bin/python" ] || python3 -m venv "$RUNNER/venv"
# shellcheck disable=SC2086
"$RUNNER/venv/bin/pip" install $PIP requests "httpx>=0.28,<1" || die "pip install requests httpx (the runner's venv) failed"

# ── PATH: what a box has — git, docker, the claude CLI — and nothing personal ──────────
BIN="$BOX/bin"
mkdir -p "$BIN" "$BOX/ws" "$BOX/runners" "$BOX/claude"
DIRS=""
for tool in docker git claude; do
  t="$(command -v "$tool" || true)"
  [ -n "$t" ] || { [ "$tool" = docker ] && [ -x /Applications/Docker.app/Contents/Resources/bin/docker ] && t=/Applications/Docker.app/Contents/Resources/bin/docker; }
  [ -n "$t" ] || die "$tool is not on PATH — a box needs it."
  # The symlink's target dir too: docker's credential helper lives next to the real binary.
  DIRS="$DIRS $(dirname "$t") $(dirname "$(readlink -f "$t")")"
done
P="$BIN"
for d in $DIRS /usr/bin /bin /usr/sbin /sbin; do
  case ":$P:" in *":$d:"*) ;; *) P="$P:$d" ;; esac
done
# A podman with no VM behind it would win the probe and fail every container; hide it, as a
# box without podman would not have one.
if command -v podman >/dev/null 2>&1 && ! podman info >/dev/null 2>&1; then
  printf '#!/bin/sh\nexit 1\n' > "$BIN/podman"; chmod +x "$BIN/podman"
else
  rm -f "$BIN/podman"
fi

say "==> box $NAME → $URL (log below; Ctrl-C stops it, runner children keep going)"
# Not the checkout: a cwd of services/ would put every package on sys.path again.
cd "$BOX"
# host.env's keys (install_host_agent.sh writes the same six), then the subprocess launcher's
# three. Exported and the rest UNSET, rather than `env -i KEY=…`, so the box token never sits in
# a process list.
set -a
. "$BOX/box.env"
PATH="$P" LANG="${LANG:-en_US.UTF-8}" TMPDIR="${TMPDIR:-/tmp}"
CLAUDE_CONFIG_DIR="$BOX/claude"
VARIC_WORKSPACE_ROOT="$BOX/ws"
VARIC_HOST_MIN_FREE_GB="${VARIC_HOST_MIN_FREE_GB:-10}"
VARIC_HOST_WORK_KINDS=setup,tickets,rulebook_scan,agents
VARIC_BOX_LAUNCHER=subprocess
# The installer's /opt/varic-box/runner/bin/varic-runner wrapper, word for word.
VARIC_BOX_RUNNER_CMD="env PYTHONPATH=$RUNNER/src/services $RUNNER/venv/bin/python $RUNNER/src/services/runner/main.py"
VARIC_BOX_RUNNER_STATE="$BOX/runners"
set +a
KEEP=" PATH HOME LANG TMPDIR CLAUDE_CONFIG_DIR VARIC_URL VARIC_HOST_TOKEN VARIC_HOST_NAME VARIC_WORKSPACE_ROOT VARIC_HOST_MIN_FREE_GB VARIC_HOST_WORK_KINDS VARIC_BOX_LAUNCHER VARIC_BOX_RUNNER_CMD VARIC_BOX_RUNNER_STATE "
for v in $(compgen -e); do
  case "$KEEP" in *" $v "*) ;; *) unset "$v" 2>/dev/null || true ;; esac
done
PYTHONUNBUFFERED=1 exec "$STATE/venv/bin/varic-host" run
