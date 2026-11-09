# shellcheck shell=bash
# Shared helpers of the installed server (infra/selfhost/varic, release.sh). Sourced, never run;
# expects REPO_DIR and a cwd of REPO_DIR, one release directory (compose resolves .env.prod and
# every ./ mount from there).

say()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31mxx %s\033[0m\n' "$*" >&2; exit 1; }

# The same invocation the cert renew hook uses: always --env-file (the 2026-09 TLS expiry).
dc() { docker compose --env-file .env.prod -f docker-compose.prod.yml "$@"; }

env_get() { sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n1; }

# A box on this machine reaches the server only through nginx's 80/443 (R680). Never fails a
# deploy: a missing guard is a warning with the way to fix it.
box_isolation() {
  bash infra/scripts/selfhost/box_isolation.sh "$1" \
    || warn "worker isolation $1 failed (above): a worker on this machine could reach the database. Fix it, then: sudo bash infra/scripts/selfhost/box_isolation.sh apply"
}

# Box bundles, desktop updates, site vhosts. Same default the compose file uses (PR 7).
data_dir() {
  local d; d="$(env_get .env.prod VARIC_DATA_DIR)"
  printf '%s\n' "${d:-$REPO_DIR/.varic-data}"
}

require_root() { [ "$(id -u)" = 0 ] || die "run as root (sudo)"; }

# Everything that writes to the database or the data volumes. db, redis, nginx and the
# renderer are not in it: a stop for a backup or a restore keeps them up.
# shellcheck disable=SC2034  # read by release.sh and backup.sh
APP_SERVICES=(backend boxlink celery celery-checks celery-beat)

# A fresh volume's initdb outlives `up -d`. Its temporary server listens on the socket only,
# so ready over TCP means the real server is up.
wait_db() {
  local _ n="${VARIC_DB_WAIT:-90}"
  say "db + redis up, waiting for postgres"
  dc up -d db redis
  for _ in $(seq 1 "$n"); do
    # shellcheck disable=SC2016  # expanded by the container's shell
    dc exec -T db sh -c 'exec pg_isready -q -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' </dev/null && return 0
    sleep 1
  done
  die "postgres did not become ready in ${n}s: check \`docker compose --env-file .env.prod -f docker-compose.prod.yml logs db\`"
}

# </dev/null: `compose run` otherwise attaches stdin and can eat the rest of a piped script
# (deploy-all.sh, verified live 2026-07-09). -T alone does not stop it.
migrate() {
  wait_db
  say "migrate (before any new code serves)"
  dc run --rm -T backend python manage.py migrate --noinput </dev/null
}

# nginx -t on the new image + config, before anything is swapped. Config only: the upstream
# hosts are pinned to loopback, so a down (or old) backend can neither fail nor pass it. An
# extras block skipped for a missing cert drops that whole site, so it stops the update unless
# VARIC_ALLOW_SKIPPED_EXTRAS=1 says that is expected.
nginx_check() {
  local ovr out
  ovr="$(mktemp "${TMPDIR:-/tmp}/varic-nginx-check.XXXXXX.yml")"
  printf 'services:\n  nginx:\n    extra_hosts: ["backend:127.0.0.1", "boxlink:127.0.0.1"]\n' >"$ovr"
  say "nginx -t on the new image + config, before anything is swapped"
  out="$(dc -f "$ovr" run --rm --no-deps -T nginx nginx -t </dev/null 2>&1)" || {
    rm -f "$ovr"
    die "new nginx config is invalid: nothing was migrated or restarted; the old stack is still serving.
$out"
  }
  rm -f "$ovr"
  printf '%s\n' "$out"
  case "$out" in
    *'WARNING skipped'*)
      [ "${VARIC_ALLOW_SKIPPED_EXTRAS:-0}" = 1 ] \
        || die "an extras site would be dropped (above: WARNING skipped). Fix its certificate, or re-run with VARIC_ALLOW_SKIPPED_EXTRAS=1 to serve without it." ;;
  esac
}

# http on a trial install (VARIC_TRIAL=1, setup --trial), https on every other.
app_scheme() {
  if [ "$(env_get .env.prod VARIC_TRIAL)" = 1 ]; then echo http; else echo https; fi
}

# Root 200 and the API's auth wall 401 = nginx, the SPA and the backend are all answering.
health() {
  local d="$1" s root=000 api=000 i n="${VARIC_HEALTH_TRIES:-20}"
  s="$(app_scheme)"
  for i in $(seq 1 "$n"); do
    root="$(curl -s -o /dev/null -w '%{http_code}' "$s://$d/" || true)"
    api="$(curl -s -o /dev/null -w '%{http_code}' "$s://$d/api/devtools/projects/" || true)"
    if [ "$root" = 200 ] && [ "$api" = 401 ]; then say "healthy: / $root, /api $api"; return 0; fi
    [ "$i" = "$n" ] || sleep 3
  done
  die "unhealthy: / $root, /api $api (want 200 / 401; 502 = upstream, 000 = TLS or DNS)"
}

box_script_check() {
  local d="$1" s script
  s="$(app_scheme)"
  say "last check: /box/install.sh points workers at $d"
  script="$(curl -fsS "$s://$d/box/install.sh" || true)"
  grep -qF "$d" <<<"$script" \
    || die "$s://$d/box/install.sh does not name $d: workers would install against the wrong server (check PUBLIC_APP_URL in .env.prod)"
}

# Chat's PDFs come from the `renderer` container. It is an optional capability — without it
# a chat answer hands back the HTML and says so — so a failed check warns and the deploy
# still succeeds. The smoke also proves the container is sealed (no network, read-only, non-root).
renderer_check() {
  say "render sidecar: one PDF through the backend, and the container's seals"
  bash infra/scripts/renderer_smoke.sh \
    || warn "the render sidecar did not pass (above). The deploy is fine; chat will hand back HTML instead of a PDF until it does.
  Look at: docker compose --env-file .env.prod -f docker-compose.prod.yml logs renderer
  Re-check: bash infra/scripts/renderer_smoke.sh"
}
