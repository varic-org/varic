# shellcheck shell=bash
# Write .env.prod ONCE from .env.prod.example: the domain filled in, every secret generated.
#
#   bash infra/scripts/selfhost/env.sh <example> <out> <domain>    # or source it and call write_env_prod
#   bash infra/scripts/selfhost/env.sh <example> <out> <ipv4> 1    # trial: http://<ipv4>, VARIC_TRIAL=1
#
# An existing <out> is never touched: it holds the key that decrypts every stored credential,
# and regenerating it would brick them all (R449). Tested by
# infra/scripts/tests/test_selfhost_env.py.

valid_domain() {
  [[ "$1" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]
}

valid_ipv4() {
  local IFS=. o
  # shellcheck disable=SC2206  # split on dots, on purpose
  local parts=($1)
  [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || return 1
  for o in "${parts[@]}"; do [ "$((10#$o))" -le 255 ] || return 1; done
}

write_env_prod() {
  local example="$1" out="$2" trial="${4:-0}" domain tmp scheme=https
  domain="$(printf '%s' "$3" | tr '[:upper:]' '[:lower:]')"
  if [ -e "$out" ]; then
    echo "kept existing $out (never regenerated)"
    return 0
  fi
  if [ "$trial" = 1 ]; then
    valid_ipv4 "$domain" || { echo "trial mode serves an IPv4 address, not: $3" >&2; return 1; }
    scheme=http
  else
    valid_domain "$domain" || { echo "not a hostname: $3" >&2; return 1; }
  fi
  tmp="$(mktemp "$out.XXXXXX")"
  chmod 600 "$tmp"
  # Hex for passwords: REDIS_PASSWORD must stay alphanumeric (it is spliced into a URL).
  # Fernet = urlsafe base64 of 32 random bytes.
  if ! awk -v d="$domain" -v scheme="$scheme" -v trial="$trial" \
      -v sk="$(openssl rand -hex 32)" \
      -v fk="$(openssl rand -base64 32 | tr '+/' '-_')" \
      -v pg="$(openssl rand -hex 24)" \
      -v rd="$(openssl rand -hex 24)" '
    BEGIN {
      v["VARIC_DOMAIN"] = d; v["DJANGO_SECRET_KEY"] = sk; v["CREDENTIAL_ENCRYPTION_KEY"] = fk
      v["POSTGRES_PASSWORD"] = pg; v["REDIS_PASSWORD"] = rd
      if (trial == 1) v["VARIC_TRIAL"] = 1
    }
    {
      k = substr($0, 1, index($0, "=") - 1)
      if (k in v) $0 = k "=" v[k]
      gsub(/https:\/\/__DOMAIN__/, scheme "://__DOMAIN__")
      gsub(/__DOMAIN__/, d)
      print
    }' "$example" >"$tmp"; then
    rm -f "$tmp"; return 1
  fi
  if grep -nE 'CHANGE_ME|__DOMAIN__' "$tmp" >&2; then
    rm -f "$tmp"
    echo "$example grew a placeholder this generator does not fill (above)" >&2
    return 1
  fi
  mv "$tmp" "$out"
  echo "wrote $out (0600) for $domain"
}

# Trial -> HTTPS in place (varic set-domain): every value item that is the trial IP becomes
# <domain>, every http://<ip>[/...] becomes https://<domain>[/...], VARIC_TRIAL is cleared.
# Whole comma-separated items only, so 1.2.3.4 never rewrites 1.2.3.45. Secrets kept (R449).
set_env_domain() {
  local file="$1" domain ip tmp
  domain="$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]')"
  valid_domain "$domain" || { echo "not a hostname: $2" >&2; return 1; }
  [ "$(sed -n 's/^VARIC_TRIAL=//p' "$file" | tail -n1)" = 1 ] || { echo "$file is not a trial install (VARIC_TRIAL is not 1)" >&2; return 1; }
  ip="$(sed -n 's/^VARIC_DOMAIN=//p' "$file" | tail -n1)"
  valid_ipv4 "$ip" || { echo "$file: VARIC_DOMAIN '$ip' is not the trial IPv4 address" >&2; return 1; }
  tmp="$(mktemp "$file.XXXXXX")"
  chmod 600 "$tmp"
  if ! awk -v ip="$ip" -v d="$domain" '
    /^#/ || index($0, "=") == 0 { print; next }
    {
      k = substr($0, 1, index($0, "=") - 1)
      if (k == "VARIC_TRIAL") { print k "="; next }
      n = split(substr($0, length(k) + 2), item, ",")
      out = ""
      for (i = 1; i <= n; i++) {
        it = item[i]
        if (it == ip) it = d
        else if (it == "http://" ip || index(it, "http://" ip "/") == 1) it = "https://" d substr(it, length("http://" ip) + 1)
        out = out (i > 1 ? "," : "") it
      }
      print k "=" out
    }' "$file" >"$tmp"; then
    rm -f "$tmp"; return 1
  fi
  mv "$tmp" "$file"
  echo "rewrote $file for https://$domain (secrets kept)"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -euo pipefail
  [ $# -eq 3 ] || [ $# -eq 4 ] || { echo "usage: env.sh <example> <out> <domain> [1 = trial]" >&2; exit 2; }
  write_env_prod "$@"
fi
