#!/bin/sh
# Connect this server to varic as a box. Served by GET /box/install.sh with the deployment's
# address filled in; run it as the install command varic shows you:
#
#   curl -fsSL https://varic.ai/box/install.sh | sudo sh -s -- --token vbx_...
#
# Add --otel-endpoint http://collector:4318 to send agent turn traces there (optional).
#
# It fetches the host agent bundle THIS deployment ships (built from the deployed commit, so
# the agent always matches the control plane), spends the single-use install token for the
# box's own token, and hands both to infra/scripts/install_host_agent.sh. Run again after a
# failed install, the same command finishes it. POSIX sh on purpose: `curl | sh` runs dash on
# Debian and Ubuntu.
set -eu

VARIC_URL="__VARIC_URL__"
TOKEN=""
OTEL_ENDPOINT=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --token) TOKEN="${2:-}"; shift 2 ;;
    --url) VARIC_URL="${2:-}"; shift 2 ;;
    --otel-endpoint) OTEL_ENDPOINT="${2:-}"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

die() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
[ -n "$TOKEN" ] || die "Missing --token. Copy the whole install command from varic."
[ "$(uname -s)" = "Linux" ] || die "Workers run on Linux (Ubuntu 22.04+ or Debian 12+)."
[ "$(id -u)" -eq 0 ] || die "Run it with sudo: the agent installs a system service."
command -v curl >/dev/null 2>&1 || die "curl is required."
command -v tar >/dev/null 2>&1 || die "tar is required."

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# The bundle BEFORE the enroll: a failed download must not spend the single-use token.
echo "==> Fetching the varic host agent"
curl -fsSL "$VARIC_URL/box/varic-host.tar.gz" -o "$WORK/agent.tar.gz" \
  || die "Could not download the agent from $VARIC_URL/box/varic-host.tar.gz."
tar -xzf "$WORK/agent.tar.gz" -C "$WORK"

OS_NAME="$( (. /etc/os-release && printf '%s %s' "${NAME:-Linux}" "${VERSION_ID:-}") 2>/dev/null || true)"
clean() { printf '%s' "$1" | tr -d '"\\' | tr -cd '[:print:]'; }
BODY=$(printf '{"install_token":"%s","hostname":"%s","os":"%s"}' \
  "$(clean "$TOKEN")" "$(clean "$(hostname)")" "$(clean "$OS_NAME")")

echo "==> Linking this server to your workspace"
ANSWER="$(curl -sS -X POST -H 'Content-Type: application/json' -d "$BODY" \
  -w '\n%{http_code}' "$VARIC_URL/api/devtools/host/enroll/")" \
  || die "Could not reach $VARIC_URL."
CODE="$(printf '%s' "$ANSWER" | tail -n 1)"
JSON="$(printf '%s' "$ANSWER" | sed '$d')"
field() { printf '%s' "$JSON" | sed -n "s/.*\"$1\": *\"\([^\"]*\)\".*/\1/p"; }
command -v bash >/dev/null 2>&1 || die "bash is required by the agent installer."

# A run that linked this server and then failed has already spent its command. Run again, it
# finishes the install with the link the first run wrote. Only for a server holding a box token
# for THIS deployment: a spent command opens nothing anywhere else.
HOST_ENV="${VARIC_HOST_ENV_FILE:-/etc/varic-host/host.env}"
linked_here() {
  [ -f "$HOST_ENV" ] && grep -qxF "VARIC_URL=$VARIC_URL" "$HOST_ENV" \
    && grep -q '^VARIC_HOST_TOKEN=.' "$HOST_ENV"
}
if [ "$CODE" = "409" ] && [ "$(field code)" = "used" ] && linked_here; then
  echo "==> This server is already linked. Finishing its install."
  bash "$WORK/infra/scripts/install_host_agent.sh" install ${OTEL_ENDPOINT:+--otel-endpoint "$OTEL_ENDPOINT"}
  echo "==> This server is connected. It shows as online in varic within a minute."
  exit 0
fi
[ "$CODE" = "200" ] || die "$(field detail || true)" "(HTTP $CODE)"
BOX_TOKEN="$(field token)"
BOX_NAME="$(field box_name)"
[ -n "$BOX_TOKEN" ] || die "varic answered without a worker token (HTTP $CODE)."

bash "$WORK/infra/scripts/install_host_agent.sh" install \
  --url "$VARIC_URL" --token "$BOX_TOKEN" --name "$BOX_NAME" ${OTEL_ENDPOINT:+--otel-endpoint "$OTEL_ENDPOINT"}
echo "==> $BOX_NAME is connected. It shows as online in varic within a minute."
