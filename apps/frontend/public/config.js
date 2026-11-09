// Run-time config for the hosted web app. This default ships in every dist; the web image's
// nginx entrypoint (infra/nginx/entrypoint.d/40-varic-site.sh) rewrites it from its env at start.
window.__VARIC_CONFIG__ = { webOperator: false }
