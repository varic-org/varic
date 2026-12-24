#!/bin/sh
# Install or update a self-hosted varic server on this machine (R679). `--help` for the options.
#
# Ready-made images only, pinned by digest: the release below is filled in by get.varic.ai
# (infra/get-varic/worker.js) or `infra/get-varic/pin.py render`. The web image carries the
# release bundle (compose file, the selfhost scripts, the `varic` CLI); this script copies it to
# /opt/varic/releases/<version>, pins every image in the compose file to its digest, and hands
# over to that release's `varic`, which sets up (first run) or updates with rollback.
# POSIX sh: `curl | sh` runs dash on Ubuntu. Everything is inside main(), called on the last
# line, so a download cut short runs nothing.
set -eu
# varic-deploy runs us in a systemd-run unit with no HOME; docker's config path reads it.
[ -n "${HOME:-}" ] || HOME="$(getent passwd "$(id -u)" 2>/dev/null | cut -d: -f6)"
HOME="${HOME:-/root}"
export HOME

VARIC_VERSION=''
VARIC_PINS=''
# @@VARIC_RELEASE@@

usage() {
  cat <<'EOF'
Install or update varic on this machine:

  curl -fsSL https://get.varic.ai | sudo sh                                  # asks for the domain
  curl -fsSL https://get.varic.ai | sudo sh -s -- --domain D --email E       # HTTPS
  curl -fsSL https://get.varic.ai | sudo sh -s -- --trial                    # HTTP on this IP, NOT secure
  curl -fsSL https://get.varic.ai | sudo sh                                  # again later = update

  --domain D --email E [--admin-email A] [--skip-dns-check]   or   --trial [--ip X]
  --workspace-name NAME         the first workspace's name (asked; default "<admin>'s workspace")
  --worker | --no-worker        also run a worker on this machine (asked; needs 8 GB RAM)
  --images-from DIR             `docker load` every *.tar / *.tar.gz in DIR first
  --registry-token-file F       ghcr.io token (read:packages) for a PRIVATE copy of the images;
                                the public ones need none. Asked for, hidden, only if a pull is refused
  --registry-user U             the ghcr.io user for that token (default: varic)
EOF
}

R="${VARIC_ROOT:-}"
ETC="$R/etc/varic"
OPT="$R/opt/varic"
BIN="$R/usr/local/bin"
REGISTRY=ghcr.io
SERVER_MIN_KB=3500000 # a "4 GB" VM reports ~3.8 GiB
BOX_MIN_KB=7500000    # a "8 GB" one ~7.7 GiB

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31mxx %s\033[0m\n' "$*" >&2; exit 1; }
# older NEW CUR: NEW sorts below CUR. x.y.z-uat.N (a uat build) sorts below the x.y.z it becomes.
older() {
  [ "$1" != "$2" ] || return 1
  if [ "${1%%-*}" = "${2%%-*}" ]; then
    case "$1" in *-*) ;; *) return 1 ;; esac
    case "$2" in *-*) ;; *) return 0 ;; esac
  fi
  [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n1)" = "$2" ]
}
q()    { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }
ask()  { printf '%s ' "$1" >&2; ANSWER=''; read -r ANSWER <&3 || true; }
GB()   { echo $((($1 + 524288) / 1048576)); }

# One line per image: <name> <repo> <tag> <digest> [<arch>.layers=<h>] [<arch>.id=<d>[,<d>]]
pin() { printf '%s\n' "$VARIC_PINS" | awk -v n="$1" -v f="$2" '$1 == n { print $f }'; }
pin_extra() {
  printf '%s\n' "$VARIC_PINS" | awk -v n="$1" -v k="$2=" '$1 == n { for (i = 5; i <= NF; i++) if (index($i, k) == 1) print substr($i, length(k) + 1) }'
}
names() { printf '%s\n' "$VARIC_PINS" | awk 'NF { print $1 }'; }

disk_ok() {
  free_kb="$(df -Pk "$R/" | awk 'NR == 2 { print $4 }')"
  [ "$free_kb" -ge $((need_gb * 1048576)) ]
}

# Every update used to leave the old release's images behind, 2-3 GB each, until the disk was
# full (a 38 GB server held 21 GB of them, 2026-12-17). Kept: every image `current` or
# `previous` pins (a rollback needs `previous`'s). Removed: any other ghcr.io/varic-org image
# and release directory. Never forced: docker refuses an image a container still uses, and it
# stays. Nothing pinned can be read = nothing is removed.
prune_old_releases() {
  keep='' cur='' prev=''
  cur="$(readlink -f "$OPT/current" 2>/dev/null || true)"
  prev="$(readlink -f "$OPT/previous" 2>/dev/null || true)"
  for d in "$cur" "$prev"; do
    [ -n "$d" ] && [ -f "$d/docker-compose.prod.yml" ] || continue
    # shellcheck disable=SC2013 # one pinned ref per line, no spaces
    for ref in $(sed -n 's/^ *image: *//p' "$d/docker-compose.prod.yml"); do
      id="$(docker image inspect --format '{{.Id}}' "$ref" 2>/dev/null)" && [ -n "$id" ] && keep="$keep $id "
    done
  done
  [ -n "$keep" ] || return 0
  say "remove old varic releases (keeping $(basename "$cur")${prev:+ and $(basename "$prev")})"
  docker image ls --no-trunc --format '{{.ID}} {{.Repository}} {{.Tag}} {{.Digest}}' 2>/dev/null \
    | while read -r id repo tag dig; do
      case "$repo" in ghcr.io/varic-org/*) ;; *) continue ;; esac
      case "$keep" in *" $id "*) continue ;; esac
      ref="$id"
      # The containerd image store lists no digest at all: the id is the ref then.
      case "$dig" in '' | '<none>') ;; *) ref="$repo@$dig" ;; esac
      [ "$tag" = '<none>' ] || ref="$repo:$tag"
      docker image rm "$ref" >/dev/null 2>&1 || true
    done
  for d in "$OPT"/releases/*; do
    [ -d "$d" ] || continue
    d="$(readlink -f "$d")"
    [ "$d" = "$cur" ] || [ "$d" = "$prev" ] || rm -rf "$d"
  done
}

# The token lives in a throwaway DOCKER_CONFIG for this run only: root's own ghcr.io login (if
# any) is never touched, and nothing of ours is left on disk, whatever way this exits.
TMPCFG='' ECHO_OFF=0
cleanup() {
  if [ "$ECHO_OFF" = 1 ]; then stty echo <&3 2>/dev/null || true; ECHO_OFF=0; fi
  if [ -n "$TMPCFG" ]; then rm -rf "$TMPCFG"; TMPCFG=''; fi
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT HUP TERM

# The pinned digest when docker knows it. A loaded image can lose its registry digest (the
# classic image store keeps none), so <repo>:<tag> is accepted too when both its image id and
# its layers are the pinned ones for this architecture, then tagged by that proof so nothing
# later can move it. Prints the ref to use; returns 1 when it still has to be pulled.
resolve() {
  repo="$(pin "$1" 2)" tag="$(pin "$1" 3)" digest="$(pin "$1" 4)"
  [ -n "$digest" ] || die "the release pins no $1 image"
  if docker image inspect "$repo@$digest" >/dev/null 2>&1; then echo "$repo@$digest"; return 0; fi
  want="$(pin_extra "$1" "$ARCH.layers")" ids="$(pin_extra "$1" "$ARCH.id")"
  if [ -n "$want" ] && [ -n "$ids" ] && docker image inspect "$repo:$tag" >/dev/null 2>&1; then
    got="$(docker image inspect --format '{{range .RootFS.Layers}}{{println .}}{{end}}' "$repo:$tag" | grep . | sha256sum | cut -d' ' -f1)"
    id="$(docker image inspect --format '{{.Id}}' "$repo:$tag")"
    case ",$ids," in
      *",$id,"*) ok_id=1 ;;
      *) ok_id=0 ;;
    esac
    if [ "$got" = "$want" ] && [ "$ok_id" = 1 ]; then
      local_ref="varic.local/$1:$tag-$(printf '%.12s' "$want")"
      docker tag "$repo:$tag" "$local_ref"
      echo "$local_ref"
      return 0
    fi
    warn "$repo:$tag is here but is not the pinned one for $ARCH: pulling the pinned one"
  fi
  echo "$repo@$digest"
  return 1
}

# cosign checks the image signatures (verify_images.sh). A fresh Ubuntu has none, so every
# first install was warned and ran unverified images (first stranger install, 2026-11-30). The pinned
# release for this arch, its sha256 checked against the sums published with it
# (https://github.com/sigstore/cosign/releases/download/v3.1.6/cosign_checksums.txt); a
# download that fails leaves the warning, never the install.
COSIGN_VERSION=3.1.6
# shellcheck disable=SC2034  # read through eval by arch
COSIGN_SHA256_amd64=318a99ade4156a0c4113aa983b46c0a0830fa7896a096c63121ee47b610a94c6
# shellcheck disable=SC2034
COSIGN_SHA256_arm64=bbb2ebc765f483cf9fac42da8763dddc2b55b350ee12ea0c44a520a6d6d52334
ensure_cosign() {
  command -v cosign >/dev/null 2>&1 && return 0
  say "cosign $COSIGN_VERSION (checks the image signatures)"
  eval "want=\$COSIGN_SHA256_$ARCH"
  tmp="$(mktemp "${TMPDIR:-/tmp}/cosign.XXXXXX")"
  if curl -fsSL -o "$tmp" "https://github.com/sigstore/cosign/releases/download/v$COSIGN_VERSION/cosign-linux-$ARCH" \
     && [ "$(sha256sum "$tmp" | cut -d' ' -f1)" = "$want" ]; then
    mkdir -p "$BIN"
    install -m 755 "$tmp" "$BIN/cosign"
  else
    warn "could not fetch cosign $COSIGN_VERSION for $ARCH (or its checksum did not match): the image signatures will NOT be checked. Install cosign (https://docs.sigstore.dev/cosign/system_config/installation/) and re-run the same command."
  fi
  rm -f "$tmp"
}

main() {
  SETUP_ARGS='' WS='' WS_SET='' BOX='' IMAGES_FROM='' TOKEN_FILE='' REG_USER="${VARIC_REGISTRY_USER:-varic}"
  while [ $# -gt 0 ]; do
    case "$1" in
      --domain|--email|--admin-email|--ip)
        [ $# -ge 2 ] || die "$1 needs a value"
        SETUP_ARGS="$SETUP_ARGS $1 $(q "$2")"; shift 2 ;;
      # Apart from SETUP_ARGS: a name alone does not say where the server lives, so the
      # questions below are still asked. An empty one = the default name, not asked again.
      --workspace-name)
        [ $# -ge 2 ] || die "$1 needs a value"
        WS="$2" WS_SET=1; shift 2 ;;
      --trial|--skip-dns-check) SETUP_ARGS="$SETUP_ARGS $1"; shift ;;
      --worker|--box) BOX=1; shift ;;
      --no-worker|--no-box) BOX=0; shift ;;
      --images-from) IMAGES_FROM="${2:?--images-from needs a directory}"; shift 2 ;;
      --registry-token-file) TOKEN_FILE="${2:?--registry-token-file needs a file}"; shift 2 ;;
      --registry-user) REG_USER="${2:?--registry-user needs a value}"; shift 2 ;;
      -h|--help) usage; exit 0 ;;
      *) die "unknown option: $1 (--help)" ;;
    esac
  done

  [ -n "$VARIC_VERSION" ] && [ -n "$VARIC_PINS" ] \
    || die "this copy of install.sh pins no release: run the one from https://get.varic.ai (or render one with infra/get-varic/pin.py render)"
  [ "$(id -u)" = 0 ] || die "run as root: curl -fsSL https://get.varic.ai | sudo sh"
  # Read once, then out of the environment: nothing this hands over to inherits it. (Root
  # without sudo only: sudo drops it, and `sudo VAR=… sh` shows it in ps.)
  TOKEN="${VARIC_REGISTRY_TOKEN:-}"
  unset VARIC_REGISTRY_TOKEN

  # One terminal for every question, opened once: under `curl | sh` stdin is the script. Tried
  # in a subshell first: a failed redirection on `exec` ends a POSIX shell (dash).
  ASK=0
  TTY="${VARIC_TTY:-/dev/tty}"
  if (: <"$TTY") 2>/dev/null; then exec 3<"$TTY"; ASK=1; fi

  # ── the host ────────────────────────────────────────────────────────────────────────────
  case "$(uname -m)" in
    x86_64|amd64) ARCH=amd64 ;;
    aarch64|arm64) ARCH=arm64 ;;
    *) die "amd64 or arm64 only (this machine: $(uname -m))" ;;
  esac
  OS_ID="$(sed -n 's/^ID=//p' "$R/etc/os-release" | tr -d '"')"
  OS_VER="$(sed -n 's/^VERSION_ID=//p' "$R/etc/os-release" | tr -d '"')"
  case "$OS_ID $OS_VER" in
    'ubuntu 22.04'|'ubuntu 24.04'|'ubuntu 26.04'|'debian 12'|'debian 13') ;;
    *) die "Ubuntu 22.04 / 24.04 / 26.04 or Debian 12 / 13 only (this machine: $OS_ID $OS_VER)" ;;
  esac
  MEM_KB="$(awk '/^MemTotal:/ { print $2 }' "$R/proc/meminfo")"
  [ "$MEM_KB" -ge "$SERVER_MIN_KB" ] || die "a varic server needs 4 GB RAM; this machine has $(GB "$MEM_KB") GB"

  # Installed = setup finished (release.sh writes .installed last). A `current` without it is a
  # first install that stopped part-way: the same command with the same options finishes it.
  UPDATE=0
  [ -e "$OPT/.installed" ] && UPDATE=1
  if [ "$UPDATE" = 1 ]; then
    CUR_V="$(tr -d '[:space:]' <"$OPT/current/VERSION")"
    [ -z "$SETUP_ARGS$BOX$WS_SET" ] || die "varic $CUR_V is already installed here: this updates it and takes no setup options. Domain later: sudo varic set-domain; a worker: sudo varic worker add"
    if older "$VARIC_VERSION" "$CUR_V"; then
      die "$VARIC_VERSION is older than the running $CUR_V: an update never goes back (its database is ahead). To return to the release before this one: sudo varic rollback"
    fi
  else
    if [ -z "$SETUP_ARGS" ] && [ -f "$ETC/varic.env" ]; then
      die "$ETC/varic.env exists from an install that did not finish: re-run with the same --domain/--email (or --trial) to finish it"
    fi
    if [ -z "$SETUP_ARGS" ]; then
      [ "$ASK" = 1 ] || die "no terminal to ask on: pass --domain D --email E, or --trial"
      ask "Domain for this server (empty = trial: plain HTTP on this IP, NOT secure):"
      if [ -z "$ANSWER" ]; then
        SETUP_ARGS=' --trial'
        ANSWER='admin' # a trial's admin is admin@<ip>.invalid (trial.sh)
      else
        SETUP_ARGS=" --domain $(q "$ANSWER")"
        ask "Email for the certificate and the first admin:"
        [ -n "$ANSWER" ] || die "an email is needed for the certificate"
        SETUP_ARGS="$SETUP_ARGS --email $(q "$ANSWER")"
      fi
      if [ -z "$WS_SET" ]; then
        # The default as the server will make it: from the admin's address, lowercased.
        ask "Name for your workspace (empty = $(printf '%s' "${ANSWER%%@*}" | tr '[:upper:]' '[:lower:]')'s workspace):"
        WS="$ANSWER"
      fi
    fi
    [ -z "$WS" ] || SETUP_ARGS="$SETUP_ARGS --workspace-name $(q "$WS")"
    # A box on the server's machine: the default is yes only with room for both (8 GB).
    if [ "$MEM_KB" -ge "$BOX_MIN_KB" ]; then dflt=1 why=''; else dflt=0 why="this machine has $(GB "$MEM_KB") GB RAM; a worker here too needs 8 GB"; fi
    if [ -z "$BOX" ]; then
      if [ "$ASK" = 1 ]; then
        [ -z "$why" ] || warn "$why"
        echo "A worker is where the AI works on your code: it checks out your repo, runs it, and writes and tests changes. Add one later with: sudo varic worker add" >&2
        if [ "$dflt" = 1 ]; then ask "Run a worker on this machine too? [Y/n]"; else ask "Run a worker on this machine too? [y/N]"; fi
        case "$ANSWER" in [Yy]*) BOX=1 ;; [Nn]*) BOX=0 ;; *) BOX="$dflt" ;; esac
      else
        BOX="$dflt"
        [ -z "$why" ] || warn "no worker on this machine: $why (--worker to run one anyway)"
      fi
    fi
    [ "$BOX" = 0 ] || [ "$MEM_KB" -ge "$BOX_MIN_KB" ] || warn "a worker on $(GB "$MEM_KB") GB RAM: jobs may run out of memory"
    [ "$BOX" = 1 ] || echo "No worker on this machine. Add one later: sudo varic worker add (or connect another machine from the app)."
  fi

  need_gb=10
  [ "$UPDATE" = 0 ] || need_gb=5
  [ "$BOX" != 1 ] || need_gb=30
  # An update frees old releases first (below, under the lock), then checks.
  [ "$UPDATE" = 1 ] || disk_ok || die "need $need_gb GB free disk, have $(GB "$free_kb") GB"

  mkdir -p "$OPT/releases"
  exec 9>"$OPT/.lock"
  flock -n 9 || die "another varic install or update is running"

  # ── docker ──────────────────────────────────────────────────────────────────────────────
  if ! command -v docker >/dev/null 2>&1; then
    say "docker (get.docker.com)"
    curl -fsSL https://get.docker.com | sh
  fi
  systemctl enable --now docker >/dev/null
  docker compose version >/dev/null 2>&1 || die "docker compose v2 plugin missing"
  if [ "$UPDATE" = 1 ]; then
    prune_old_releases
    disk_ok || die "need $need_gb GB free disk, have $(GB "$free_kb") GB (old varic releases already removed: sudo docker system df shows what else uses it)"
  fi

  # ── the images, by digest ───────────────────────────────────────────────────────────────
  if [ -n "$IMAGES_FROM" ]; then
    [ -d "$IMAGES_FROM" ] || die "--images-from: no directory $IMAGES_FROM"
    found=0
    for f in "$IMAGES_FROM"/*.tar "$IMAGES_FROM"/*.tar.gz; do
      [ -f "$f" ] || continue
      say "docker load $f"
      docker load -i "$f"
      found=1
    done
    [ "$found" = 1 ] || die "--images-from: no *.tar or *.tar.gz in $IMAGES_FROM"
  fi

  PULL='' MAP=''
  for n in $(names); do
    if r="$(resolve "$n")"; then :; else PULL="$PULL $r"; fi
    MAP="$MAP$n $r
"
  done

  # The varic images are public: no token, no question. A token given up front (file or env) is
  # used from the first pull. Otherwise a REFUSED pull — a private mirror, or a registry that
  # wants a login — asks for one, once, hidden, and retries; without a terminal it says what to do.
  registry_login() {
    TMPCFG="$(mktemp -d "${TMPDIR:-/tmp}/varic-registry.XXXXXX")"
    say "docker login $REGISTRY (this run only)"
    printf '%s\n' "$TOKEN" | DOCKER_CONFIG="$TMPCFG" docker login "$REGISTRY" -u "$REG_USER" --password-stdin >/dev/null
  }
  pull_one() { DOCKER_CONFIG="${TMPCFG:-${DOCKER_CONFIG:-$HOME/.docker}}" docker pull "$1"; }
  if [ -n "$PULL" ]; then
    if [ -n "$TOKEN_FILE" ]; then
      [ -r "$TOKEN_FILE" ] || die "cannot read $TOKEN_FILE"
      TOKEN="$(tr -d '[:space:]' <"$TOKEN_FILE")"
    fi
    # A token given up front that the registry refuses (expired, rotated) must not block the
    # public images: drop it and pull without one. A private copy then fails the pull below.
    if [ -n "$TOKEN" ] && ! registry_login; then
      warn "$REGISTRY refused the token given up front; pulling without one (the public images need none)"
      rm -rf "$TMPCFG"; TMPCFG='' TOKEN=''
    fi
    for r in $PULL; do
      say "pull $r"
      if ! pull_one "$r"; then
        [ -z "$TOKEN" ] && [ "$ASK" = 1 ] \
          || die "could not pull $r (a private copy of the images needs --registry-token-file; offline, --images-from)"
        warn "$REGISTRY refused the pull. The public varic images need no token; a private copy does."
        ECHO_OFF=1
        stty -echo <&3 2>/dev/null || true
        ask "ghcr.io token for the varic images (not shown):"
        stty echo <&3 2>/dev/null || true
        ECHO_OFF=0
        printf '\n' >&2
        TOKEN="$ANSWER" ANSWER=''
        [ -n "$TOKEN" ] || die "could not pull $r (a private copy of the images needs --registry-token-file; offline, --images-from)"
        registry_login || die "docker login $REGISTRY refused the token"
        pull_one "$r" || die "could not pull $r even with the token (a private copy of the images needs --registry-token-file; offline, --images-from)"
      fi
    done
  fi

  # ── the release bundle, from the pinned web image ───────────────────────────────────────
  DIR="$OPT/releases/$VARIC_VERSION"
  REF_web="$(printf '%s' "$MAP" | awk '$1 == "varic-web" { print $2 }')"
  if [ "$UPDATE" = 1 ] && [ "$(readlink -f "$OPT/current")" = "$(readlink -f "$DIR" 2>/dev/null || echo "$DIR")" ]; then
    cleanup
    say "already on $VARIC_VERSION: making sure it runs"
    exec "$DIR/infra/selfhost/varic" _ensure
  fi

  say "release $VARIC_VERSION → $DIR"
  rm -rf "$DIR.new"
  mkdir -p "$DIR.new"
  cid="$(docker create "$REF_web")"
  docker cp "$cid:/opt/varic-release/." "$DIR.new/" || { docker rm "$cid" >/dev/null; die "$REF_web carries no release bundle (/opt/varic-release)"; }
  docker rm "$cid" >/dev/null
  # The bundle names the release it is, a uat build (x.y.z-uat.N) included: `varic version`,
  # the next update and a rollback tell one build from the next.
  [ "$(tr -d '[:space:]' <"$DIR.new/VERSION")" = "$VARIC_VERSION" ] \
    || die "the web image's bundle is version $(cat "$DIR.new/VERSION"), not the pinned $VARIC_VERSION"
  # Every `image:` → its resolved pin, build: blocks dropped, one fixed project name (volumes
  # keep their names across release directories). varic's own images are written
  # <repo>:${VARIC_VERSION:-local} in the compose file, the others <repo>:<tag>.
  for n in $(names); do
    repo="$(pin "$n" 2)"
    case "$repo" in
      ghcr.io/varic-org/*) src="ghcr.io/varic-org/$n:\${VARIC_VERSION:-local}" ;; # the compose name
      *) src="$repo:$(pin "$n" 3)" ;;
    esac
    printf '%s %s\n' "$src" "$(printf '%s' "$MAP" | awk -v n="$n" '$1 == n { print $2 }')"
  done >"$DIR.new/images.map"
  awk '
    NR == FNR { to[$1] = $2; next }
    FNR == 1 { print "name: varic" }
    skip { match($0, /^ */); if (RLENGTH > ind || $0 ~ /^[[:space:]]*$/) next; skip = 0 }
    /^ *build:/ { match($0, /^ */); ind = RLENGTH; skip = 1; next }
    /^ *image: / { k = $0; sub(/^ *image: */, "", k); if (k in to) sub(/image: .*/, "image: " to[k]) }
    { print }' "$DIR.new/images.map" "$DIR.new/docker-compose.prod.yml" >"$DIR.new/compose.tmp"
  mv "$DIR.new/compose.tmp" "$DIR.new/docker-compose.prod.yml"
  rm -f "$DIR.new/images.map"
  if grep -nE '^ +build:' "$DIR.new/docker-compose.prod.yml" >&2 \
    || grep -nE '^ *image: ' "$DIR.new/docker-compose.prod.yml" | grep -vE '@sha256:[0-9a-f]{64}$|image: varic\.local/' >&2; then
    die "the bundled compose file kept an unpinned image or a build (above): this release needs a new pin"
  fi
  ln -sfn "$ETC/varic.env" "$DIR.new/.env.prod"
  chmod 755 "$DIR.new/infra/selfhost/varic"
  # Signatures (cosign keyless, verify_images.sh): pulled images must pass, fail closed. A loaded
  # one has no registry to be checked against: said, not hidden.
  if [ -f "$DIR.new/infra/scripts/selfhost/verify_images.sh" ]; then
    if [ -n "$PULL" ]; then
      ensure_cosign
      say "verify the image signatures"
      DOCKER_CONFIG="${TMPCFG:-${DOCKER_CONFIG:-$HOME/.docker}}" VARIC_REGISTRY_USER="$REG_USER" VARIC_REGISTRY_TOKEN="$TOKEN" \
        bash "$DIR.new/infra/scripts/selfhost/verify_images.sh" "$VARIC_VERSION" \
        || die "the $VARIC_VERSION images failed signature verification: nothing was changed"
    else
      warn "images already here or loaded (--images-from): their signatures were not verified"
    fi
  fi
  TOKEN=''
  cleanup
  rm -rf "$DIR"
  mv "$DIR.new" "$DIR"

  mkdir -p "$BIN"
  ln -sfn "$OPT/current/infra/selfhost/varic" "$BIN/varic"
  export VARIC_ROOT="$R"
  if [ "$UPDATE" = 1 ]; then
    exec "$DIR/infra/selfhost/varic" _apply
  fi
  ln -sfn "$DIR" "$OPT/current"
  eval "set -- $SETUP_ARGS --box $BOX"
  exec "$DIR/infra/selfhost/varic" _setup "$@"
}

main "$@"
