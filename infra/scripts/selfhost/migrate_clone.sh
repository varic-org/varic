#!/usr/bin/env bash
# One-time move of a server that runs from a git checkout (the old `deploy.sh` layout, e.g.
# /opt/maestro) onto the installed image layout (/opt/varic/releases/<ver>, /etc/varic/varic.env)
# that `varic update` and varic-deploy run (R684). Run as root, from that checkout:
#
#   sudo bash infra/scripts/selfhost/migrate_clone.sh --version X --email E --dry-run   # checks + plan, changes nothing
#   sudo bash infra/scripts/selfhost/migrate_clone.sh --version X --email E             # the move
#   sudo bash infra/scripts/selfhost/migrate_clone.sh --rollback                        # back to the checkout's containers
#
#   --version X                 the release to install (pinned at get.varic.ai/v/X)
#   --email E                   the certificate's email and an EXISTING admin account (never a new one)
#   --registry-token-file F     ghcr.io read:packages token (default /etc/varic/registry-token when present)
#   --installer FILE            a pinned install.sh instead of get.varic.ai/v/X (pin.py render)
#
# Nothing of the checkout is deleted or changed: its .env.prod is COPIED to /etc/varic/varic.env,
# its compose volumes are COPIED into the `varic` project's, its containers are stopped (not
# removed), VARIC_DATA_DIR keeps pointing where it did (box-releases, desktop-releases, sites
# stay put). A backup of the checkout's stack is taken first. Downtime = stop → copy → pull →
# migrate → healthy.
set -euo pipefail
# shellcheck source-path=SCRIPTDIR/../../..

CLONE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
R="${VARIC_ROOT:-}"
OPT="$R/opt/varic"
ETC="$R/etc/varic"
STATE="$ETC/migrated-from"
GET="${VARIC_GET_URL:-https://get.varic.ai}"
# Every named volume docker-compose.prod.yml declares, minus renderer_sock (a tmpfs).
VOLS=(postgres_data static_volume job_logs extension_assets chat_attachments)

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31mxx %s\033[0m\n' "$*" >&2; exit 1; }
env_get() { sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n1; }

version='' email='' token_file='' installer='' dry=0 rollback=0
while [ $# -gt 0 ]; do
  case "$1" in
    --version) version="${2:?--version needs x.y.z}"; shift 2 ;;
    --email) email="${2:?--email needs a value}"; shift 2 ;;
    --registry-token-file) token_file="${2:?--registry-token-file needs a file}"; shift 2 ;;
    --installer) installer="${2:?--installer needs a file}"; shift 2 ;;
    --dry-run) dry=1; shift ;;
    --rollback) rollback=1; shift ;;
    -h|--help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option: $1 (--help)" ;;
  esac
done
[ "$(id -u)" = 0 ] || die "run as root (sudo)"
cd "$CLONE"

# The checkout's compose project, from its running backend: compose named it after the directory
# (or COMPOSE_PROJECT_NAME), and every volume is <project>_<name>.
old_project() {
  local p
  p="$(docker ps -a --filter label=com.docker.compose.service=backend \
    --filter "label=com.docker.compose.project.working_dir=$CLONE" \
    --format '{{.Label "com.docker.compose.project"}}' | sort -u)"
  [ -n "$p" ] || die "no backend container of a compose project in $CLONE: is this the checkout that serves?"
  [ "$(printf '%s\n' "$p" | grep -c .)" = 1 ] || die "more than one compose project in $CLONE: $p"
  printf '%s\n' "$p"
}

odc() { COMPOSE_PROJECT_NAME="$OLD" docker compose --env-file .env.prod -f docker-compose.prod.yml "$@"; }

if [ "$rollback" = 1 ]; then
  [ -f "$STATE" ] || die "no $STATE: nothing was migrated here"
  # shellcheck disable=SC1090  # written below: OLD= CLONE_SHA= TS=
  . "$STATE"
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  say "stop the varic project (its volumes are kept)"
  docker ps -q --filter label=com.docker.compose.project=varic | xargs -r docker stop
  say "start $OLD's containers again (they still run the images they ran)"
  docker ps -aq --filter label=com.docker.compose.project=varic | xargs -r docker update --restart=no >/dev/null
  for s in db redis renderer backend boxlink celery celery-checks celery-beat nginx; do
    docker ps -aq --filter "label=com.docker.compose.project=$OLD" --filter "label=com.docker.compose.service=$s" | xargs -r docker start
  done
  docker ps -aq --filter "label=com.docker.compose.project=$OLD" | xargs -r docker update --restart=always >/dev/null
  say "renew hook back to $CLONE; daily varic backup off"
  # shellcheck disable=SC2034  # read by tls.sh
  REPO_DIR="$CLONE"
  . infra/scripts/selfhost/tls.sh
  HOOK="$R$HOOK" VARIC_HOOK_DIR="$CLONE" install_renew_hook
  systemctl disable --now varic-backup.timer 2>/dev/null || true
  rm -f "$R/usr/local/bin/varic" "$OPT/.installed"
  mv "$ETC/varic.env" "$ETC/varic.env.rolled-back-$ts"
  mv "$STATE" "$STATE.rolled-back-$ts"
  warn "rolled back: $OLD serves from $CLONE again. Anything written since the move is in the varic_* volumes only.
  This checkout's deploy.sh is gone from the commit it is on; to update it the old way: git -C $CLONE reset --keep $CLONE_SHA
  No daily backup timer runs now. To move again: docker volume rm ${VOLS[*]/#/varic_} (after checking), then re-run without --rollback."
  exit 0
fi

[ -n "$version" ] && [ -n "$email" ] || die "usage: $0 --version X --email E [--registry-token-file F] [--installer FILE] [--dry-run]"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "--version is x.y.z (got $version)"
[ -n "$token_file" ] || [ ! -f "$ETC/registry-token" ] || token_file="$ETC/registry-token"

# ── checks: every one runs in --dry-run too ─────────────────────────────────────────────────
problems=()
fail() { problems+=("$*"); }
[ -f .env.prod ] && [ -f docker-compose.prod.yml ] || die "$CLONE has no .env.prod + docker-compose.prod.yml: not a checkout install"
[ ! -e "$OPT/.installed" ] || die "$OPT is already installed: nothing to migrate (varic status)"
[ ! -e "$ETC/varic.env" ] || fail "$ETC/varic.env exists already: move it aside first"
OLD="$(old_project)"
domain="$(env_get .env.prod VARIC_DOMAIN)"
[ -n "$domain" ] || fail ".env.prod has no VARIC_DOMAIN"
[ "$(env_get .env.prod VARIC_TRIAL)" != 1 ] || fail ".env.prod is a trial install: this moves HTTPS servers only"
data="$(env_get .env.prod VARIC_DATA_DIR)"
case "$data" in
  /*) ;;
  '') data="$CLONE/.varic-data" ;;
  *) data="$CLONE/${data#./}" ;;
esac
extras="$(env_get .env.prod VARIC_NGINX_EXTRAS)"
case "$extras" in
  ''|/*|./infra/nginx/varic) ;; # the release bundle carries infra/nginx/varic at the same path
  *) fail "VARIC_NGINX_EXTRAS=$extras is a path in this checkout the release does not carry: copy it under $data and point it there" ;;
esac
[ -z "$token_file" ] || [ -r "$token_file" ] || fail "cannot read $token_file"

if [ -z "$installer" ]; then
  installer="$(mktemp "${TMPDIR:-/tmp}/varic-install.XXXXXX")"
  trap 'rm -f "$installer"' EXIT
  curl -fsSL "$GET/v/$version" -o "$installer" || fail "$GET/v/$version does not answer: is $version released and pinned?"
fi
grep -qx "VARIC_VERSION='$version'" "$installer" 2>/dev/null || fail "$installer is not the installer pinned to $version"

need_k=$((5 * 1024 * 1024))
for v in "${VOLS[@]}"; do
  if mp="$(docker volume inspect --format '{{.Mountpoint}}' "${OLD}_$v" 2>/dev/null)"; then
    need_k=$((need_k + $(du -sk "$mp" | cut -f1)))
  else
    fail "no volume ${OLD}_$v"
  fi
  ! docker volume inspect "varic_$v" >/dev/null 2>&1 || fail "volume varic_$v exists already: it would be overwritten"
done
free_k="$(df -Pk /var/lib/docker | awk 'NR == 2 { print $4 }')"
[ "$free_k" -ge "$need_k" ] || fail "need $((need_k / 1048576)) GB free under /var/lib/docker for the copy + images, have $((free_k / 1048576)) GB"

odc exec -T -e VARIC_ADMIN="$email" backend python manage.py shell -c 'import os, sys; from django.contrib.auth import get_user_model as U; sys.exit(0 if U().objects.filter(email__iexact=os.environ["VARIC_ADMIN"], is_superuser=True).exists() else 1)' </dev/null \
  || fail "$email is not an existing superuser here: setup would make a NEW admin. Pass the admin you sign in with."

cat <<EOF

  migrate $CLONE (compose project $OLD, commit $(git rev-parse --short HEAD 2>/dev/null || echo '?')) → varic $version
    env:      .env.prod copied to $ETC/varic.env (0600), VARIC_DATA_DIR=$data, COMPOSE_PROJECT_NAME dropped
    data dir: $data stays where it is (box-releases, desktop-releases, sites, vhosts.d untouched)
    volumes:  ${VOLS[*]/#/${OLD}_} copied to varic_* (originals kept)
    backup:   $CLONE/backups/<ts>.tar.gz of the running stack, before anything stops
    then:     stop $OLD's containers (kept), install.sh --domain $domain --email $email --no-box
    after:    renew hook + daily backup → /opt/varic/current; deploys = sudo varic-deploy update <x.y.z>
EOF
if [ "${#problems[@]}" -gt 0 ]; then
  printf '\033[1;31mxx %s\033[0m\n' "${problems[@]}" >&2
  die "${#problems[@]} problem(s) above: nothing was changed"
fi
if [ "$dry" = 1 ]; then say "dry run: every check passed, nothing was changed"; exit 0; fi

# ── the move ───────────────────────────────────────────────────────────────────────────────
# shellcheck disable=SC2034  # read by lib.sh and backup.sh
REPO_DIR="$CLONE"
. infra/scripts/selfhost/lib.sh
. infra/scripts/selfhost/backup.sh
dc() { odc "$@"; }
( backup_now )

install -d -m 700 "$ETC"
tmp="$(mktemp "$ETC/varic.env.XXXXXX")"
chmod 600 "$tmp"
{ grep -v -e '^VARIC_DATA_DIR=' -e '^COMPOSE_PROJECT_NAME=' .env.prod; echo "VARIC_DATA_DIR=$data"; } >"$tmp"
mv "$tmp" "$ETC/varic.env"
printf 'OLD=%q\nCLONE_SHA=%q\n' "$OLD" "$(git rev-parse HEAD 2>/dev/null)" >"$STATE"

say "stop $OLD (containers kept for --rollback, restart policy off so a reboot cannot bring them back)"
docker ps -aq --filter "label=com.docker.compose.project=$OLD" | xargs -r docker update --restart=no >/dev/null
docker ps -q --filter "label=com.docker.compose.project=$OLD" | xargs -r docker stop
for v in "${VOLS[@]}"; do
  say "copy ${OLD}_$v → varic_$v"
  docker volume create --label com.docker.compose.project=varic --label "com.docker.compose.volume=$v" "varic_$v" >/dev/null
  docker run --rm --network none -v "${OLD}_$v:/from:ro" -v "varic_$v:/to" --entrypoint sh postgres:16 -c 'cp -a /from/. /to/'
done

say "install varic $version"
args=(--domain "$domain" --email "$email" --no-box)
[ -z "$token_file" ] || args+=(--registry-token-file "$token_file")
sh "$installer" "${args[@]}" || die "the install failed (above). $OLD's containers are stopped, its volumes untouched.
  Finish: fix the cause, then the installer alone resumes the half-done setup:
          sh <the installer for $version> ${args[*]}
  Back:   sudo bash $CLONE/infra/scripts/selfhost/migrate_clone.sh --rollback"
say "moved: varic $version serves $domain from $OPT/current. Back (loses writes since): sudo bash $0 --rollback"
