# shellcheck shell=bash
# varic backup / restore-backup: everything needed to rebuild this server (R449) in one owner-only archive,
#   $VARIC_BACKUP_DIR/<UTC ts>.tar.gz = db.sql (pg_dump) + volumes.tar.gz (chat attachments, extension crops, project rules) + env.prod (holds CREDENTIAL_ENCRYPTION_KEY: without it every stored
#   credential is unreadable) + COMMIT (the release's VERSION). The newest KEEP are kept.
# Sourced by infra/selfhost/varic (and migrate_clone.sh, for a checkout's last backup); uses lib.sh.

KEEP=7
VOLUMES=(chat_attachments extension_assets project_rules)

# Refuse before writing: a backup that fills the disk takes postgres down with it. The staged
# copy plus the archive is at most 2x the data (compression only shrinks it), +1 GB headroom.
require_backup_space() {
  local dir="$1" db_b vol_k need_k free_k
  # shellcheck disable=SC2016  # expanded by the container's shell
  db_b="$(dc exec -T db sh -c 'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select pg_database_size(current_database())"' </dev/null | tr -d '[:space:]')"
  vol_k="$(dc run --rm --no-deps -T --entrypoint du backend -sck "${VOLUMES[@]/#//app/}" </dev/null | awk '$2 == "total" {print $1}')"
  need_k=$((2 * (${db_b:-0} / 1024 + ${vol_k:-0}) + 1024 * 1024))
  free_k="$(df -Pk "$dir" | awk 'NR == 2 {print $4}')"
  [ "$free_k" -ge "$need_k" ] \
    || die "not enough disk for a backup in $dir: $((free_k / 1024)) MB free, need $((need_k / 1024)) MB (2x db $((${db_b:-0} / 1048576)) MB + volumes $((${vol_k:-0} / 1024)) MB, +1 GB). Free space or delete old backups."
}

# [ts]: the archive's name, so `update` knows which backup is its own (never "the newest").
backup_now() {
  local dir="${VARIC_BACKUP_DIR:-$REPO_DIR/backups}" ts="${1:-$(date -u +%Y%m%dT%H%M%SZ)}" work
  install -d -m 700 "$dir"
  require_backup_space "$dir"
  work="$(mktemp -d "$dir/.partial-$ts.XXXXXX")"
  # shellcheck disable=SC2064  # expand now: the locals are gone by the time EXIT fires
  trap "rm -rf $(printf '%q ' "$work" "$dir/.$ts.tar.gz")" EXIT
  say "backup → $dir/$ts.tar.gz"
  # Credentials live in the containers' own env, so nothing secret crosses a command line.
  # shellcheck disable=SC2016  # expanded by the container's shell
  dc exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" --no-owner --no-acl "$POSTGRES_DB"' \
    </dev/null >"$work/db.sql"
  # backend mounts all three data volumes; compose resolves their project-prefixed names.
  dc run --rm --no-deps -T --entrypoint tar backend -C /app -cf - "${VOLUMES[@]}" \
    </dev/null | gzip >"$work/volumes.tar.gz"
  cp .env.prod "$work/env.prod"
  # A release names itself by VERSION; a checkout's last backup (migrate_clone.sh) by its commit.
  git rev-parse HEAD >"$work/COMMIT" 2>/dev/null || cp VERSION "$work/COMMIT"
  (umask 077 && tar -czf "$dir/.$ts.tar.gz" -C "$work" .)
  mv "$dir/.$ts.tar.gz" "$dir/$ts.tar.gz"
  rm -rf "$work"
  trap - EXIT
  find "$dir" -maxdepth 1 -name '*.tar.gz' ! -name '.*' | sort -r | tail -n +$((KEEP + 1)) | xargs -r rm -f
  ls -lh "$dir/$ts.tar.gz"
}

# varic restore-backup, and an update's rollback: the database and the data volumes from one
# archive. Not env.prod or COMMIT: an update changes neither, and a fresh server places them
# by hand (docs/SELF_HOSTING.md §7). The app stays stopped; the caller starts what it means to.
restore_backup() {
  local f="$1"
  tar -tzf "$f" ./db.sql ./volumes.tar.gz >/dev/null || die "$f is not a varic backup (no db.sql + volumes.tar.gz)"
  say "restore ← $f (app stopped until it is done)"
  dc stop "${APP_SERVICES[@]}"
  wait_db
  # shellcheck disable=SC2016  # expanded by the container's shell
  dc exec -T db sh -c 'dropdb --force -U "$POSTGRES_USER" "$POSTGRES_DB" && exec createdb -U "$POSTGRES_USER" "$POSTGRES_DB"' </dev/null
  # shellcheck disable=SC2016
  tar -xzOf "$f" ./db.sql | dc exec -T db sh -c 'exec psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
  tar -xzOf "$f" ./volumes.tar.gz | dc run --rm --no-deps -T --entrypoint tar backend -C /app -xzf -
  say "restored database + volumes from $f"
}
