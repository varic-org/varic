#!/usr/bin/env bash
# Follow ONE extension build across every process it touches, in one stream.
#
#   bash infra/scripts/watch_extension_trace.sh            # everything
#   bash infra/scripts/watch_extension_trace.sh bld_ab12   # just this build
#
# The browser hops (00, 01r, 09) do NOT appear here — they print in the extension's own
# consoles, which no shell can tail. See apps/extension/src/trace.ts for which console.
#
# HOPS, in order:
#   00  panel.submit      the extension POSTs the packet        [panel console]
#   01  ingest.packet     django parsed + size-checked it
#   02  ingest.resolved   origin -> project (which plane, which repo)
#   03  ingest.accepted   gates passed, row written, 202 returned
#   01r panel.accepted    the panel got the 202                 [panel console]
#   04  dispatch.*        pointer WORKFLOW or the arc's celery task
#   05  arc.queued        EXT-<id> envelope minted + one PENDING row per mark
#   06  arc.reported      build status settled
#   07  runner.claimed    a runner took the envelope ticket
#   08  runner.settled    completion stamped the per-mark ledger
#   09  panel.poll        the panel sees the status move         [panel console]
set -uo pipefail
FILTER="${1:-}"
cd "$(dirname "$0")/../.." || exit 1
echo "==> following backend + celery. Ctrl-C to stop."
[ -n "$FILTER" ] && echo "==> filtered to build: $FILTER"
echo
if [ -n "$FILTER" ]; then
  docker compose logs -f --tail=200 backend celery | grep --line-buffered 'VARIC-TRACE' | grep --line-buffered -- "$FILTER"
else
  docker compose logs -f --tail=200 backend celery | grep --line-buffered 'VARIC-TRACE'
fi
