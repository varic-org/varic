#!/bin/sh
# Check, restart or uninstall the varic box on this server. Served by GET /box/status.sh,
# /box/restart.sh and /box/uninstall.sh with the deployment's address and the verb filled in:
#
#   curl -fsSL https://varic.ai/box/status.sh | sudo sh
#   curl -fsSL https://varic.ai/box/restart.sh | sudo sh
#   curl -fsSL https://varic.ai/box/uninstall.sh | sudo sh
#   curl -fsSL https://varic.ai/box/uninstall.sh | sudo sh -s -- --keep-data
#
# It fetches the host agent bundle THIS deployment ships and runs the `varic-box` command in
# it (services/host_agent/varic_box.sh), so a box installed before that command existed has
# all three. A box installed since has the same command on its PATH: `sudo varic-box status`.
# POSIX sh on purpose: `curl | sh` runs dash on Debian and Ubuntu.
set -eu

VARIC_URL="__VARIC_URL__"
VERB="__VERB__"

die() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
[ "$(uname -s)" = "Linux" ] || die "Workers run on Linux."
[ "$(id -u)" -eq 0 ] || die "Run it with sudo."
command -v curl >/dev/null 2>&1 || die "curl is required."
command -v tar >/dev/null 2>&1 || die "tar is required."
command -v bash >/dev/null 2>&1 || die "bash is required."

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

curl -fsSL "$VARIC_URL/box/varic-host.tar.gz" -o "$WORK/agent.tar.gz" \
  || die "Could not download the agent from $VARIC_URL/box/varic-host.tar.gz."
tar -xzf "$WORK/agent.tar.gz" -C "$WORK"
[ -f "$WORK/services/host_agent/varic_box.sh" ] \
  || die "This varic server's agent bundle has no varic-box command yet. Update the server first."

bash "$WORK/services/host_agent/varic_box.sh" "$VERB" "$@"
