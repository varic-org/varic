// Which backend a build talks to. ONE symbol picks a whole ROW, never a loose URL
// per concern: the failure this prevents is a MISMATCHED PAIR — e.g. a production
// app whose OTA feed points at staging, quietly installing the wrong bundle. That
// state is exactly what shipped before this file existed: cloud.py defaulted to one
// host while main.js hardcoded its OTA manifests to another.
//
// The lane is a property of the BUILD, not of the running app — baked by
// scripts/before-pack.js (the RESOLVED row, not just the name), read back by
// lib/buildconfig.js. The lane is the build's DEFAULT server. The server a running app
// uses changes only through a switch the user confirmed (a `connect` link, the chooser),
// or MDM — lib/server.js, the one module that decides — and never through an environment
// variable on a packaged build. "Which account database am I in" must not be a thing a
// user can change by accident, so the full origin is shown in the confirm and in the chip.
//
// NO HOSTNAME LIVES IN THIS FILE. The deployed rows are filled from the build
// environment — apps/desktop/.env, which release.sh and dev.sh load — and a lane
// whose variable is unset cannot be resolved: resolveEnvironment THROWS naming it,
// so a misconfigured build fails at build time, never at a customer.
//   VARIC_LANE_UAT_API_URL            the backend origin of the staging lane
//   VARIC_LANE_UAT_OTA_BASE           where that lane's desktop builds poll for updates
//   VARIC_LANE_PRODUCTION_OTA_BASE    where the public app polls for updates
//   VARIC_LANE_LOCAL_API_URL          OPTIONAL: the local front door's port (see below)
//
// PRODUCTION HAS NO SERVER. Varic is self-host only: the public app ships with apiUrl null
// and asks for the person's own server on first launch (lib/serverchoose.js `welcome`).
// No variable can give it one — there is none to read.
//
// otaBase is the ONLY OTA input; the three URLs below are DERIVED from it, so a
// half-updated pair cannot be expressed. A lane without otaBase never self-updates.

const LANE_NAMES = ['local', 'uat', 'production'];
// Customers see no environment chip on the production lane.
const LABELS = { local: 'LOCAL', uat: 'UAT', production: '' };

function envKey(lane, suffix) {
  return `VARIC_LANE_${String(lane).toUpperCase()}_${suffix}`;
}

function fromEnv(env, lane, suffix) {
  const v = env && env[envKey(lane, suffix)];
  return typeof v === 'string' && v.trim() ? v.trim().replace(/\/+$/, '') : null;
}

// The lane table for a given environment. `local` is this checkout's docker-compose
// stack, reached through its FRONT DOOR (compose `front`, infra/nginx/local.conf,
// VARIC_FRONT_PORT): the app and /api on one origin, as a deployed host serves them — so
// local work never reads or writes a deployed host's data or account table.
//
// The front door, NOT the backend port. Django there serves only /admin, /api and /ops,
// so the sign-in page (<origin>/login) 404s on it; and Connect GitHub can only return to
// the app's own origin, the one the window is locked to (lib/cloudview.js).
//
// There is no fallback from a deployed lane to any remote host on purpose — silently
// reaching one is the bug this table exists to stop, and VARIC_LANE_LOCAL_API_URL does
// not weaken that: it exists ONLY so two git worktrees can run their own stacks on
// different PORTS. Unset (the normal case) it is the default front door, 5175. Pointing
// it at a deployed host defeats the whole table — don't; use VARIC_ENV. `local` keeps
// otaBase null either way: dev never self-updates.
function lanesFor(env = process.env) {
  return {
    local: {
      apiUrl: fromEnv(env, 'local', 'API_URL') || 'http://localhost:5175',
      otaBase: null,
      label: LABELS.local,
    },
    uat: {
      apiUrl: fromEnv(env, 'uat', 'API_URL'),
      otaBase: fromEnv(env, 'uat', 'OTA_BASE'),
      label: LABELS.uat,
    },
    production: {
      apiUrl: null,
      otaBase: fromEnv(env, 'production', 'OTA_BASE'),
      label: LABELS.production,
    },
  };
}

// The table as data, read at load — release.sh derives the build lane from it. Code
// paths pass an explicit env to resolveEnvironment instead, so they stay testable.
const LANES = lanesFor(process.env);

const DEFAULT_DEV_LANE = 'local';

function laneNames() {
  return LANE_NAMES.slice();
}

// A resolved row with its OTA urls derived. Shared with buildconfig.js so a baked
// row and a freshly resolved row derive identically.
function withOtaUrls(name, row) {
  return {
    env: name,
    apiUrl: row.apiUrl,
    label: row.label,
    otaBase: row.otaBase,
    uiManifestUrl: row.otaBase ? `${row.otaBase}/ui-manifest.json` : null,
    shellManifestUrl: row.otaBase ? `${row.otaBase}/shell-manifest.json` : null,
    downloadPageUrl: row.otaBase ? `${row.otaBase}/` : null,
  };
}

// The resolved row for `name`. Throws on an unknown lane rather than falling back —
// a typo'd VARIC_ENV must fail the build, not quietly produce an app pointed
// somewhere nobody intended — on a uat lane whose host is not configured, and on a
// production lane with no feed (it has no server; its feed is all it is given).
function resolveEnvironment(name, env = process.env) {
  const row = lanesFor(env)[name];
  if (!row) {
    throw new Error(
      `environments: unknown lane ${JSON.stringify(name)} — expected one of ${laneNames().join(', ')}`
    );
  }
  if (name === 'production') {
    if (!row.otaBase) throw new Error(`environments: lane "production" has no feed — set ${envKey(name, 'OTA_BASE')} in apps/desktop/.env`);
  } else if (!row.apiUrl) {
    throw new Error(
      `environments: lane ${JSON.stringify(name)} has no host — set ${envKey(name, 'API_URL')} `
      + `(and ${envKey(name, 'OTA_BASE')} for self-updates) in apps/desktop/.env`
    );
  }
  return withOtaUrls(name, row);
}

// Each published lane is its OWN app, so "Varic UAT" and "Varic" install side by side: every
// name the OS keys an app on comes from here — the bundle id, the bundle name (`productName`),
// Electron's app name (`appName`: userData, the single-instance lock, the "<appName> Safe
// Storage" keychain item), the URL scheme, the artifact names and `tag`, the VARIC_TAG suffix
// the runner puts on its scratch paths and compose names (~/.varic/stream-worktrees<tag>,
// /tmp/varic-worktrees<tag>-<repo>/varic-worktree<tag>-<job>, …) so two apps' job 1 never meet.
// Production keeps the identity package.json names, so existing installs keep updating in place.
// A source run has no baked lane and keeps production's (scripts/before-pack.js `builderConfig`,
// main.js; the install pages: infra/scripts/render-distribution.sh).
const IDENTITY = {
  production: { appId: 'ai.varic.desktop', productName: 'varic', appName: 'varic-desktop', scheme: 'varic', artifact: 'varic', tag: '' },
  uat: { appId: 'ai.varic.desktop.uat', productName: 'Varic UAT', appName: 'Varic UAT', scheme: 'varic-uat', artifact: 'varic-uat', tag: '-uat' },
};

function identityFor(lane) {
  return IDENTITY[lane] || IDENTITY.production;
}

module.exports = {
  LANES, DEFAULT_DEV_LANE, laneNames, lanesFor, resolveEnvironment, withOtaUrls, envKey, identityFor, IDENTITY,
};
