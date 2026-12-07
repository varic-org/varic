# shellcheck shell=bash
# `sudo varic uninstall [--keep-data] [--no-backup] [--yes]` (R729): the server off this
# machine, after a backup to /root that outlives /var/lib/varic. The model is varic-box
# uninstall (services/host_agent/varic_box.sh): only the exact paths below ever reach rm,
# nothing read from the env file or docker does; docker is touched only by the compose
# project's label or an exact image repo, never an image by force. Every refusal, the
# confirmation and the backup come before the first removal; /opt/varic and the CLI go last,
# and only when every step worked, so a re-run finishes the job. Sourced by
# infra/selfhost/varic after release.sh; uses lib (dc, wait_db, env_get), backup (backup_now)
# and release (R, OPT, ETC, DATA, ENV_FILE, version_of).

UNINSTALL_PROGRAM='/etc/systemd/system/varic-backup.service /etc/systemd/system/varic-backup.timer
/etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload /usr/local/sbin/varic-box-isolation
/etc/systemd/system/varic-box-isolation.service /opt/varic /usr/local/bin/varic'
UNINSTALL_DATA='/etc/varic /var/lib/varic'
UNINSTALL_LABEL=com.docker.compose.project=varic
UNINSTALL_DOMAIN='^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$'

# One path from the two lists above, and nothing else.
uninstall_remove() {
  local p="$1" k
  for k in $UNINSTALL_PROGRAM $UNINSTALL_DATA; do
    [ "$p" = "$k" ] || continue
    [ -e "$R$p" ] || [ -L "$R$p" ] || return 0
    rm -rf -- "$R$p" || return 1
    echo "  removed $p"
    return 0
  done
  die "uninstall: refusing to remove $p"
}

uninstall_left() { U_LEFT="$U_LEFT
  - $1"; }

uninstall_varic_repo() {
  case "$1" in
    ghcr.io/varic-org/varic-backend|ghcr.io/varic-org/varic-renderer|ghcr.io/varic-org/varic-web|varic.local/?*) return 0 ;;
  esac
  return 1
}

# Under /opt/varic/releases, as given or through a symlinked /opt/varic.
uninstall_in_releases() {
  local p real rel
  rel="$(readlink -f "$OPT/releases" 2>/dev/null || true)"
  real="$(readlink -f "$1" 2>/dev/null || true)"
  for p in "$1" "$real"; do
    [ -n "$p" ] || continue
    case "$p/" in "$OPT/releases/"?*) return 0 ;; esac
    if [ -n "$rel" ]; then
      case "$p/" in "$rel/"?*) return 0 ;; esac
    fi
  done
  return 1
}

# Containers of compose project `varic`: ours run from a release directory (U_OURS), anything
# else that took the same project name is not ours (U_FOREIGN). Fails when docker does.
uninstall_containers() {
  local id wd ids
  U_OURS='' U_FOREIGN=''
  command -v docker >/dev/null 2>&1 || return 0
  ids="$(docker ps -aq --filter "label=$UNINSTALL_LABEL")" || return 1
  for id in $ids; do
    wd="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id")" || return 1
    if uninstall_in_releases "$wd"; then U_OURS="$U_OURS $id"; else U_FOREIGN="$U_FOREIGN $id (${wd:-no working dir})"; fi
  done
}

uninstall_present() {
  local p
  for p in $UNINSTALL_PROGRAM $UNINSTALL_DATA; do
    if [ -e "$R$p" ] || [ -L "$R$p" ]; then return 0; fi
  done
  [ ! -e "$R/etc/varic-host/host.env" ] || return 0
  command -v docker >/dev/null 2>&1 || return 1
  [ -n "$(docker ps -aq --filter "label=$UNINSTALL_LABEL")$(docker volume ls -q --filter "label=$UNINSTALL_LABEL")" ]
}

uninstall_timer() {
  local rc=0
  if [ -e "$R/etc/systemd/system/varic-backup.timer" ]; then
    systemctl disable --now varic-backup.timer || rc=1
  fi
  uninstall_remove /etc/systemd/system/varic-backup.timer || rc=1
  uninstall_remove /etc/systemd/system/varic-backup.service || rc=1
  return "$rc"
}

# Any docker call that fails fails the step: the caller then keeps /etc/varic and
# /var/lib/varic, since the volumes they belong with may still be here.
uninstall_docker() {
  local keep="$1" rc=0 id ids repo tag dig ref refs='' images
  command -v docker >/dev/null 2>&1 || return 0
  uninstall_containers || return 1
  # Kept data is the named volumes. redis's image declares an anonymous one (VOLUME /data) that
  # carries no project label: `rm -v` takes the containers' anonymous volumes and no named one,
  # or the reinstall makes a new one and orphans the old for good.
  if [ "$keep" = 1 ]; then { dc rm -s -f -v && dc down --remove-orphans; }; else dc down --remove-orphans -v; fi >/dev/null 2>&1 \
    || warn "docker compose down did not finish (a partial install?): removing by label instead"
  uninstall_containers || return 1
  # -v: their anonymous volumes (redis /data) too; never a named one.
  for id in $U_OURS; do docker rm -f -v "$id" >/dev/null || rc=1; done
  ids="$(docker network ls -q --filter "label=$UNINSTALL_LABEL")" || rc=1
  for id in $ids; do docker network rm "$id" >/dev/null || rc=1; done
  if [ "$keep" = 0 ]; then
    ids="$(docker volume ls -q --filter "label=$UNINSTALL_LABEL")" || rc=1
    for id in $ids; do docker volume rm "$id" >/dev/null || rc=1; done
    ids="$(docker volume ls -q --filter "label=$UNINSTALL_LABEL")" || rc=1
    [ -z "$ids" ] || { warn "volumes still here: ${ids//$'\n'/ }"; rc=1; }
  fi
  uninstall_containers || rc=1
  [ -z "$U_OURS$U_FOREIGN" ] || { warn "containers still here:$U_OURS$U_FOREIGN"; rc=1; }
  images="$(docker image ls --digests --format '{{.Repository}} {{.Tag}} {{.Digest}}')" || rc=1
  while read -r repo tag dig; do
    uninstall_varic_repo "$repo" || continue
    [ "$tag" = '<none>' ] || refs="$refs $repo:$tag"
    [ "$dig" = '<none>' ] || refs="$refs $repo@$dig"
  done <<<"$images"
  # postgres and redis may serve something else here: removed only when docker agrees, never forced.
  refs="$refs postgres:16 redis:7-alpine $(sed -nE 's/^ *image: *((postgres|redis)@sha256:[0-9a-f]{64}) *$/\1/p' docker-compose.prod.yml 2>/dev/null || true)"
  for ref in $refs; do
    docker image inspect "$ref" >/dev/null 2>&1 || continue
    docker image rm "$ref" >/dev/null 2>&1 || uninstall_left "image $ref, in use: docker image rm $ref"
  done
  return "$rc"
}

uninstall_isolation() {
  local rc=0
  if [ -f infra/scripts/selfhost/box_isolation.sh ]; then
    VARIC_ISOLATION_ROOT="$R" bash infra/scripts/selfhost/box_isolation.sh remove >/dev/null || rc=1
  fi
  uninstall_remove /usr/local/sbin/varic-box-isolation || rc=1
  uninstall_remove /etc/systemd/system/varic-box-isolation.service || rc=1
  return "$rc"
}

uninstall_tls() {  # keep, domain ('' = no certificate of ours to delete)
  local rc=0
  uninstall_remove /etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload || rc=1
  [ -n "$2" ] && [ -f "$R/etc/letsencrypt/renewal/$2.conf" ] || return "$rc"
  if [ "$1" = 1 ]; then
    U_KEPT_CERT="$2"
  elif command -v certbot >/dev/null 2>&1; then
    certbot delete --cert-name "$2" -n || rc=1
  fi
  return "$rc"
}

# A data directory outside /var/lib/varic is never removed. A command to remove it is printed
# only for a path that is plainly this server's own: not a system directory, not a migrated clone.
uninstall_data_dir_left() {
  local d="${1%/}"
  case "$d" in ''|/home|/root|/etc|/opt|/var|/usr|/srv) d='' ;; esac
  if [ -n "$d" ] && [ -z "$2" ]; then
    uninstall_left "$1, this server's data directory (VARIC_DATA_DIR): sudo rm -r $d"
  else
    uninstall_left "$1, this server's data directory (VARIC_DATA_DIR): kept, not ours to remove"
  fi
}

uninstall_server() {
  local keep=0 backup=1 yes=0 a domain trial data version migrated cert='' ts final='' failed=0 word vols='' kept_vols=''
  for a in "$@"; do
    case "$a" in
      --keep-data) keep=1 ;;
      --no-backup) backup=0 ;;
      --yes) yes=1 ;;
      *) die "unknown option: $a (uninstall takes --keep-data, --no-backup, --yes)" ;;
    esac
  done
  require_root
  U_LEFT='' U_KEPT_CERT=''
  [ -z "$R" ] || { [[ "$R" == /* ]] && [ "$R" != / ] && [ -d "$R" ]; } || die "VARIC_ROOT must be an absolute directory other than /"
  if command -v docker >/dev/null 2>&1; then
    docker info >/dev/null 2>&1 || die "docker is not answering: nothing removed. Start it (sudo systemctl start docker), then re-run."
  fi
  if ! uninstall_present; then
    echo "varic's server is not on this machine: nothing to remove"
    return 0
  fi
  uninstall_in_releases "$REPO_DIR" || die "run the installed one: sudo varic uninstall"
  # A partial install may have neither file; a hand-edited one may carry a CR.
  domain="$(env_get "$ENV_FILE" VARIC_DOMAIN | tr -d '[:space:]' || true)"
  trial="$(env_get "$ENV_FILE" VARIC_TRIAL | tr -d '[:space:]' || true)"
  trial="${trial:-0}"
  data="$(env_get "$ENV_FILE" VARIC_DATA_DIR | tr -d '\r' || true)"
  migrated="$(env_get "$ETC/migrated-from" OLD || true)"
  version="$(version_of .)"
  if [ -n "$data" ]; then
    case "$(readlink -f "$data" 2>/dev/null || echo "$data")/" in
      "$OPT"/*|"$(readlink -f "$OPT" 2>/dev/null || echo "$OPT")"/*)
        die "VARIC_DATA_DIR ($data) is inside /opt/varic, which uninstall deletes: move that data out and point VARIC_DATA_DIR at it first. Nothing removed." ;;
    esac
  fi
  if [ "$trial" != 1 ] && [ -n "$domain" ]; then
    if [[ "$domain" =~ $UNINSTALL_DOMAIN ]]; then
      cert="$domain"
    else
      warn "VARIC_DOMAIN '$domain' is not a valid domain: no certificate is deleted for it"
      uninstall_left "any certificate for '$domain': sudo certbot certificates, then sudo certbot delete --cert-name NAME"
    fi
  fi
  uninstall_containers || die "docker could not list varic's containers (above): nothing removed"
  [ -z "$U_FOREIGN" ] || die "another compose project named varic runs here, not from /opt/varic:$U_FOREIGN
  Remove or rename it first (docker ps -a --filter label=$UNINSTALL_LABEL). Nothing removed."
  if command -v docker >/dev/null 2>&1; then
    vols="$(docker volume ls -q)" || die "docker could not list its volumes (above): nothing removed"
  fi

  say "remove varic $version from this machine${domain:+ ($domain)}"
  [ "$backup" = 0 ] || echo "  first:   a backup to /root/varic-final-<UTC time>.tar.gz"
  [ ! -e "$R/etc/varic-host/host.env" ] || echo "  then:    the worker on this machine (varic-box uninstall$([ "$keep" = 0 ] || echo ' --keep-data'))"
  echo "  removes: its containers, network and images, /opt/varic, the daily backup timer, the worker"
  echo "           isolation guard, the certificate renew hook and the varic command"
  if [ "$keep" = 1 ]; then
    echo "  keeps:   the database and data volumes, /etc/varic and /var/lib/varic${cert:+ and the certificate for $cert}"
  else
    echo "  removes: the database and data volumes, /etc/varic (config, secrets), /var/lib/varic${cert:+, the certificate for $cert}"
    echo "           older backups in /var/lib/varic/backups are deleted: only the final one survives"
  fi
  if [ "$yes" = 0 ]; then
    [ -t 0 ] || die "not confirmed: re-run with --yes"
    word="${domain:-uninstall}"
    read -r -p "Type $word to remove varic from this machine: " a || a=''
    [ "$a" = "$word" ] || die "not confirmed: nothing was changed"
  fi

  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  if [ "$backup" = 1 ]; then
    if ! grep -qx varic_postgres_data <<<"$vols"; then
      say "no database to back up"
    elif [ ! -f "$ENV_FILE" ]; then
      say "no backup: the settings ($ENV_FILE) are already gone, so the database cannot be opened"
    else
      final="$R/root/varic-final-$ts.tar.gz"
      # Not in a condition: set -e has to hold inside, or a failed pg_dump makes an empty backup.
      set +e
      (
        set -e
        wait_db
        backup_now "$ts"
        [ -d "$R/root" ] || install -d -m 700 "$R/root"
        mv "$VARIC_BACKUP_DIR/$ts.tar.gz" "$final"
        chmod 600 "$final"
      )
      a=$?
      set -e
      [ "$a" = 0 ] || die "the backup failed (above), so nothing was removed. Get the database up (sudo varic start) and re-run, or re-run with --no-backup to go without one."
      say "backup: $final"
    fi
  fi

  if [ -e "$R/etc/varic-host/host.env" ]; then
    if [ -x "$R/usr/local/bin/varic-box" ]; then
      say "the worker on this machine"
      if [ "$keep" = 1 ]; then a=--keep-data; else a=''; fi
      # shellcheck disable=SC2086  # $a is one flag or none
      "$R/usr/local/bin/varic-box" uninstall $a || die "the worker did not uninstall (above): server untouched${final:+; backup at $final}"
    else
      uninstall_left "a worker (/etc/varic-host) without its varic-box command: see the worker docs to remove it by hand"
    fi
  fi

  say "stop and remove the server"
  uninstall_timer || { warn "the backup timer did not come off (above)"; failed=1; }
  if ! uninstall_docker "$keep"; then
    warn "docker did not finish removing the server (above)"
    failed=1
    # The volumes may still be here: their settings and data stay with them for the re-run.
    [ "$keep" = 1 ] || { warn "kept /etc/varic and /var/lib/varic, since the database volume may still be here"; keep=2; }
  fi
  uninstall_isolation || { warn "the worker isolation guard did not come off (above)"; failed=1; }
  uninstall_tls "$keep" "$cert" || { warn "the certificate did not all come off (above)"; failed=1; }
  cd /
  case "$keep" in
    1)
      [ -d "$ETC" ] || install -d -m 700 "$ETC"
      (umask 077 && printf 'version=%s\ndomain=%s\ntrial=%s\nat=%s\nbackup=%s\n' \
        "$version" "$domain" "$trial" "$ts" "$final" >"$ETC/kept-data") || failed=1 ;;
    0)
      uninstall_remove /etc/varic || failed=1
      uninstall_remove /var/lib/varic || failed=1 ;;
  esac
  systemctl daemon-reload || failed=1
  systemctl reset-failed varic-backup.service varic-box-isolation.service >/dev/null 2>&1 || true

  if [ "$failed" = 1 ]; then
    warn "not finished: /opt/varic and the varic command are kept; fix what failed (above), then re-run sudo varic uninstall to finish${final:+. Backup: $final}"
    exit 1
  fi
  [ ! -L "$R/opt/varic" ] || uninstall_left "the directory /opt/varic linked to: sudo rm -r $(readlink -f "$R/opt/varic")"
  uninstall_remove /opt/varic || die "could not remove /opt/varic: fix that, then sudo rm -r /opt/varic /usr/local/bin/varic"
  uninstall_remove /usr/local/bin/varic || die "could not remove /usr/local/bin/varic: sudo rm /usr/local/bin/varic"

  if command -v docker >/dev/null 2>&1; then
    uninstall_left "docker: sudo apt-get purge docker-ce docker-ce-cli containerd.io docker-compose-plugin"
    [ "$keep" = 0 ] || kept_vols="$(docker volume ls -q --filter "label=$UNINSTALL_LABEL" | tr '\n' ' ' || true)"
  fi
  command -v certbot >/dev/null 2>&1 && uninstall_left "certbot: sudo apt-get purge certbot"
  [ ! -e "$R/usr/local/bin/cosign" ] || uninstall_left "/usr/local/bin/cosign: sudo rm /usr/local/bin/cosign"
  [ ! -e "$R/swapfile" ] || uninstall_left "/swapfile: sudo swapoff /swapfile && sudo rm /swapfile, then delete its line in /etc/fstab"
  [ ! -e "$R/etc/apt/apt.conf.d/90varic-lock-wait" ] || [ -e "$R/etc/varic-host/host.env" ] \
    || uninstall_left "/etc/apt/apt.conf.d/90varic-lock-wait: sudo rm /etc/apt/apt.conf.d/90varic-lock-wait"
  [ ! -e "$R/var/www/certbot" ] || uninstall_left "/var/www/certbot: sudo rm -r /var/www/certbot"
  [ ! -e "$R/var/log/nginx" ] || uninstall_left "/var/log/nginx (old web logs; a host nginx may use it): sudo rm -r /var/log/nginx"
  # shellcheck disable=SC2153  # DATA is release.sh's
  [ "$keep" = 1 ] || [ -z "$data" ] || [ "$data" = "$DATA" ] || uninstall_data_dir_left "$data" "$migrated"
  [ -z "$migrated" ] || uninstall_left "the stack of the clone this server was migrated from (compose project $migrated): docker compose -p $migrated down -v"

  say "varic is off this machine"
  if [ -n "$final" ]; then
    echo "  Backup: $final — copy it off this machine. To restore it on a new server, see the docs: Backups, Restore onto a fresh server."
  fi
  if [ "$keep" = 1 ]; then
    echo "  Kept: the database and data volumes, /etc/varic and /var/lib/varic${U_KEPT_CERT:+, the certificate for $U_KEPT_CERT}. The same install brings them back:"
    if [ "$trial" = 1 ]; then
      echo "    curl -fsSL https://get.varic.ai | sudo sh -s -- --trial --ip $domain"
    else
      echo "    curl -fsSL https://get.varic.ai | sudo sh -s -- --domain $domain --email <your email>"
    fi
    echo "  To drop the kept data instead (gone for good):"
    [ -z "$kept_vols" ] || echo "    sudo docker volume rm ${kept_vols% }"
    echo "    sudo rm -r /etc/varic /var/lib/varic"
    [ -z "$U_KEPT_CERT" ] || echo "    sudo certbot delete --cert-name $U_KEPT_CERT   (until then certbot fails to renew it; harmless)"
  fi
  [ -z "$U_LEFT" ] || echo "  Left on this machine (not varic's alone), and how to remove each:$U_LEFT"
}
