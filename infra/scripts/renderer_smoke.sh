#!/usr/bin/env bash
# Prove the render sidecar on a RUNNING stack: a chat PDF really comes out of it, and the
# container Chromium runs in really is sealed. Run by hand, and by `varic` setup|update
# (which only warns when it fails — a PDF is an optional capability).
#
#   bash infra/scripts/renderer_smoke.sh
#
# The stack is the deployed one when .env.prod is here (the invocation selfhost/lib.sh's
# dc() uses), else the dev one. Three questions, each answered by the running containers:
#   1. backend: does `llm_core.browser.render_pdf` return a PDF, and was it the sidecar's?
#   2. renderer, from inside: not root, rootfs not writable, no TCP out, no DNS.
#   3. docker: cap_drop ALL, read_only, network_mode none on the container itself.
# Every check needs a POSITIVE answer. A container that is down, or a docker that says
# nothing, fails — silence is never read as "sealed". Exit 0 = all of it held.
set -euo pipefail

cd "$(dirname "$0")/../.."
if [ -f .env.prod ]; then
  dc() { docker compose --env-file .env.prod -f docker-compose.prod.yml "$@"; }
else
  dc() { docker compose -f docker-compose.yml "$@"; }
fi

rc=0
check() { # check <what must be true> <text> <pattern the text must contain>
  case "$2" in
    *"$3"*) printf '  ok   %s\n' "$1" ;;
    *) printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "${2:-(nothing)}" >&2; rc=1 ;;
  esac
}

# </dev/null: compose exec otherwise attaches stdin and can eat the rest of a piped script.
seam="$(dc exec -T backend python manage.py shell -c '
from llm_core import browser
r = browser.render_pdf("<h1>varic render smoke</h1>")
print("RENDER", r.ok, r.backend, bytes(r.data or b"")[:4], r.error)
' </dev/null 2>&1 || true)"
check 'a PDF through the seam, rendered by the sidecar' "$seam" "RENDER True renderer b'%PDF'"

probe="$(dc exec -T renderer python -c '
import os, socket
print("uid", os.getuid())
try:
    open("/x", "w").close(); print("rootfs writable")
except OSError:
    print("rootfs read-only")
try:
    socket.create_connection(("1.1.1.1", 443), timeout=3).close(); print("tcp open")
except OSError:
    print("tcp blocked")
try:
    socket.getaddrinfo("example.com", 443); print("dns resolves")
except OSError:
    print("dns blocked")
' </dev/null 2>&1 || true)"
uid="$(printf '%s\n' "$probe" | sed -n 's/^uid //p')"
case "$uid" in
  ''|0|*[!0-9]*) check 'not root inside the sidecar' "uid ${uid:-unknown}" 'a non-zero uid' ;;
  *) check 'not root inside the sidecar' "uid $uid" "uid $uid" ;;
esac
check 'read-only root filesystem' "$probe" 'rootfs read-only'
check 'no outbound network' "$probe" 'tcp blocked'
check 'no DNS' "$probe" 'dns blocked'

cid="$(dc ps -q renderer </dev/null 2>/dev/null | head -n1 || true)"
shape="$(docker inspect -f '{{.HostConfig.CapDrop}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.NetworkMode}}' "${cid:-no-renderer-container}" 2>&1 || true)"
# shellcheck disable=SC2086  # split on purpose: three fields
set -- $shape
check 'cap_drop ALL on the container' "${1:-}" '[ALL]'
check 'read_only on the container' "${2:-}" 'true'
check 'network_mode none on the container' "${3:-}" 'none'

[ "$rc" = 0 ] && echo '✓ the render sidecar renders, and is sealed'
exit "$rc"
