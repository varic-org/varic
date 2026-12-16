#!/usr/bin/env bash
# The tools release.yml's production jobs run on vars.PRODUCTION_RUNNER's own host — one list,
# used two ways so a new runner works on its first release instead of failing one tool at a time:
#
#   release_runner_tools.sh check   in a job: on macOS put Homebrew's and Docker's bin dirs on
#                                   $GITHUB_PATH (a launchd runner starts with
#                                   /usr/bin:/bin:/usr/sbin:/sbin), then fail at once, naming
#                                   every missing tool and how to get it.
#   release_runner_tools.sh setup   on the runner machine, as the runner's user: install what
#                                   Homebrew can, then run `check` with the bare PATH a runner
#                                   service starts with. Exit 0 = the next release finds it all.
#
# Who needs what: sigstore/cosign-installer shells out to envsubst; verify_images.sh's cosign
# reads ~/.docker/config.json, so its credsStore helper must resolve; pin.py runs
# `docker buildx imagetools`; the feed upload uses rsync 3 (the box's rrsync refuses macOS's
# openrsync), ssh and zip; everything curl + python3.
# node comes from actions/setup-node in the job itself. docs/RUNNER_SETUP.md, "Production runner".
set -euo pipefail

TOOLS=(envsubst docker rsync ssh zip curl python3)
BARE_PATH=/usr/bin:/bin:/usr/sbin:/sbin

hint() {
  case "$1" in
    envsubst) echo 'brew install gettext' ;;
    rsync-3) echo "brew install rsync — $(command -v rsync) is openrsync, which the box's rrsync refuses" ;;
    docker | docker-buildx) echo 'install Docker Desktop (its CLI and buildx are enough; it need not be running)' ;;
    docker-credential-*) echo "the helper ~/.docker/config.json's credsStore names — Docker Desktop ships it, or remove credsStore" ;;
    *) echo "install $1" ;;
  esac
}

extra_dirs() {
  [ "$(uname -s)" = Darwin ] || return 0
  local d
  for d in /opt/homebrew/bin /usr/local/bin; do [ -d "$d" ] && echo "$d"; done
  return 0
}

check() {
  local d missing=() t helper
  while read -r d; do
    [ -n "$d" ] || continue
    # Ahead of /usr/bin, as $GITHUB_PATH puts it for the job's later steps: Homebrew's rsync
    # must win over macOS's openrsync.
    case ":$PATH:" in *":$d:"*) ;; *) PATH="$d:$PATH" ;; esac
    [ -n "${GITHUB_PATH:-}" ] && echo "$d" >>"$GITHUB_PATH"
  done < <(extra_dirs)
  export PATH
  for t in "${TOOLS[@]}"; do command -v "$t" >/dev/null || missing+=("$t"); done
  # macOS's /usr/bin/rsync is openrsync; the box's rrsync refuses its options.
  if command -v rsync >/dev/null && rsync --version 2>&1 | grep -qi openrsync; then missing+=(rsync-3); fi
  if command -v docker >/dev/null; then
    docker buildx version >/dev/null 2>&1 || missing+=(docker-buildx)
    helper="$(python3 -c 'import json,os,sys
p=os.path.expanduser("~/.docker/config.json")
print(json.load(open(p)).get("credsStore","") if os.path.exists(p) else "")' 2>/dev/null || true)"
    [ -z "$helper" ] || command -v "docker-credential-$helper" >/dev/null || missing+=("docker-credential-$helper")
  fi
  if [ "${#missing[@]}" -gt 0 ]; then
    for t in "${missing[@]}"; do
      echo "::error::$t is missing on this runner ($(hostname -s)): $(hint "$t")"
    done
    echo "Fix once on the runner machine: bash infra/scripts/release_runner_tools.sh setup (docs/RUNNER_SETUP.md, \"Production runner\")" >&2
    return 1
  fi
  echo "release tools: ${TOOLS[*]} docker-buildx${helper:+ docker-credential-$helper} — all found"
}

setup() {
  if [ "$(uname -s)" = Darwin ]; then
    local brew
    brew="$(command -v brew || ls /opt/homebrew/bin/brew /usr/local/bin/brew 2>/dev/null | head -n1 || true)"
    [ -n "$brew" ] || { echo "Homebrew is missing: https://brew.sh" >&2; return 1; }
    for f in gettext rsync; do
      "$brew" list "$f" >/dev/null 2>&1 || HOMEBREW_NO_AUTO_UPDATE=1 "$brew" install "$f"
    done
  fi
  # As the runner service will see it: bare PATH, then check's own additions.
  env -i HOME="$HOME" USER="${USER:-}" PATH="$BARE_PATH" bash "$0" check
}

case "${1:-}" in
  check) check ;;
  setup) setup ;;
  *) echo "usage: $0 check|setup" >&2; exit 2 ;;
esac
