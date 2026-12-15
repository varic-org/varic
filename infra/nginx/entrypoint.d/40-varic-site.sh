#!/bin/sh
# Renders nginx's site config at container start (baked into /docker-entrypoint.d/ by
# Dockerfile.web; the stock entrypoint runs it for any command starting with `nginx`, so
# `compose run nginx nginx -t` validates exactly what `up` would serve). R450: one template
# serves varic.ai and every self-hosted server, differing only by .env.prod values.
#
#   conf.d/default.conf  ← site-trial.conf.template (the app over plain HTTP) when VARIC_TRIAL=1,
#                          else site.conf.template (HTTPS) when the cert for $VARIC_DOMAIN exists,
#                          else site-http.conf.template (:80, ACME + "TLS pending")
#   conf.d/extra-*.conf  ← every *.conf in the extras dir (VARIC_NGINX_EXTRAS; varic.ai's own
#                          blocks), SKIPPED with a warning when a certificate it names is
#                          missing, so one absent cert never takes the main site down. Keep a
#                          domain's :80 block in its own file so ACME still reaches it.
#   html/config.js       ← the SPA's run-time config from VARIC_WEB_OPERATOR (+ `trial: true`
#                          under VARIC_TRIAL=1: the app's not-secure banner; + `desktopReleases`,
#                          the feed /download links the desktop app from; + `desktopScheme`, the
#                          URL scheme its pages open the desktop app with), so one web image
#                          serves both (apps/frontend/public/config.js is the default the dev
#                          server and the desktop app serve).
#
# Runs on start only: a cert that appears later needs `restart nginx`, not `nginx -s reload`.
# RENDER_ROOT prefixes every path, for the hermetic test (infra/scripts/tests/test_nginx_render.py).
set -eu

R="${RENDER_ROOT:-}"
TEMPLATES="$R/etc/nginx/site-templates"
EXTRAS="$R/etc/nginx/extras.d"
OUT="$R/etc/nginx/conf.d"
HTML="$R/usr/share/nginx/html"

fail() { echo "40-varic-site: $*" >&2; exit 1; }

d="${VARIC_DOMAIN:-}"
[ -n "$d" ] || fail "VARIC_DOMAIN is empty: set it in .env.prod (the hostname this server answers on)"
case "$d" in *[!a-z0-9.-]*) fail "VARIC_DOMAIN '$d' is not a lowercase hostname" ;; esac

if [ "${VARIC_TRIAL:-}" = 1 ]; then
  tpl=site-trial.conf.template
  echo "40-varic-site: TRIAL MODE: serving the app over plain HTTP on $d (NOT SECURE)" >&2
elif [ -f "$R/etc/letsencrypt/live/$d/fullchain.pem" ]; then
  tpl=site.conf.template
else
  tpl=site-http.conf.template
  echo "40-varic-site: no certificate for $d yet: serving HTTP only (ACME + TLS pending)" >&2
fi
# The literal token only (the validated hostname holds no sed metacharacter): nginx's own
# $host, $uri, ... must survive, which is why this is not a plain envsubst.
sed "s/\${VARIC_DOMAIN}/$d/g" "$TEMPLATES/$tpl" >"$OUT/default.conf"
echo "40-varic-site: rendered $tpl for $d"

rm -f "$OUT"/extra-*.conf
for f in "$EXTRAS"/*.conf; do
  [ -f "$f" ] || continue
  missing=''
  # shellcheck disable=SC2013  # one path per word: cert paths hold no spaces
  for c in $(sed -n 's/^[[:space:]]*ssl_certificate\(_key\)\{0,1\}[[:space:]]\{1,\}\([^;[:space:]]*\);.*/\2/p' "$f"); do
    [ -f "$R$c" ] || missing="$missing $c"
  done
  if [ -n "$missing" ]; then
    echo "40-varic-site: WARNING skipped $(basename "$f"): missing$missing" >&2
    continue
  fi
  cp "$f" "$OUT/extra-$(basename "$f")"
  echo "40-varic-site: extra $(basename "$f")"
done

case "${VARIC_WEB_OPERATOR:-}" in 1) op=true ;; *) op=false ;; esac
cfg="webOperator: $op"
if [ "${VARIC_TRIAL:-}" = 1 ]; then
  cfg="$cfg, trial: true"
  echo "40-varic-site: config.js trial=true"
fi
# Where /download links the desktop app: Varic's release feed. The image bakes it
# (VARIC_DESKTOP_RELEASES_DEFAULT, Dockerfile.web); VARIC_DESKTOP_RELEASES_URL overrides it.
# https only, and a plain URL: it lands inside a JS string.
rel="${VARIC_DESKTOP_RELEASES_URL:-${VARIC_DESKTOP_RELEASES_DEFAULT:-}}"
if [ -n "$rel" ]; then
  if printf '%s' "$rel" | grep -Eq '^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$'; then
    cfg="$cfg, desktopReleases: \"${rel%/}\""
    echo "40-varic-site: config.js desktopReleases=${rel%/}"
  else
    echo "40-varic-site: WARNING ignored desktop releases URL '$rel': not a plain https URL" >&2
  fi
fi
# The URL scheme this server's pages open its desktop app with: `varic-uat` on uat.varic.ai, whose
# app (Varic UAT) installs beside Varic. Unset = no key, and the page uses `varic`. Only a Varic
# app's shape: it lands inside a JS string and is fired as a link.
scheme="${VARIC_DESKTOP_SCHEME:-}"
case "$scheme" in
  '') ;;
  *[!a-z0-9-]* | *- | *--*) echo "40-varic-site: WARNING ignored desktop scheme '$scheme': not varic or varic-<name>" >&2 ;;
  varic | varic-*)
    cfg="$cfg, desktopScheme: \"$scheme\""
    echo "40-varic-site: config.js desktopScheme=$scheme" ;;
  *) echo "40-varic-site: WARNING ignored desktop scheme '$scheme': not varic or varic-<name>" >&2 ;;
esac
printf 'window.__VARIC_CONFIG__ = { %s }\n' "$cfg" >"$HTML/config.js"
echo "40-varic-site: config.js webOperator=$op"
