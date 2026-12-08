import { LANE_LABEL } from './lanes'

/**
 * WHICH VARIC SERVER THIS EXTENSION TALKS TO (R730).
 *
 * NO BUILD POINTS ANYWHERE. A fresh install has no server: the panel's first screen asks for
 * the address of the Varic server the designer uses, the way the desktop app's server
 * chooser works (`apps/desktop/lib/server.js`), so one store listing serves every team —
 * hosted or self-hosted — and no build can quietly send someone's marks to a server they
 * never named. An organisation may set the server through Chrome policy instead.
 *
 * WHAT KEEPS A RUNTIME CHOICE SAFE — the reason `environments.mjs` once refused to have one
 * ("which account database am I in must not be a thing a designer can change by accident"):
 *   - the choice is made only in the panel, behind a typed address and a version probe; no page
 *     can make it (`server-set` is panel-only);
 *   - choosing signs out and clears every unsent draft, so nothing from one server reaches
 *     another;
 *   - the panel header names the server at all times.
 *
 * NO CREDENTIAL HERE, so the panel may import this module; the worker does too. Content
 * scripts may NOT read it — `chrome.storage` is banned under src/content (eslint), which is
 * why the connect bridge no longer checks the app origin itself and the worker does.
 */

/** chrome.storage.local key holding `{ origin }` for the chosen server. */
export const SERVER_KEY = 'varic_server'
/** The Chrome-policy key an organisation sets (`managed_schema.json`). */
export const MANAGED_KEY = 'server'

/**
 * The extension API this build speaks. A server says which it serves on `GET /api/version/`
 * as `extension_contract`; a server that predates the field serves contract 1, the API every
 * extension up to and including this one was built against. Bump BOTH sides together on a
 * breaking change to the extension's endpoints (`core/release.py` EXTENSION_CONTRACT).
 */
export const EXTENSION_CONTRACT = 1

export interface ServerChoice {
  /** Where the API is. '' when no server is chosen (or the policy value is unusable). */
  apiBase: string
  /** Where the app's pages (login, connect, runs) are. Same origin for any chosen server. */
  appBase: string
  /** The bare origin of `appBase`: what a page posting a token must be on. */
  appOrigin: string
  /** Set by the organisation through Chrome policy: the panel offers no way to change it. */
  locked: boolean
  /** What the header says: the bare host of `appBase`; '' when no server is chosen. */
  label: string
}

/** Is this a development build, where a loopback server is allowed? */
export function allowsLoopback(): boolean {
  return LANE_LABEL !== ''
}

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]'])

/**
 * `https://host[:port]`, lowercased, default port dropped — or null when `raw` is not a
 * server address this extension will talk to. A bare host is read as https. Only https,
 * except loopback http in a development build (the desktop app's rule, R668). A path, query,
 * fragment or credentials are refused rather than dropped: someone who typed them meant
 * something this field cannot honour.
 */
export function canonicalOrigin(raw: string, { loopback = false } = {}): string | null {
  const text = (raw ?? '').trim().replace(/\/+$/, '')
  if (text === '' || /\s/.test(text)) return null
  let url: URL
  try {
    url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`)
  } catch {
    return null
  }
  if (url.username || url.password || url.search || url.hash) return null
  if (url.pathname !== '/' && url.pathname !== '') return null
  const local = LOOPBACK.has(url.hostname)
  if (url.protocol === 'https:') return url.origin
  if (url.protocol === 'http:' && local && loopback) return url.origin
  return null
}

function hostOf(origin: string): string {
  try {
    return new URL(origin).host
  } catch {
    return origin
  }
}

/** A fresh install: no server chosen yet. The panel shows only the screen that asks for one. */
export const NO_SERVER: ServerChoice = { apiBase: '', appBase: '', appOrigin: '', locked: false, label: '' }

/** Is there a server to talk to? False for a fresh install and for an unusable policy value. */
export function hasServer(server: ServerChoice): boolean {
  return server.apiBase !== ''
}

/** The row for `origin`. One origin serves the app and proxies /api/ — that is what a Varic server is. */
export function choiceFor(origin: string, locked = false): ServerChoice {
  return { apiBase: origin, appBase: origin, appOrigin: origin, locked, label: hostOf(origin) }
}

/** What the organisation set through Chrome policy, or null. Never throws. */
async function managedOrigin(): Promise<string | null> {
  try {
    const got = await chrome.storage.managed.get(MANAGED_KEY)
    const raw = got[MANAGED_KEY]
    return typeof raw === 'string' && raw.trim() !== '' ? raw : null
  } catch {
    return null // no policy, or a browser without managed storage
  }
}

/**
 * The server in use. Policy wins over the designer's choice; a policy value that is not a
 * usable address leaves the extension LOCKED to nothing it can reach rather than letting the
 * designer pick one — the desktop app's rule for a bad MDM value, and for the same
 * reason: an organisation that pinned its server must never find its marks on someone else's.
 */
export async function loadServer(): Promise<ServerChoice> {
  const managed = await managedOrigin()
  if (managed !== null) {
    const origin = canonicalOrigin(managed, { loopback: allowsLoopback() })
    if (origin === null) {
      return { ...NO_SERVER, locked: true, label: 'Server not valid' }
    }
    return choiceFor(origin, true)
  }
  let stored: unknown
  try {
    stored = (await chrome.storage.local.get(SERVER_KEY))[SERVER_KEY]
  } catch {
    stored = null
  }
  const raw = (stored as { origin?: unknown } | null)?.origin
  const origin = typeof raw === 'string' ? canonicalOrigin(raw, { loopback: allowsLoopback() }) : null
  return origin === null ? NO_SERVER : choiceFor(origin)
}

export type ProbeResult =
  | { ok: true; version: string }
  | { ok: false; reason: 'unreachable' | 'not_varic' | 'too_old'; version?: string }

/** At most this many bytes of `/api/version/` are read: it is a few fields. */
const PROBE_MAX_BYTES = 16 * 1024
const PROBE_TIMEOUT_MS = 8000

/**
 * Is `origin` a Varic server this extension can work with? `GET /api/version/` answers with
 * the release and, from contract 1 on, `extension_contract`. Unreachable, a 5xx or a refused
 * request is `unreachable`; an answer that does not name a version is `not_varic`; a server
 * serving an older extension contract than this build needs is `too_old`.
 */
export async function probeServer(origin: string, fetchFn: typeof fetch = fetch): Promise<ProbeResult> {
  let res: Response
  try {
    res = await fetchFn(`${origin}/api/version/`, {
      redirect: 'error',
      credentials: 'omit',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    })
  } catch {
    return { ok: false, reason: 'unreachable' }
  }
  if (res.status >= 500) return { ok: false, reason: 'unreachable' }
  let body: Record<string, unknown> = {}
  try {
    const text = res.ok ? await res.text() : ''
    if (text.length <= PROBE_MAX_BYTES) {
      const parsed: unknown = JSON.parse(text)
      if (parsed !== null && typeof parsed === 'object') body = parsed as Record<string, unknown>
    }
  } catch {
    /* not JSON — not a Varic server */
  }
  const version = typeof body.version === 'string' && /^[\w.+-]{1,40}$/.test(body.version) ? body.version : null
  if (version === null) return { ok: false, reason: 'not_varic' }
  const served = body.extension_contract
  const contract = served === undefined || served === null ? 1 : served
  if (!Number.isSafeInteger(contract) || (contract as number) < EXTENSION_CONTRACT) {
    return { ok: false, reason: 'too_old', version }
  }
  return { ok: true, version }
}

/** What the panel says for each refusal. */
export function probeMessage(result: Exclude<ProbeResult, { ok: true }>, host: string): string {
  switch (result.reason) {
    case 'unreachable':
      return `Couldn't reach ${host}. Check the address and that the server is running.`
    case 'not_varic':
      return `${host} answered, but it isn't a Varic server.`
    case 'too_old':
      return `${host} runs Varic ${result.version ?? '(unknown)'}, which is too old for this extension. Ask whoever runs it to update the server.`
  }
}

/** The host-permission pattern for one server. */
export function originPattern(origin: string): string {
  return `${origin}/*`
}
