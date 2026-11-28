# shellcheck shell=bash
# Let's Encrypt via distro certbot + its timer + webroot — the shape the production server already runs
# (docs/RUNNER_SETUP.md "TLS certificates"). nginx serves /.well-known from /var/www/certbot on
# :80 before any cert exists, so issuing never stops it. Sourced by infra/selfhost/varic; uses lib.sh.

HOOK=/etc/letsencrypt/renewal-hooks/deploy/varic-nginx-reload

ensure_cert() {
  local domain="$1" email="$2"
  if [ -f "/etc/letsencrypt/live/$domain/fullchain.pem" ]; then
    say "TLS: certificate for $domain already present"
  else
    say "TLS: issuing a certificate for $domain"
    certbot certonly --webroot -w /var/www/certbot -d "$domain" -m "$email" --agree-tos -n
  fi
  systemctl enable --now certbot.timer
}

# Reload through compose from the release (VARIC_HOOK_DIR = /opt/varic/current), never a container name (names change with the dir),
# and always with --env-file: without it compose refuses to interpolate, the hook fails, and
# the renewed cert is never picked up (the 2026-09 expiry).
install_renew_hook() {
  mkdir -p "$(dirname "$HOOK")"
  cat >"$HOOK" <<EOF
#!/bin/bash
cd $(printf '%q' "${VARIC_HOOK_DIR:-$REPO_DIR}") && exec docker compose --env-file .env.prod -f docker-compose.prod.yml exec -T nginx nginx -s reload
EOF
  chmod 755 "$HOOK"
}
