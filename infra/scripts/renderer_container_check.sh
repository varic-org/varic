#!/usr/bin/env bash
# Prove the render sidecar AS A CONTAINER, with nothing else running: build the image, start
# the `renderer` service exactly as docker-compose.yml declares it, and ask it for PDFs from a
# second container that holds the socket volume read-only — the position the API is in.
#
#   bash infra/scripts/renderer_container_check.sh
#
# This is the half no unit test can reach: whether Chromium launches at all under a read-only
# rootfs with every capability dropped, no network and a non-root user, and whether a unix
# socket on a tmpfs volume really is reachable from a neighbour. CI runs it on every PR
# (.github/workflows/ci.yml `renderer`). renderer_smoke.sh asks the same of a DEPLOYED stack.
#
# Its own compose project, so it never touches a running stack, and it removes what it made.
# Every check needs a POSITIVE answer. Exit 0 = all of it held.
set -euo pipefail

cd "$(dirname "$0")/../.."
PROJECT="${RENDERER_CHECK_PROJECT:-varic-renderer-check-$$}"

# docker-compose.yml names `.env` for the OTHER services and interpolates REDIS_PASSWORD;
# compose reads both before it starts anything. Neither reaches the renderer (no env_file).
made_env=0
# -L too: a dangling symlink is somebody's .env, and writing through it would create its target.
if [ ! -e .env ] && [ ! -L .env ]; then : > .env; made_env=1; fi
export REDIS_PASSWORD="${REDIS_PASSWORD:-unused-by-the-renderer}"
dc() { docker compose -p "$PROJECT" -f docker-compose.yml "$@"; }

cleanup() {
  dc down --volumes --remove-orphans >/dev/null 2>&1 || true
  [ "$made_env" = 1 ] && rm -f .env
  return 0
}
trap cleanup EXIT

rc=0
check() { # check <what must be true> <text> <pattern the text must contain>
  case "$2" in
    *"$3"*) printf '  ok   %s  (%s)\n' "$1" "$(printf '%s' "$2" | tr '\n' ' ')" ;;
    *) printf '  FAIL %s\n       want: %s\n       got:  %s\n' "$1" "$3" "${2:-(nothing)}" >&2; rc=1 ;;
  esac
}

dc build renderer
dc up -d --no-deps renderer
cid="$(dc ps -q renderer | head -n1)"

# Healthy means one real render has already passed INSIDE the sealed container
# (renderer/server.py's boot self-test) — so this wait is the first proof, not a formality.
state=starting
for _ in $(seq 1 60); do
  state="$(docker inspect -f '{{.State.Health.Status}}' "$cid" 2>/dev/null || echo gone)"
  [ "$state" = healthy ] && break
  sleep 3
done
check 'the sidecar turns healthy: Chromium rendered under the seal' "state=$state" 'state=healthy'
if [ "$state" != healthy ]; then
  dc logs --tail 60 renderer >&2 || true
  exit 1
fi

# A neighbour with the socket volume read-only and no network of its own. The renderer's own
# image is reused only because it is already here and carries `renderer.probe`.
probe() { # probe <html>
  printf '%s' "$1" | docker run --rm -i --network none --user 10001:10001 \
    -v "${PROJECT}_renderer_sock:/run/renderer:ro" \
    --entrypoint python "${PROJECT}-renderer" -m renderer.probe 2>&1 || true
}

check 'a PDF, asked for over the read-only socket mount' \
  "$(probe '<h1>varic renderer check</h1>')" "200 b'%PDF'"
check 'a page that reaches for the network still renders' \
  "$(probe '<h1>x</h1><img src="https://example.com/x.png"><script>fetch("https://example.com")</script>')" "200 b'%PDF'"
check 'a page that never settles is refused, not rendered' \
  "$(probe '<script>while(true){}</script>')" '422 '
check 'and the sidecar serves the next page after it' \
  "$(probe '<p>after</p>')" "200 b'%PDF'"

sealed="$(dc exec -T renderer python -c '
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
check 'not root inside the sidecar' "$sealed" 'uid 10001'
check 'read-only root filesystem' "$sealed" 'rootfs read-only'
check 'no outbound network' "$sealed" 'tcp blocked'
check 'no DNS' "$sealed" 'dns blocked'

shape="$(docker inspect -f '{{.HostConfig.CapDrop}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.NetworkMode}}' "$cid" 2>&1 || true)"
check 'cap_drop ALL, read_only, network none on the container' "$shape" '[ALL] true none'

leftover="$(dc exec -T renderer sh -c 'all="$(ps -eo comm)" && echo "chromium=$(printf "%s\n" "$all" | grep -c -i -e chrom -e headless)"' </dev/null 2>&1 || true)"
check 'no Chromium left running between renders' "$leftover" 'chromium=0'

[ "$rc" = 0 ] && echo '✓ the render sidecar renders as a sealed container'
exit "$rc"
