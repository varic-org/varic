// Which backend a BUILD of the extension talks to.
//
// ONE SYMBOL PICKS A WHOLE ROW, never a loose URL per concern — the same rule, and the same
// reason, as apps/desktop/lib/environments.js: the failure being prevented is a MISMATCHED
// PAIR. This surface has two URLs that must agree (the API it calls and the app whose login
// page it opens), and a build that mints tokens against one environment while sending the
// human to sign in at another is broken in a way nobody would guess from the symptom — the
// login tab looks fine and the poll never succeeds.
//
// THE LANE IS A PROPERTY OF THE BUILD, not of the running extension. There is deliberately no
// runtime switcher: "which account database am I in" must not be a thing a designer can
// change by accident on a page they are marking up.
//
// NO HOSTNAME LIVES IN THIS FILE. The deployed rows come from the build environment
// (apps/desktop/.env — one file serves the desktop app and the extension, so the two can
// never disagree about where a lane lives):
//   VARIC_LANE_UAT_API_URL            the backend origin        (shared with the desktop app)
//   VARIC_LANE_UAT_APP_URL            where the login page is   (defaults to API_URL: one
//                                     origin serves the app and proxies /api/)
//   VARIC_LANE_PRODUCTION_API_URL / VARIC_LANE_PRODUCTION_APP_URL
// A lane whose API url is unset cannot be resolved: resolveEnvironment THROWS naming the
// variable, so a build with no backend fails at build time.

export const LANE_NAMES = ['local', 'uat', 'production']
// Customers see no environment chip on the production lane.
const LABELS = { local: 'LOCAL', uat: 'UAT', production: '' }

export function envKey(lane, suffix) {
  return `VARIC_LANE_${String(lane).toUpperCase()}_${suffix}`
}

function fromEnv(env, lane, suffix) {
  const v = env && env[envKey(lane, suffix)]
  return typeof v === 'string' && v.trim() ? v.trim().replace(/\/+$/, '') : null
}

// Developer machines are fixed: the docker-compose stack (backend 8001, browser app 5174).
// No fallback from a deployed lane to a remote host on purpose — silently reaching one
// with a local build is the bug this table exists to stop.
export function lanesFor(env = process.env) {
  const deployed = (lane) => {
    const apiUrl = fromEnv(env, lane, 'API_URL')
    return { apiUrl, appUrl: fromEnv(env, lane, 'APP_URL') || apiUrl, label: LABELS[lane] }
  }
  return {
    local: { apiUrl: 'http://localhost:8001', appUrl: 'http://localhost:5174', label: LABELS.local },
    uat: deployed('uat'),
    production: deployed('production'),
  }
}

export const LANES = lanesFor(process.env)

export const DEFAULT_DEV_LANE = 'local'

export function laneNames() {
  return LANE_NAMES.slice()
}

/**
 * The resolved row for `name`.
 *
 * THROWS on an unknown lane rather than falling back — a typo'd VARIC_ENV must fail the
 * build, not quietly produce an extension pointed somewhere nobody intended — and throws
 * on a lane whose host is not configured, naming the variable to set.
 */
export function resolveEnvironment(name, env = process.env) {
  const row = lanesFor(env)[name]
  if (!row) {
    throw new Error(
      `environments: unknown lane ${JSON.stringify(name)} — expected one of ${laneNames().join(', ')}`,
    )
  }
  if (!row.apiUrl) {
    throw new Error(
      `environments: lane ${JSON.stringify(name)} has no host — set ${envKey(name, 'API_URL')} ` +
        `(and ${envKey(name, 'APP_URL')} if the login page lives elsewhere) in apps/desktop/.env`,
    )
  }
  return { env: name, ...row }
}

/** Every origin a build must hold host permission for, derived from its row. */
export function originsFor(row) {
  return [...new Set([row.apiUrl, row.appUrl])].map((u) => `${new URL(u).origin}/*`)
}
