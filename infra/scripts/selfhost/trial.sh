# shellcheck shell=bash
# Trial mode: `install.sh --trial` serves varic over plain HTTP on the server's IP (no
# domain, no certificate, NOT secure), and `varic set-domain` turns that install into the
# normal HTTPS one in place, data kept. Sourced by infra/selfhost/varic; uses lib.sh, env.sh,
# preflight.sh, tls.sh and backup.sh.

# The address a browser elsewhere reaches this host on: what the internet sees first, then the
# host's own idea of it (a private address on a LAN or behind NAT, where --ip says better).
public_ip() {
  local ip u
  for u in https://api.ipify.org https://ifconfig.me/ip; do
    ip="$(curl -fsS4 --max-time 10 "$u" 2>/dev/null | tr -d '[:space:]' || true)"
    valid_ipv4 "$ip" && { echo "$ip"; return 0; }
  done
  ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  valid_ipv4 "$ip" && { echo "$ip"; return 0; }
  ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n1 || true)"
  valid_ipv4 "$ip" && { echo "$ip"; return 0; }
  return 1
}

# No real inbox exists for a trial: sign-in only needs an `@`, and .invalid can never be a
# real address (RFC 2606), so nobody else's mailbox is named.
trial_admin_email() { echo "admin@${1//./-}.invalid"; }

trial_notice() {
  warn "TRIAL MODE: this server is NOT SECURE. It serves plain HTTP on $1, so passwords,
  sessions and API keys cross the network unencrypted. Not for real data or real keys.
  The desktop app refuses http:// servers: use a browser.
  Add a domain (all data kept): sudo varic set-domain --domain D --email E"
}

# Trial → HTTPS, in place. The certificate comes FIRST, while the trial still serves (its vhost
# answers ACME for any name), so a failed issue changes nothing and a re-run is safe.
set_domain() {
  local domain='' email='' skip_dns=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --domain) domain="${2:?--domain needs a value}"; shift 2 ;;
      --email) email="${2:?--email needs a value}"; shift 2 ;;
      --skip-dns-check) skip_dns=1; shift ;;
      *) die "set-domain: unknown argument $1" ;;
    esac
  done
  [ -n "$domain" ] && [ -n "$email" ] || die "usage: $0 set-domain --domain D --email E [--skip-dns-check]"
  domain="$(printf '%s' "$domain" | tr '[:upper:]' '[:lower:]')"
  [[ "$email" == *@* ]] || die "not an email address: $email"
  valid_domain "$domain" || die "not a hostname: $domain"
  require_root
  [ -f .env.prod ] || die "no .env.prod here: run $0 setup --trial first"
  if [ "$(env_get .env.prod VARIC_TRIAL)" != 1 ]; then
    die "set-domain turns a trial (HTTP) install into an HTTPS one; this install already serves https://$(env_get .env.prod VARIC_DOMAIN). If set-domain stopped part-way, finish with: sudo varic start. To change an HTTPS install's domain, edit its env file ($(readlink -f .env.prod)) by hand."
  fi
  local ip; ip="$(env_get .env.prod VARIC_DOMAIN)"

  check_dns "$domain" "$skip_dns"
  mkdir -p /var/www/certbot
  ensure_cert "$domain" "$email"
  install_renew_hook
  ( backup_now )
  say ".env.prod: http://$ip → https://$domain"
  # The file itself: an installed release's .env.prod is a link to /etc/varic/varic.env.
  set_env_domain "$(readlink -f .env.prod)" "$domain"
  say "recreate with the new .env.prod"
  dc up -d
  say "restart nginx (serves HTTPS now)"
  dc restart nginx
  health "$domain"
  workers_check
  box_script_check "$domain"

  cat <<EOF

  varic now serves https://$domain; http://$ip no longer serves the app.
  Everyone signs in again there. Every worker installed against http://$ip must be reinstalled:
  project Settings → Worker → Reinstall, then run the command on that worker.
  The desktop app can connect now: it needs HTTPS.
EOF
}
