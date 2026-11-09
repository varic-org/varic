#!/usr/bin/env bash
# What the resolver WOULD be told about each mark of a build — without calling a model.
#
# WHY THIS EXISTS. The two things most worth checking after a Build are invisible from the
# UI: which ROUTE each mark was briefed with (the one fact that pins which instance of a
# shared component was meant), and whether the designer's SCREENSHOT actually reached the
# agent. Both live inside a prompt that is built, sent, and thrown away.
#
# It runs the real code — the real packet, the real ShotStore over the real volume, the real
# `build_brief` — and stops one step short of the model. So it needs no Anthropic key, spends
# nothing, and cannot report a success the live path would not have had.
#
# Usage:
#   infra/scripts/extension_inspect_build.sh              # the most recent build
#   infra/scripts/extension_inspect_build.sh bld_xyz      # one named build
#   CONTAINER=other-backend-1 infra/scripts/extension_inspect_build.sh
set -euo pipefail

# Default to THIS checkout's backend, asked of compose rather than spelled out: the project
# name is the checkout directory's basename, so a literal name is wrong in every worktree.
# It was already wrong — the default named a `varic-pointer` directory that no longer exists.
# `|| true` is load-bearing: under `set -e` a failing command substitution in an assignment
# kills the script THERE, so the guard below never runs and you get a silent rc=1 with not
# one byte on either stream. Ask compose from the repo root, not $PWD — this script used to
# work from anywhere and must keep doing so.
if [ -z "${CONTAINER:-}" ]; then
  CONTAINER="$(cd "$(dirname "$0")/../.." && docker compose ps -q backend 2>/dev/null || true)"
fi
if [ -z "$CONTAINER" ]; then
  echo "no running backend container for this checkout — start the stack (/run-full)," >&2
  echo "or name one explicitly: CONTAINER=<name> $0" >&2
  exit 1
fi
BUILD_ID="${1:-}"

docker exec -i "$CONTAINER" env BUILD_ID="$BUILD_ID" python /app/manage.py shell << 'PYEOF'
import os

from devtools import extension_resolve
from devtools.models import ExtensionBuild
from resolver_core import parse_packet
from resolver_core import resolve_prompt as rp
from resolver_core.resolve import shots_for

wanted = os.environ.get('BUILD_ID') or ''
qs = ExtensionBuild.objects.order_by('-id')
build = qs.filter(build_id=wanted).first() if wanted else qs.first()
if build is None:
    raise SystemExit(f'no such build: {wanted!r}' if wanted else 'no builds yet')

packet = parse_packet(build.packet)
# The store waits for crops still uploading. Zero grace here: by the time anyone runs this
# by hand the uploads are long settled, and a wait would only look like a hang.
from devtools.extension.shots import BuildShotStore

store = BuildShotStore(build, grace=0)

print(f'\n=== {build.build_id}  status={build.status} ===')
print(f'origin          {build.origin}')
print(f'session began   {build.page_url}')
print(f'branch searched {extension_resolve.branch_for(build) or "<project default>"}')
print(f'routes          {[r.get("path") for r in build.routes or []]}')
if build.failure_reason:
    print(f'FAILED BECAUSE  {build.failure_reason}')

for entry in packet.active_entries():
    targets = packet.entry_targets(entry)
    shots = shots_for(entry, targets, store)
    brief = rp.build_brief(packet, entry, targets, shots)
    route_line = next(
        (line for line in brief.splitlines() if line.startswith('ROUTE')), '(no ROUTE line)'
    )

    print(f'\n--- mark {entry.entry_id}  mode={entry.mode} ---')
    print(f'  {route_line}')
    print(f'  its own page: {entry.page_path or "(none — inherits the envelope)"}')
    if shots:
        for shot in shots:
            print(f'  SCREENSHOT ATTACHED: {shot.asset_id} {shot.media_type} {len(shot.data)} bytes')
    else:
        declared = entry.declared_image_id
        if declared:
            print(f'  no screenshot: declared {declared} but the store has no bytes for it')
        else:
            print('  no screenshot: this mark never had one (only region and draw take a crop)')
    print()
    for line in brief.splitlines():
        print(f'    | {line}')
PYEOF
