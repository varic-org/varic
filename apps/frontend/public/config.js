// Run-time config for the hosted web app. This default ships in every dist; the web image's
// nginx entrypoint (infra/nginx/entrypoint.d/40-varic-site.sh) rewrites it from its env at start.
// Keys it may add: trial, desktopReleases, desktopScheme (the URL scheme of this server's desktop
// app; absent = `varic`, utils/openInApp.ts).
window.__VARIC_CONFIG__ = { webOperator: false }
