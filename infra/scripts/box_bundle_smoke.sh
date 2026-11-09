#!/usr/bin/env bash
# Install the box bundle into a CLEAN ubuntu:22.04 and prove it runs there — no checkout, no
# PYTHONPATH, the distro's python3.10. What a customer's server has, and nothing this laptop has.
#
#   bash infra/scripts/box_bundle_smoke.sh                  # build from HEAD, then check it
#   bash infra/scripts/box_bundle_smoke.sh <varic-host.tar.gz>
#
# Why it exists: on 2026-09-27 setup failed on every real box because the bundle did not carry
# `integrations`, which llm_core imports at module load. Every local box ran from the checkout
# with PYTHONPATH=services/, where every package is always there, so nothing local could see it.
#
# It installs with `install_host_agent.sh software` — the installer's own agent and runner
# phases — then, as the box would run them:
#   - `varic-host version` and `varic-runner session --help`
#   - box_bundle_check.py in the agent's venv and in the runner's: every module imports, and
#     every import statement naming one of this repo's packages resolves (lazy ones included).
# Needs docker and network (apt, PyPI). Exit 0 = the bundle is complete.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
docker="$(command -v docker || echo /Applications/Docker.app/Contents/Resources/bin/docker)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if [ -n "${1:-}" ]; then
  cp "$1" "$TMP/varic-host.tar.gz"
else
  bash "$ROOT/infra/scripts/box_bundle.sh" "$TMP" >/dev/null
fi
# Tests carry fake-token fixtures and never run on a box: they must not ship to one.
if tar -tzf "$TMP/varic-host.tar.gz" | grep '/tests/'; then
  echo "✗ the bundle ships tests/ (above)" >&2
  exit 1
fi
cp "$ROOT/infra/scripts/box_bundle_check.py" "$TMP/"
# This repo's own top-level packages: an import of one of these must be satisfied by the bundle.
PKGS="$(cd "$ROOT/services" && for d in */__init__.py; do printf '%s,' "${d%/__init__.py}"; done)"

"$docker" run --rm -v "$TMP:/in:ro" -e PKGS="${PKGS%,}" ubuntu:22.04 bash -euo pipefail -c '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq >/dev/null
  apt-get install -y -qq git python3 python3-venv python3-pip ca-certificates >/dev/null
  echo "==> $(python3 --version) on $(. /etc/os-release; echo "$PRETTY_NAME")"
  mkdir -p /tmp/bundle && tar -xzf /in/varic-host.tar.gz -C /tmp/bundle 2>/dev/null
  bash /tmp/bundle/infra/scripts/install_host_agent.sh software
  cd /
  rc=0
  echo "==> the agent"
  env -i PATH=/usr/bin:/bin /opt/varic-host/venv/bin/varic-host version || rc=1
  env -i PATH=/usr/bin:/bin /opt/varic-host/venv/bin/python /in/box_bundle_check.py agent "$PKGS" || rc=1
  echo "==> the runner"
  env -i PATH=/usr/bin:/bin /opt/varic-box/runner/bin/varic-runner session --help >/dev/null \
    && echo "varic-runner session --help: ok" || rc=1
  test -x /opt/varic-box/runner/bin/varic-box-purge && echo "varic-box-purge: laid down" || rc=1
  test -x /opt/varic-box/runner/bin/varic-box-unit && echo "varic-box-unit: laid down" || rc=1
  env -i PATH=/usr/bin:/bin PYTHONPATH=/opt/varic-box/runner/src/services \
    /opt/varic-box/runner/venv/bin/python /in/box_bundle_check.py runner "$PKGS" /opt/varic-box/runner/src/services || rc=1
  exit $rc
'
echo "✓ the bundle installs and imports on a clean ubuntu:22.04"
