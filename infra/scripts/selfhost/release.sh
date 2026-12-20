# shellcheck shell=bash
# The installed layout (R679): what `varic` (infra/selfhost/varic) runs, from inside one
# release directory /opt/varic/releases/<version> that infra/selfhost/install.sh made from the
# pinned images. Config is /etc/varic/varic.env (every release's .env.prod links to it); data,
# backups and the box bundles under /var/lib/varic; `current` and `previous` link releases;
# `.installed` says the first setup finished. Nothing is built and nothing is a git clone.
# Sourced; uses lib, env, preflight, tls, backup, trial.

R="${VARIC_ROOT:-}"
OPT="$R/opt/varic"
ETC="$R/etc/varic"
ENV_FILE="$ETC/varic.env"
DATA="$R/var/lib/varic"
UNITS="$R/etc/systemd/system"
# The renew hook and set-domain's messages name the stable paths, never one release's.
export VARIC_HOOK_DIR="$OPT/current"

version_of() { tr -d '[:space:]' <"$1/VERSION"; }

# How many characters $1 has, counted under a UTF-8 locale this machine has (Debian and Ubuntu
# ship C.UTF-8) whatever locale the script runs in. Prints nothing where there is none: bytes
# would overcount, so the caller lets the name through and the backend decides.
char_count() (
  for l in C.UTF-8 en_US.UTF-8; do
    { LC_ALL="$l"; } 2>/dev/null
    probe='é'
    [ "${#probe}" != 1 ] || { printf '%s' "${#1}"; exit 0; }
  done
)

# First install: --domain D --email E [--admin-email A] [--skip-dns-check] | --trial [--ip X], plus --box 0|1
# and [--workspace-name N]; safe to re-run (the
# env file, the certificate and the admin are kept), which is how a half-done install finishes.
setup_release() {
  local domain='' email='' admin='' skip_dns=0 trial=0 ip='' box=0 workspace=''
  while [ $# -gt 0 ]; do
    case "$1" in
      --workspace-name) [ $# -ge 2 ] || die "--workspace-name needs a value"; workspace="$2"; shift 2 ;;
      --trial) trial=1; shift ;;
      --ip) ip="${2:?--ip needs a value}"; shift 2 ;;
      --domain) domain="${2:?--domain needs a value}"; shift 2 ;;
      --email) email="${2:?--email needs a value}"; shift 2 ;;
      --admin-email) admin="${2:?--admin-email needs a value}"; shift 2 ;;
      --skip-dns-check) skip_dns=1; shift ;;
      --box) box="${2:?--box needs 0 or 1}"; shift 2 ;;
      *) die "setup: unknown argument $1" ;;
    esac
  done
  if [ "$trial" = 1 ]; then
    [ -z "$domain$email" ] || die "--trial serves this host's IP over HTTP: drop --domain/--email (a domain later: sudo varic set-domain --domain D --email E)"
    [ -n "$ip" ] || ip="$(public_ip)" || die "could not find this host's public IPv4: pass --ip X"
    valid_ipv4 "$ip" || die "not an IPv4 address: $ip"
    domain="$ip"
    admin="${admin:-$(trial_admin_email "$ip")}"
    [[ "$admin" == *@* ]] || die "not an email address: $admin"
  else
    [ -z "$ip" ] || die "--ip goes with --trial"
    [ -n "$domain" ] && [ -n "$email" ] || die "pass --domain D --email E (or --trial)"
    domain="$(printf '%s' "$domain" | tr '[:upper:]' '[:lower:]')"
    admin="${admin:-$email}"
    [[ "$email" == *@* && "$admin" == *@* ]] || die "not an email address: $email / $admin"
  fi
  # The name as bootstrap_admin will read it (trimmed; blank = the default), checked here so a
  # bad one stops before the server is set up rather than at its last step. bootstrap_admin
  # holds the rules; this only mirrors them early.
  workspace="${workspace#"${workspace%%[![:space:]]*}"}"
  workspace="${workspace%"${workspace##*[![:space:]]}"}"
  [[ "$workspace" != *[[:cntrl:]]* ]] || die "a workspace name cannot contain a line break or other control character"
  local chars; chars="$(char_count "$workspace")"
  [ "${chars:-0}" -le 120 ] || die "a workspace name is at most 120 characters"
  require_root
  if [ -f "$ENV_FILE" ]; then
    local was was_trial
    was="$(env_get "$ENV_FILE" VARIC_DOMAIN)"
    was_trial="$(env_get "$ENV_FILE" VARIC_TRIAL)"
    [ "$was" = "$domain" ] && [ "${was_trial:-0}" = "$trial" ] \
      || die "$ENV_FILE is for '$was'$([ "$was_trial" = 1 ] && echo ' (trial)'); it is never rewritten. Re-run with that, or move a trial to a domain with: sudo varic set-domain --domain D --email E"
  fi
  install_deps
  require_compose
  ensure_memory
  require_ports_free
  [ "$trial" = 1 ] || check_dns "$domain" "$skip_dns"
  # What `varic uninstall --keep-data` kept (uninstall.sh). Its env file is still here, so the
  # check above already held this install to the same domain.
  if [ -f "$ETC/kept-data" ]; then
    local kept_v kept_at
    kept_v="$(env_get "$ETC/kept-data" version)"
    kept_at="$(env_get "$ETC/kept-data" at)"
    docker volume inspect varic_postgres_data >/dev/null 2>&1 || die "the data \`varic uninstall --keep-data\` kept is gone (docker volume varic_postgres_data).
  Restore: /root/varic-final-*.tar.gz (docs/SELF_HOSTING.md, Restore onto a fresh server).
  Start over: sudo rm -r /etc/varic /var/lib/varic, then re-run."
    if [ "$kept_v" != "$(version_of .)" ] && [ "$(printf '%s\n%s\n' "$kept_v" "$(version_of .)" | sort -V | tail -n1)" = "$kept_v" ]; then
      die "this data is from varic $kept_v, newer than $(version_of .): install $kept_v or newer: curl -fsSL https://get.varic.ai/v/$kept_v | sudo sh -s -- <the same options>"
    fi
    say "picking up the data kept on $kept_at (varic $kept_v)"
  fi
  # A database volume left by an earlier install (same compose project, `varic_postgres_data`)
  # holds THAT install's password: with this install's fresh env, migrate died in a bare
  # psycopg2 traceback (first stranger install, 2026-11-30). Only a first install can meet it — a restore
  # puts /etc/varic/varic.env back before running the installer, and an update has one.
  if [ ! -e "$ENV_FILE" ] && docker volume inspect varic_postgres_data >/dev/null 2>&1; then
    die "a varic database from an earlier install is still here (docker volume varic_postgres_data) and its password is not this install's.
  Keep that data: put its /etc/varic/varic.env back first (docs/SELF_HOSTING.md, Restore onto a fresh server), then re-run.
  Start over: docker volume rm varic_postgres_data (destroys that data), then re-run."
  fi

  install -d -m 700 "$ETC"
  if [ ! -e "$ENV_FILE" ]; then
    write_env_prod .env.prod.example "$ENV_FILE" "$domain" "$trial"
    local tmp; tmp="$(mktemp "$ENV_FILE.XXXXXX")"
    { grep -v '^VARIC_DATA_DIR=' "$ENV_FILE"; echo "VARIC_DATA_DIR=$DATA"; } >"$tmp"
    chmod 600 "$tmp"
    mv "$tmp" "$ENV_FILE"
  fi
  mkdir -p /var/www/certbot "$(data_dir)"
  reach_check
  migrate
  say "start (HTTP until the certificate exists)"
  dc up -d
  isolate_box
  if [ "$trial" = 0 ]; then
    ensure_cert "$domain" "$email"
    install_renew_hook
    say "restart nginx (serves HTTPS now)"
    dc restart nginx
  fi
  install_varic_backup_timer
  health "$domain"
  workers_check
  renderer_check

  say "admin $admin"
  local out password
  # The name applies only to a workspace this run creates (bootstrap_admin): a re-run renames
  # nothing. One argument, so a name that starts with a dash is still a name.
  out="$(dc run --rm -T backend python manage.py bootstrap_admin --email "$admin" ${workspace:+"--workspace-name=$workspace"} </dev/null)"
  printf '%s\n' "$out" | grep -v '^password: '
  password="$(printf '%s\n' "$out" | sed -n 's/^password: //p')"
  # Neither a Resend key nor an SMTP host in the env file = nothing is ever emailed: the same
  # test as the backend's mailer.is_configured() (services/backend/devtools/mailer.py); a new
  # transport changes both. Said at the very end, and also
  # with the password when a worker install comes in between and would bury it.
  local email_note='' early_note=''
  [ -n "$(env_get "$ENV_FILE" RESEND_API_KEY)$(env_get "$ENV_FILE" EMAIL_HOST)" ] || email_note="
  Email is not set up: sign-up and verification emails need a provider. Set
  RESEND_API_KEY (Resend) or EMAIL_HOST + EMAIL_HOST_USER + EMAIL_HOST_PASSWORD (any SMTP
  provider), and DEFAULT_FROM_EMAIL in $ENV_FILE, then: sudo varic start
  Until then verification codes are only in the backend log: sudo varic logs backend | grep code="
  [ "$box" = 0 ] || early_note="$email_note"
  # Here, not at the end: the password exists only now, and the steps after it can fail.
  cat <<EOF

  varic $(version_of .) is up: $(app_scheme)://$domain
  Sign in as: $admin
  Password:   ${password:-(unchanged; to set a new one: sudo varic admin-reset $admin)}$early_note
EOF
  box_script_check "$domain"
  : >"$OPT/.installed"
  rm -f "$ETC/kept-data"
  if [ "$box" = 1 ]; then
    ( box_add ) || warn "the worker on this machine did not install (above); the server is fine. Again: sudo varic worker add"
  fi

  cat <<EOF

  Next: add an AI provider (any) + a GitHub token in the app.
  $([ "$box" = 1 ] && echo 'This machine is also a worker: Settings → All workers shows it.' || echo 'A worker on this machine later: sudo varic worker add (or connect another machine from the app).')
  Update later with the same command, or: sudo varic update. Status: varic status$email_note
EOF
  if [ "$trial" = 1 ]; then trial_notice "http://$domain"; fi
}

# The rules that keep a same-machine box away from the server's containers, when the release
# carries them (box_isolation.sh). Applied after every start: docker rewrites its own chains.
isolate_box() {
  [ -f infra/scripts/selfhost/box_isolation.sh ] || return 0
  say "worker isolation"
  box_isolation apply   # lib.sh: warns, never fails the start or the update
}

# Daily backup into $VARIC_BACKUP_DIR through the CLI, so it follows `current`.
install_varic_backup_timer() {
  say "daily backup timer"
  cat >"$UNITS/varic-backup.service" <<'EOF'
[Unit]
Description=varic — back up the server
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/varic backup
EOF
  cat >"$UNITS/varic-backup.timer" <<'EOF'
[Unit]
Description=varic — daily server backup

[Timer]
OnCalendar=*-*-* 03:00
RandomizedDelaySec=30m
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now varic-backup.timer
}

# This release has no per-project local/cloud mark: a project still marked `local` would become a
# cloud one, its agents running on the team's worker with the team's key. Only the operator can
# say those may go, so the update stops and lists them. to_jsonb reads a database that no longer
# has the column as "none"; to_json escapes whatever a name holds before it reaches a terminal.
local_projects_check() {
  local rows
  # shellcheck disable=SC2016  # expanded by the container's shell
  rows="$(dc exec -T db sh -c 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh \
    "select '    #' || p.id || ' ' || to_json(p.name) || ', workspace ' || coalesce(to_json(w.name)::text, 'none') from devtools_project p left join devtools_workspace w on w.id = p.workspace_id where to_jsonb(p)->>'execution_mode' = 'local' order by p.id" </dev/null)" \
    || die "could not check the database for projects marked local (above). Nothing was changed. Start the server (sudo varic start), then update again."
  [ -n "$rows" ] || return 0
  die "not updated: this server has $(printf '%s\n' "$rows" | grep -c .) project(s) marked local (made in the desktop app to run on someone's own computer):
$rows
  $(version_of .) would turn them into cloud projects: their agents could run on this server's workers and spend the team's AI key.
  Nothing was changed: $(version_of "$UPD_OLD") is still running.
  To update, delete them with their tickets, runs, chats and agents (code on computers and on GitHub is not touched):
    sudo varic backup
    cd $OPT/current
    sudo docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T backend python manage.py shell -c \"from devtools.models import Project; print(Project.objects.filter(execution_mode='local').delete())\"
  Then update again."
}

# Update to THIS release from `current` (R448's order): the images are already here (install.sh
# pulled or loaded them) → no local projects → nginx -t → stop the app → backup → migrate → up → health → workers. A failure
# from the stop on rolls back to `current` and, once migrate ran, restores this update's own
# backup. `current`/`previous` move only after the new release is healthy. `.update-backup`
# records "<version it came from> <backup>": only a rollback to exactly that version restores it.
apply_release() {
  require_root
  [ -f .env.prod ] || die "no $ENV_FILE: install first (curl -fsSL https://get.varic.ai | sudo sh)"
  UPD_NEW="$REPO_DIR"
  UPD_OLD="$(readlink -f "$OPT/current")"
  UPD_DOMAIN="$(env_get .env.prod VARIC_DOMAIN)"
  local ts; ts="$(date -u +%Y%m%dT%H%M%SZ)"
  UPD_BACKUP="$VARIC_BACKUP_DIR/$ts.tar.gz"
  UPD_STAGE=built
  say "update $(version_of "$UPD_OLD") → $(version_of .)"
  local_projects_check
  trap release_exit EXIT
  UPD_STEP='private allowlist'
  reach_check
  UPD_STEP='nginx -t'
  nginx_check
  UPD_STEP=backup UPD_STAGE=stopped
  say "stop the app for the backup (nothing writes after it; nginx stays up)"
  dc stop "${APP_SERVICES[@]}"
  ( backup_now "$ts" )
  UPD_STEP=migrate UPD_STAGE=migrated
  migrate
  UPD_STEP='up -d'
  say "up -d"
  dc up -d
  UPD_STEP='worker isolation'
  isolate_box
  UPD_STEP='restart nginx'
  dc restart nginx
  UPD_STEP=health
  health "$UPD_DOMAIN"
  UPD_STEP=workers
  workers_check
  trap - EXIT
  echo "$(version_of "$UPD_OLD") $UPD_BACKUP" >.update-backup
  ln -sfn "$UPD_OLD" "$OPT/previous"
  ln -sfn "$UPD_NEW" "$OPT/current"
  renderer_check
  say "updated to $(version_of .); back with: sudo varic rollback"
  echo "Workers keep the version they were installed with; the app marks any that no longer match (project Settings → Worker → Reinstall)."
}

release_exit() {
  local rc=$? rrc db
  trap - EXIT
  [ "$rc" = 0 ] && return 0
  warn "update to $(version_of "$UPD_NEW") failed at: $UPD_STEP. Rolling back to $(version_of "$UPD_OLD")."
  set +e
  ( set -e; cd "$UPD_OLD"; REPO_DIR="$UPD_OLD"; roll_back_release )
  rrc=$?
  if [ "$rrc" != 0 ]; then
    warn "the rollback itself failed (above). Nothing more is tried. By hand:
  cd $UPD_OLD$([ "$UPD_STAGE" = migrated ] && echo " && sudo varic restore-backup $UPD_BACKUP")
  docker compose --env-file .env.prod -f docker-compose.prod.yml up -d && docker compose --env-file .env.prod -f docker-compose.prod.yml restart nginx"
    exit "$rc"
  fi
  case "$UPD_STAGE" in
    built) db="untouched: nothing was stopped, the old release kept serving" ;;
    stopped) db="untouched (migrate never ran); the app was restarted as it was" ;;
    migrated) db="restored from $UPD_BACKUP" ;;
  esac
  warn "rolled back: $(version_of "$UPD_OLD") is serving again ($UPD_OLD is still current).
  failed:   $UPD_STEP (update to $(version_of "$UPD_NEW"))
  database: $db"
  exit "$rc"
}

roll_back_release() {
  case "$UPD_STAGE" in
    built) return 0 ;;
    stopped)
      say "rollback: start the app again (its containers still run the old images)"
      dc start "${APP_SERVICES[@]}" ;;
    migrated)
      restore_backup "$UPD_BACKUP"
      host_never_write
      dc up -d
      isolate_box
      dc restart nginx ;;
  esac
  health "$UPD_DOMAIN"
  workers_check
}

# `varic rollback`: back to `previous`. When `current` came from exactly that version by an
# update, its database goes back to the backup that update took just before it migrated (all
# written since is lost, so it asks). Any other `previous` (e.g. the release a rollback just
# left) is ahead, not behind: that is an update, run as one.
rollback_release() {
  local yes=0 cur prev from='' bk='' a
  [ "${1:-}" = --yes ] && yes=1
  require_root
  cur="$(readlink -f "$OPT/current")"
  prev="$(readlink -f "$OPT/previous" 2>/dev/null || true)"
  [ -n "$prev" ] && [ -d "$prev" ] && [ "$prev" != "$cur" ] || die "no previous release to roll back to"
  [ ! -f "$cur/.update-backup" ] || read -r from bk <"$cur/.update-backup"
  if [ "${from:-}" != "$(version_of "$prev")" ]; then
    say "$(version_of "$prev") is not the release $(version_of "$cur") was updated from: going forward to it, as an update"
    cd "$prev"
    REPO_DIR="$prev"
    apply_release
    return
  fi
  [ -f "$bk" ] || die "the backup $(version_of "$cur")'s update took is gone ($bk): cannot put its database back"
  warn "roll back $(version_of "$cur") → $(version_of "$prev").
  database: restored from $bk, the backup taken just before the update: everything written since is LOST"
  if [ "$yes" = 0 ]; then
    [ -t 0 ] || die "not confirmed: re-run with --yes"
    read -r -p "Type yes to roll back: " a
    [ "$a" = yes ] || die "not confirmed"
  fi
  cd "$prev"
  REPO_DIR="$prev"
  restore_backup "$bk"
  host_never_write
  dc up -d
  isolate_box
  dc restart nginx
  health "$(env_get .env.prod VARIC_DOMAIN)"
  workers_check
  ln -sfn "$cur" "$OPT/previous"
  ln -sfn "$prev" "$OPT/current"
  say "rolled back to $(version_of "$prev")"
}

# The same release again (and `varic start`): migrate (a no-op when nothing is pending), up.
ensure_release() {
  require_root
  reach_check
  migrate
  dc up -d
  isolate_box
  dc restart nginx
  health "$(env_get .env.prod VARIC_DOMAIN)"
  workers_check
  say "varic $(version_of .) is running"
}

# A box on this machine: a single-use token for the box named this-server (mint_box_token),
# spent by the server's own /box/install.sh. A re-run reinstalls that same box.
box_add() {
  require_root
  local url token
  url="$(env_get .env.prod PUBLIC_APP_URL)"
  say "worker on this machine, connected to $url"
  token="$(dc run --rm -T backend python manage.py mint_box_token </dev/null | tail -n1)"
  [[ "$token" == vbx_* ]] || die "could not get a worker install token (above)"
  curl -fsSL "$url/box/install.sh" | sh -s -- --token "$token"
  # Its setup container's network is this host's too (R797): with a list set, the app learns it now.
  if [ -n "$(env_get .env.prod VARIC_PRIVATE_ALLOW)" ]; then
    say "the worker's network is this server's own: the app restarts to never reach it"
    host_never_write
    dc up -d
    isolate_box
    dc restart nginx
  fi
}

# `varic admin-reset EMAIL`. At a terminal (stdin AND stdout: `PW=$(varic admin-reset E)` still
# captures a generated one) the operator picks the password: typed twice, hidden,
# and handed to the backend on stdin only (never an argument, never printed). bootstrap_admin
# exits 3 when it refuses the password itself, which asks again; any other failure stops. With
# no terminal there is nobody to ask: a generated one is printed once. Echo is off from before
# the first prompt to the exit, not per prompt (`read -s` leaves a gap between two prompts where
# fast typing shows, and leaves echo off when interrupted); the EXIT trap puts the terminal back.
admin_reset() {
  local email="$1" pw again rc cancelled="cancelled: the password is unchanged"
  if [ ! -t 0 ] || [ ! -t 1 ]; then
    dc run --rm -T backend python manage.py bootstrap_admin --email "$email" --reset-password </dev/null
    return
  fi
  ADMIN_RESET_TTY="$(stty -g)"
  trap 'stty "$ADMIN_RESET_TTY"' EXIT
  trap 'echo >&2; exit 130' INT TERM
  stty -echo
  while :; do
    IFS= read -r -p "New password for $email: " pw || { echo >&2; die "$cancelled"; }
    echo >&2
    IFS= read -r -p "Again: " again || { echo >&2; die "$cancelled"; }
    echo >&2
    if [ "$pw" != "$again" ]; then warn "the two did not match: nothing was changed"; continue; fi
    rc=0
    printf '%s\n' "$pw" | dc run --rm -T backend python manage.py bootstrap_admin --email "$email" --reset-password --password-stdin || rc=$?
    [ "$rc" = 3 ] || return "$rc"
  done
}

status_release() {
  local d prev
  d="$(env_get .env.prod VARIC_DOMAIN)"
  prev="$(readlink -f "$OPT/previous" 2>/dev/null || true)"
  echo "varic $(version_of .) at $(app_scheme)://$d"
  echo "release:  $REPO_DIR"
  [ -z "$prev" ] || [ ! -d "$prev" ] || echo "previous: $(version_of "$prev") (sudo varic rollback)"
  dc ps
  ( VARIC_HEALTH_TRIES=1 health "$d" ) || true
}
