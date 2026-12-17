#!/bin/sh
# varic-service: a project's database, run INSIDE the setup sandbox.
#
#   varic-service up <postgres|redis|mysql> [--db NAME] [--user NAME] [--password PW]
#                                            [--version V] [--port N]
#   varic-service url <kind>     the connection URL `up` printed
#   varic-service stop <kind>
#
# The sandbox has a read-only root, no apt, no docker and no root. So the server comes from
# conda-forge through a static micromamba, is installed under HOME and runs as this user on
# 127.0.0.1. `up` is idempotent, and its LAST stdout line is the connection URL. Progress goes
# to stderr. `container.exec_path` writes this file into HOME/bin when the sandbox starts.
# Measured on node:22 with the cage's flags (2026-09-28): postgres ~15s and ~150 MB.
set -eu
umask 077

ROOT="${VARIC_SERVICES_DIR:-$HOME/.varic-services}"
BIN="${VARIC_SERVICES_BIN:-$HOME/bin}"
MM="$ROOT/bin/micromamba"
NSS="$ROOT/nss"

die() { echo "varic-service: $*" >&2; exit 1; }
say() { echo "varic-service: $*" >&2; }

usage() {
  echo 'usage: varic-service up <postgres|redis|mysql> [--db NAME] [--user NAME]' \
    '[--password PW] [--version V] [--port N] | url <kind> | stop <kind>' >&2
  exit 2
}

fetch() { # url dest
  if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"
  elif command -v wget >/dev/null 2>&1; then wget -q -O "$2" "$1"
  elif command -v node >/dev/null 2>&1; then
    node -e 'fetch(process.argv[1]).then(async r=>{if(!r.ok)process.exit(1);
      require("fs").writeFileSync(process.argv[2],Buffer.from(await r.arrayBuffer()))})
      .catch(()=>process.exit(1))' "$1" "$2"
  elif command -v python3 >/dev/null 2>&1; then # python:*-slim has nothing else
    python3 -c 'import shutil, sys, urllib.request as u
try:
    with u.urlopen(sys.argv[1], timeout=300) as r, open(sys.argv[2], "wb") as f:
        shutil.copyfileobj(r, f)
except Exception as e:
    sys.exit(f"varic-service: could not download {sys.argv[1]}: {e}")' "$1" "$2"
  else die "this image has no curl, wget, node or python3 to download with"
  fi
}

arch() {
  case "$(uname -m)" in
    x86_64|amd64) CONDA=linux-64 DEB=amd64 ;;
    aarch64|arm64) CONDA=linux-aarch64 DEB=arm64 ;;
    *) die "no build for this CPU ($(uname -m))" ;;
  esac
}

secret() { od -An -N12 -tx1 /dev/urandom | tr -d ' \n'; }

urlenc() {
  case "$1" in
    *[!A-Za-z0-9._~-]*) printf %s "$1" | od -An -tx1 -v | tr -d ' \n' | sed 's/\(..\)/%\1/g' ;;
    *) printf %s "$1" ;;
  esac
}

install_pkg() { # name conda-spec
  [ -f "$ROOT/$1/.varic-ok" ] && return 0
  arch
  if [ ! -x "$MM" ]; then
    mkdir -p "$ROOT/bin"
    say "downloading micromamba"
    fetch "https://github.com/mamba-org/micromamba-releases/releases/latest/download/micromamba-$CONDA" "$MM.part"
    chmod +x "$MM.part" && mv "$MM.part" "$MM"
  fi
  # The package cache sits on /tmp (noexec does not matter to a cache) and goes afterwards:
  # HOME is a size-capped tmpfs and the cache alone is the size of the install.
  # Not $TMPDIR: in the cage that is on the project's bind mount, and on a Mac's
  # case-insensitive disk ncurses' terminfo (`2621a` beside `2621A`) cannot be linked, so every
  # postgres install failed there (ttyu, 2026-12-16).
  cache="/tmp/varic-mamba"
  say "installing $2 from conda-forge"
  # Twice: a conda-forge download fails now and then and works on the next try (measured on
  # ttyu, 2026-12-16). `-q` printed nothing on failure, so "failed (above)" had nothing above
  # it: the install's own last lines are what the agent and the person read.
  log="$ROOT/$1-install.log"
  for try in 1 2; do
    rm -rf "$ROOT/$1"
    if MAMBA_ROOT_PREFIX="$cache" CONDA_PKGS_DIRS="$cache/pkgs" XDG_CACHE_HOME="$cache/xdg" \
        "$MM" create -y -p "$ROOT/$1" -c conda-forge --override-channels "$2" >"$log" 2>&1; then
      break
    fi
    [ "$try" = 2 ] || { say "installing $2 failed; trying once more"; continue; }
    rm -rf "$cache" "$ROOT/$1"
    die "installing $2 failed: $(tail -n 15 "$log")"
  done
  rm -f "$log"
  rm -rf "$cache" "$ROOT/$1/include"
  find "$ROOT/$1/lib" -name '*.a' -type f -exec rm -f {} + 2>/dev/null || true
  touch "$ROOT/$1/.varic-ok"
}

# postgres' initdb refuses a uid with no /etc/passwd entry -- which is the sandbox's uid under
# docker (`--user` is the box's service account) -- and /etc is read-only. nss_wrapper answers
# that lookup from a file under HOME. Debian's build, newest first until one loads here.
identity() {
  id -un >/dev/null 2>&1 && return 0
  if [ ! -f "$NSS/libnss_wrapper.so" ]; then
    command -v dpkg-deb >/dev/null 2>&1 \
      || die "uid $(id -u) has no name in this image and there is no dpkg-deb to add one"
    arch
    mkdir -p "$NSS"
    printf 'varic:x:%s:%s:varic:%s:/bin/sh\n' "$(id -u)" "$(id -g)" "$HOME" > "$NSS/passwd"
    printf 'varic:x:%s:\n' "$(id -g)" > "$NSS/group"
    pool=https://deb.debian.org/debian/pool/main/n/nss-wrapper/
    fetch "$pool" "$NSS/index.html"
    for d in $(grep -o "libnss-wrapper_[^\"]*_$DEB.deb" "$NSS/index.html" | sort -uV -r); do
      rm -rf "$NSS/x" && fetch "$pool$d" "$NSS/x.deb" || continue
      dpkg-deb -x "$NSS/x.deb" "$NSS/x"
      so=$(find "$NSS/x" -name 'libnss_wrapper.so*' -type f | head -n 1)
      if [ -n "$so" ] && LD_PRELOAD="$so" NSS_WRAPPER_PASSWD="$NSS/passwd" \
          NSS_WRAPPER_GROUP="$NSS/group" id -un >/dev/null 2>&1; then
        mv "$so" "$NSS/libnss_wrapper.so"
        break
      fi
    done
    rm -rf "$NSS/x" "$NSS/x.deb" "$NSS/index.html"
    [ -f "$NSS/libnss_wrapper.so" ] || die "no nss_wrapper build loads in this image"
  fi
  export LD_PRELOAD="$NSS/libnss_wrapper.so" NSS_WRAPPER_PASSWD="$NSS/passwd" \
    NSS_WRAPPER_GROUP="$NSS/group"
}

clients() { # name prog...: put the service's clients on every command's PATH
  name=$1; shift
  mkdir -p "$BIN"
  for c in "$@"; do
    [ -x "$ROOT/$name/bin/$c" ] || continue
    {
      echo '#!/bin/sh'
      echo "[ -f '$NSS/libnss_wrapper.so' ] && export LD_PRELOAD='$NSS/libnss_wrapper.so' NSS_WRAPPER_PASSWD='$NSS/passwd' NSS_WRAPPER_GROUP='$NSS/group'"
      echo "exec '$ROOT/$name/bin/$c' \"\$@\""
    } > "$BIN/$c"
    chmod +x "$BIN/$c"
  done
}

remember() { # kind url
  printf '%s\n' "$2" > "$ROOT/$1.url"
  say "$1 is running on 127.0.0.1; \`varic-service url $1\` prints this URL again"
  printf '%s\n' "$2"
}

pg_up() {
  [ "$(id -u)" != 0 ] || die "postgres refuses to run as root, and this sandbox runs as root"
  install_pkg postgres "postgresql${VERSION:+=$VERSION}"
  clients postgres psql pg_dump pg_restore pg_isready createdb dropdb
  P="$ROOT/postgres/bin" D="$ROOT/postgres-data"
  PORT=${PORT:-5432}
  U=${USER_:-postgres} DB=${DB:-postgres} PW=${PASSWORD:-}
  if [ ! -f "$D/PG_VERSION" ]; then
    if [ "$U" = postgres ] && [ -n "$PW" ]; then printf %s "$PW"; else secret; fi \
      > "$ROOT/postgres.password"
  fi
  SU=$(cat "$ROOT/postgres.password")
  if [ ! -f "$D/PG_VERSION" ]; then
    (identity && "$P/initdb" -D "$D" -U postgres -A scram-sha-256 \
      --pwfile="$ROOT/postgres.password" -E UTF8 --no-locale) >"$ROOT/postgres-init.log" 2>&1 \
      || { rm -rf "$D"; die "initdb failed: $(tail -n 5 "$ROOT/postgres-init.log")"; }
  fi
  if ! "$P/pg_ctl" -D "$D" status >/dev/null 2>&1; then
    "$P/pg_ctl" -D "$D" -l "$ROOT/postgres.log" -w -t 60 \
      -o "-c listen_addresses=localhost -p $PORT -k /tmp" start </dev/null >/dev/null 2>&1 \
      || die "postgres did not start: $(tail -n 20 "$ROOT/postgres.log")"
  fi
  if [ "$U" = postgres ]; then
    [ -z "$PW" ] || [ "$PW" = "$SU" ] || { psql_su -v pw="$PW" <<'SQL'
ALTER ROLE postgres PASSWORD :'pw';
SQL
      printf %s "$PW" > "$ROOT/postgres.password"; }
    PW=${PW:-$SU}
  else
    # The same user gets the same password on every `up`, so a URL already in .env stays true.
    f="$ROOT/postgres.$U.password"
    [ -n "$PW" ] || { [ -f "$f" ] && PW=$(cat "$f") || PW=$(secret); }
    printf %s "$PW" > "$f"
    psql_su -v u="$U" -v pw="$PW" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN CREATEDB', :'u')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'u') \gexec
SELECT format('ALTER ROLE %I PASSWORD %L', :'u', :'pw') \gexec
SQL
  fi
  psql_su -v u="$U" -v db="$DB" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'u')
  WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
SQL
  remember postgres "postgresql://$(urlenc "$U"):$(urlenc "$PW")@127.0.0.1:$PORT/$(urlenc "$DB")"
}

psql_su() {
  PGPASSWORD=$SU "$P/psql" -X -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -p "$PORT" -U postgres \
    -d postgres "$@" >/dev/null
}

redis_up() {
  install_pkg redis "redis-server${VERSION:+=$VERSION}"
  clients redis redis-cli
  P="$ROOT/redis/bin" PORT=${PORT:-6379}
  mkdir -p "$ROOT/redis-data"
  auth=""
  [ -z "${PASSWORD:-}" ] || auth=":$(urlenc "$PASSWORD")@"
  pid="$ROOT/redis.pid"
  if ! { [ -f "$pid" ] && kill -0 "$(cat "$pid")" 2>/dev/null; }; then
    set -- --port "$PORT" --bind 127.0.0.1 -::1 --daemonize yes --dir "$ROOT/redis-data" \
      --logfile "$ROOT/redis.log" --pidfile "$pid"
    [ -z "${PASSWORD:-}" ] || set -- "$@" --requirepass "$PASSWORD"
    "$P/redis-server" "$@" </dev/null >/dev/null 2>&1 \
      || die "redis did not start: $(tail -n 20 "$ROOT/redis.log")"
  fi
  remember redis "redis://${auth}127.0.0.1:$PORT"
}

mysql_up() {
  install_pkg mysql "mysql-server${VERSION:+=$VERSION}"
  P="$ROOT/mysql/bin" D="$ROOT/mysql-data" PORT=${PORT:-3306}
  U=${USER_:-app} DB=${DB:-app} PW=${PASSWORD:-}
  [ "$U" != root ] || die "use an application user, not root"
  [ -n "$PW" ] || { [ -f "$ROOT/mysql.password" ] && PW=$(cat "$ROOT/mysql.password") || PW=$(secret); }
  printf %s "$PW" > "$ROOT/mysql.password"
  # No client ships with mysql-server, so the database and user are made by the server itself:
  # --init-file runs on every start, and a changed one restarts it.
  cat > "$ROOT/mysql-init.sql.new" <<SQL
CREATE DATABASE IF NOT EXISTS \`$DB\`;
CREATE USER IF NOT EXISTS '$U'@'%' IDENTIFIED BY '$PW';
ALTER USER '$U'@'%' IDENTIFIED BY '$PW';
GRANT ALL ON *.* TO '$U'@'%';
SQL
  set -- --no-defaults --basedir="$ROOT/mysql" --datadir="$D" --innodb-redo-log-capacity=16M
  [ "$(id -u)" != 0 ] || set -- "$@" --user=root
  if [ ! -d "$D/mysql" ]; then
    "$P/mysqld" "$@" --initialize-insecure >"$ROOT/mysql-init.log" 2>&1 \
      || { rm -rf "$D"; die "mysql init failed: $(tail -n 5 "$ROOT/mysql-init.log")"; }
  fi
  pid="$ROOT/mysql.pid"
  running=$(cat "$pid" 2>/dev/null || true)
  if [ -n "$running" ] && kill -0 "$running" 2>/dev/null; then
    cmp -s "$ROOT/mysql-init.sql.new" "$ROOT/mysql-init.sql" && started=1 || {
      # Not `kill -0`: the sandbox's PID 1 is `sleep`, which never reaps, so a stopped
      # mysqld stays a zombie that `kill -0` still finds. It removes its pid file on exit.
      kill "$running"
      n=0
      while [ -f "$pid" ] && [ $n -lt 60 ]; do sleep 1; n=$((n + 1)); done
    }
  fi
  mv "$ROOT/mysql-init.sql.new" "$ROOT/mysql-init.sql"
  if [ -z "${started:-}" ]; then
    "$P/mysqld" "$@" --bind-address=127.0.0.1 --port="$PORT" --socket="$ROOT/mysql.sock" \
      --mysqlx=OFF --pid-file="$pid" --log-error="$ROOT/mysql.log" \
      --init-file="$ROOT/mysql-init.sql" --daemonize </dev/null >/dev/null 2>&1 \
      || die "mysql did not start: $(tail -n 20 "$ROOT/mysql.log")"
  fi
  remember mysql "mysql://$(urlenc "$U"):$(urlenc "$PW")@127.0.0.1:$PORT/$(urlenc "$DB")"
}

stop() {
  case "$1" in
    postgres) "$ROOT/postgres/bin/pg_ctl" -D "$ROOT/postgres-data" stop -m fast >&2 ;;
    redis|mysql) kill "$(cat "$ROOT/$1.pid")" ;;
    *) usage ;;
  esac
  rm -f "$ROOT/$1.url"
}

[ $# -ge 2 ] || usage
CMD=$1 KIND=$2
shift 2
DB="" USER_="" PASSWORD="" VERSION="" PORT=""
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case "$1" in
    --db) DB=$2 ;;
    --user) USER_=$2 ;;
    --password) PASSWORD=$2 ;;
    --version) VERSION=$2 ;;
    --port) PORT=$2 ;;
    *) usage ;;
  esac
  shift 2
done
for v in "$DB" "$USER_"; do
  case "$v" in *[!A-Za-z0-9_-]*) die "names are letters, digits, _ and -: '$v'" ;; esac
done
case "$PASSWORD" in *[\'\\\"\`\$\ ]*) die "pick a password without quotes, backslashes, \$ or spaces" ;; esac
case "$PORT" in *[!0-9]*) die "--port is a number" ;; esac
case "$VERSION" in *[!0-9.]*) die "--version is a number such as 16" ;; esac
mkdir -p "$ROOT"

case "$CMD:$KIND" in
  up:postgres|up:postgresql|up:pg) pg_up ;;
  up:redis) redis_up ;;
  up:mysql) mysql_up ;;
  url:postgres|url:redis|url:mysql)
    [ -f "$ROOT/$KIND.url" ] || die "$KIND is not started: varic-service up $KIND"
    cat "$ROOT/$KIND.url" ;;
  stop:*) stop "$KIND" ;;
  up:*|url:*) die "no '$KIND' here: postgres, redis or mysql" ;;
  *) usage ;;
esac
