import { DEFAULT_API_BASE } from '../lanes'
import { authorize } from './auth'
import { checkPacketSize } from '../packet/packetSize'
import type { EvidencePacket } from '../types/packet'
import type { AssetUploadResult, BranchesResult, BuildStatusResult, SiteResult } from '../types/messages'
import type { PacketWarning, SubmitResult } from '../types/messages'

/**
 * Overridden per-install for local-plane (desktop orchestrator) use.
 *
 * manifest.json's `host_permissions` is narrowed to exactly this origin, so pointing a build
 * at anything else needs a matching host permission added there — most likely an OPTIONAL
 * one the human grants, rather than re-widening the manifest to all of http and https for a
 * single localhost port. The wide grant was the default and bought nothing: content-script
 * injection comes from `content_scripts.matches`, not from host_permissions, and this is the
 * extension's only cross-origin fetch.
 *
 * RESOLVED IN src/lanes.ts and re-exported here under the name every caller already uses —
 * the panel needs the app half of the same pair and may not import from this directory.
 */
export { DEFAULT_API_BASE }

import { trace } from '../trace'

// Last status seen per build, so the timer-driven poll traces transitions, not ticks.
const _lastPolled: Record<string, string | undefined> = {}

const SUBMIT_PATH = '/api/devtools/extension/builds/'
const SITE_PATH = '/api/devtools/extension/site/'
const BRANCHES_PATH = '/api/devtools/extension/branches/'

export const assetPath = (buildId: string, assetId: string) =>
  `${SUBMIT_PATH}${encodeURIComponent(buildId)}/assets/${encodeURIComponent(assetId)}/`

/**
 * Submit a packet. The packet's `idempotency_key` was minted once, when Build was pressed —
 * this function must never touch it, or a retry stops being a retry and becomes a second
 * paid agent run.
 */
/**
 * The server's own sentence for a refusal, or ''.
 *
 * EVERY 4xx ON THESE ROUTES CARRIES ONE, written for a human: "This capture covers 11
 * pages; the limit is 10 — split the marks and press Build more than once", "This image is
 * 2400000 bytes; the cap is 2097152. Crop a smaller region". All of it used to be thrown
 * away and replaced with the string `http_400`, which tells a designer nothing and tells a
 * support thread less. Reading it is the whole fix.
 *
 * Tolerant on purpose: a 502 from a proxy is HTML, and a body we cannot parse must not turn
 * a clean failure into an exception. The status code is still reported either way.
 */
export async function serverReason(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown }
    return typeof body.detail === 'string' ? body.detail : ''
  } catch {
    return ''
  }
}

export async function submitPacket(
  packet: EvidencePacket,
  apiBase: string = DEFAULT_API_BASE,
): Promise<SubmitResult> {
  const headers = await authorize({
    'Content-Type': 'application/json',
    'Idempotency-Key': packet.idempotency_key,
  })
  if (headers === null) {
    return {
      ok: false,
      error: 'not_signed_in',
      detail: 'Sign in to Varic first. Your marks are still here.',
      retryable: false,
    }
  }

  const body = JSON.stringify(packet)
  // CHECKED HERE TOO, not only in the page. The content script checks so the designer is
  // told before anything is sent; this catches a caller that did not, because a 1 MiB body
  // rejected server-side is a round trip and a worse message for the same outcome.
  const size = checkPacketSize(body)
  if (!size.ok) {
    return { ok: false, error: 'packet_too_large', detail: size.reason, retryable: false }
  }

  trace('00', 'panel.submit', {
    build: (packet as { build_id?: string }).build_id,
    entries: ((packet as { entries?: unknown[] }).entries || []).length,
    origin: ((packet as { site?: { origin?: string } }).site || {}).origin,
    bytes: body.length,
    to: `${apiBase}${SUBMIT_PATH}`,
  })
  let res: Response
  try {
    res = await fetch(`${apiBase}${SUBMIT_PATH}`, { method: 'POST', headers, body })
  } catch {
    return {
      ok: false,
      error: 'network_unreachable',
      detail: 'Could not reach Varic. Your marks are still here — press Build again.',
      retryable: true,
    }
  }

  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      // The server wrote a sentence for this. Falling back to a generic one only when it
      // did not — never instead of it.
      detail:
        (await serverReason(res)) ||
        (res.status >= 500
          ? 'Varic had a problem on its side. Your marks are still here — press Build again.'
          : 'Varic refused this capture and gave no reason. Please report this.'),
      // 5xx and 429 are worth retrying under the same idempotency key; a 4xx is our bug.
      retryable: res.status >= 500 || res.status === 429,
    }
  }

  const parsed = (await res.json()) as { build_id?: string; warnings?: PacketWarning[] }
  trace('01r', 'panel.accepted', {
    build: parsed.build_id,
    http: res.status,
    warnings: (parsed.warnings || []).map((w) => (w as { code?: string }).code).join(',') || 'none',
  })
  return {
    ok: true,
    build_id: parsed.build_id ?? packet.build_id,
    warnings: Array.isArray(parsed.warnings) ? parsed.warnings : [],
  }
}


/**
 * Upload one crop's pixels and get back the name the STORE gave them.
 *
 * BEFORE the submit, not after, and that ordering is the whole point. The client used to
 * mint an id, declare it in the packet, submit, and only then send the bytes — so dispatch
 * could hand the build to an agent while the pixels were still in flight, and every reader
 * treats an unarrived asset as ABSENT. The mark reached the agent with no picture and it
 * read as the agent ignoring a screenshot.
 *
 * Now the server names what it actually holds, and a name in a packet is proof the bytes
 * are there. Nothing to reconcile, nothing to retry after the fact, no `pending_upload`.
 *
 * RAW BYTES, not multipart and not base64 in the body: base64 inflates ~33%, and inflating
 * the payload is the exact thing the out-of-band shape exists to avoid. The metadata rides
 * as query params so the body stays pure image.
 */
export async function createAsset(
  bytes: Uint8Array,
  meta: { role: string; w: number; h: number; sha256: string },
  apiBase: string = DEFAULT_API_BASE,
): Promise<AssetUploadResult> {
  const headers = await authorize({ 'Content-Type': 'application/octet-stream' })
  if (headers === null) {
    return {
      ok: false,
      error: 'not_signed_in',
      detail: 'Sign in to Varic to upload the screenshots.',
      retryable: false,
    }
  }
  const query = new URLSearchParams({
    role: meta.role,
    w: String(meta.w),
    h: String(meta.h),
    sha256: meta.sha256,
  })
  let res: Response
  try {
    res = await fetch(`${apiBase}/api/devtools/extension/assets/?${query}`, {
      method: 'POST',
      headers,
      body: bytes as unknown as BodyInit,
    })
  } catch {
    return {
      ok: false,
      error: 'network_unreachable',
      detail: 'Could not reach Varic to upload this screenshot.',
      retryable: true,
    }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || 'Varic refused this screenshot.',
      // 5xx and 429 are worth retrying; a 4xx is a fact about these bytes.
      retryable: res.status >= 500 || res.status === 429,
    }
  }
  const body = (await res.json()) as { asset_id?: string; bytes?: number; verified?: boolean }
  trace('00b', 'panel.asset', {
    asset: body.asset_id,
    bytes: body.bytes,
    verified: body.verified,
  })
  return { ok: true, asset_id: body.asset_id ?? '', bytes: body.bytes ?? 0 }
}

/**
 * Where one build got to. The `poll` URL the 202 promised, asked on the panel's behalf.
 *
 * READ-ONLY AND CHEAP, and it is called on a timer while the panel is open, so every failure
 * mode here has to be quiet: a 404 (the build belongs to another project, or was deleted), a
 * dead network, a token that expired. None of them is worth a red line over the designer's
 * list — the row simply keeps the status it had. The caller decides what to say.
 */
export async function fetchBuildStatus(
  buildId: string,
  apiBase: string = DEFAULT_API_BASE,
): Promise<BuildStatusResult> {
  const headers = await authorize({})
  if (headers === null) {
    return { ok: false, error: 'not_signed_in', detail: 'Sign in to Varic to follow this build.' }
  }
  let res: Response
  try {
    res = await fetch(`${apiBase}${SUBMIT_PATH}${encodeURIComponent(buildId)}/`, { headers })
  } catch {
    return { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || `Varic could not answer for this build (${res.status}).`,
    }
  }
  const body = (await res.json()) as {
    status?: string
    failure_reason?: string
    project_id?: number
    run_id?: number
    changed?: number
    asked?: number
    skipped?: number
    pr_url?: string
    marks?: unknown
    local?: unknown
  }
  // A POLL fires on a timer, so this traces only when the STATUS MOVED — a per-tick line
  // would bury the eight hops it sits between.
  if (body.status !== _lastPolled[buildId]) {
    _lastPolled[buildId] = body.status
    trace('09', 'panel.poll', {
      build: buildId, status: body.status, run: body.run_id,
      changed: body.changed, asked: body.asked, pr: body.pr_url,
      reason: body.failure_reason,
    })
  }
  const num = (value: unknown) => (typeof value === 'number' ? { v: value } : null)
  // The per-mark ledger, field by field, exactly as tolerantly as everything above: a row
  // that is not an object is dropped, a field that is not a string becomes ''. Forwarded
  // only when the server sent an ARRAY — an old backend sends nothing, and "not sent" must
  // stay distinguishable from "sent empty" all the way to the panel.
  const markRows = !Array.isArray(body.marks)
    ? null
    : body.marks.flatMap((raw) => {
        if (typeof raw !== 'object' || raw === null) return []
        const r = raw as Record<string, unknown>
        const str = (v: unknown) => (typeof v === 'string' ? v : '')
        return [{
          key: str(r.key),
          mode: str(r.mode),
          label: str(r.label),
          outcome: str(r.outcome),
          reason: str(r.reason),
          commit: str(r.commit),
        }]
      })
  return {
    ok: true,
    build_id: buildId,
    status: typeof body.status === 'string' ? body.status : '',
    failure_reason: typeof body.failure_reason === 'string' ? body.failure_reason : '',
    // FORWARDED ONLY WHEN REAL. A backend that predates §3.2(b) sends neither, and a link
    // built from `undefined` would land on a Workflows tab for project NaN. The same rule
    // covers the tallies: a missing count is "not known", never zero — and zero changes is
    // a claim the panel puts in front of a designer.
    ...(typeof body.project_id === 'number' ? { project_id: body.project_id } : {}),
    ...(typeof body.run_id === 'number' ? { run_id: body.run_id } : {}),
    ...(num(body.changed) ? { changed: body.changed } : {}),
    ...(num(body.asked) ? { asked: body.asked } : {}),
    ...(num(body.skipped) ? { skipped: body.skipped } : {}),
    ...(typeof body.pr_url === 'string' && body.pr_url !== '' ? { pr_url: body.pr_url } : {}),
    ...(markRows !== null ? { marks: markRows } : {}),
    // Which plane the project runs on — boolean or not sent at all, so an older
    // backend stays distinguishable from "cloud" (see the type's comment).
    ...(typeof body.local === 'boolean' ? { local: body.local } : {}),
  }
}

/**
 * Which project this origin builds into, or a typed refusal.
 *
 * THE ORIGIN IS A REAL ORIGIN — `https://acme.com`, scheme included. The panel's other
 * spelling of "where am I" is `route` (`acme.com/pricing`), and sending that instead is the
 * quiet failure this comment exists to name: the backend's normalizer bails when there is no
 * scheme and hands the string straight back, so it matches no claimed origin and every
 * correctly-connected site reports as unconnected. Nothing errors; the answer is just wrong.
 *
 * Signed out is a VALUE, never a throw: the panel asks on every repaint, including the
 * repaints that happen before anyone has signed in.
 */
export async function fetchSite(
  origin: string,
  apiBase: string = DEFAULT_API_BASE,
): Promise<SiteResult> {
  const headers = await authorize({})
  if (headers === null) {
    return { ok: false, error: 'not_signed_in', detail: 'Sign in to Varic to check this site.' }
  }
  let res: Response
  try {
    res = await fetch(`${apiBase}${SITE_PATH}?origin=${encodeURIComponent(origin)}`, { headers })
  } catch {
    return { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || `Varic could not check this site (${res.status}).`,
    }
  }
  const body = (await res.json()) as {
    project_id?: number
    project_name?: string
    github_repo?: string
    default_branch?: string
  }
  return {
    ok: true,
    project_id: typeof body.project_id === 'number' ? body.project_id : 0,
    project_name: typeof body.project_name === 'string' ? body.project_name : '',
    github_repo: typeof body.github_repo === 'string' ? body.github_repo : '',
    default_branch: typeof body.default_branch === 'string' ? body.default_branch : '',
  }
}

/**
 * The branches this origin's repository has, for the panel's picker.
 *
 * EVERY NON-200 IS A FAILURE, NOT AN EMPTY REPO — including the 404 that means no project owns
 * this origin. The picker is only reachable from a card that already resolved a project, so a
 * 404 here is an anomaly rather than an answer; either way the honest render is "we could not
 * read them", never a list with nothing in it. That distinction is the same one `fetchSite`
 * draws for the site lookup, and it is load-bearing in both places for the same reason: a
 * claim about the repository and a claim about us are different claims.
 *
 * The reply is re-read field by field rather than trusted: this is JSON from the network, and
 * a `branches` that is not an array of strings would reach `Array.prototype.map` in the panel.
 */
export async function fetchBranches(
  origin: string,
  /**
   * What was typed, matched as a SUBSTRING against every branch in the repo, or '' for the
   * unfiltered first page. Only its length is checked before it gets this far
   * (`branchAction.MAX_FILTER`) — it is a query parameter here and a GraphQL variable at
   * GitHub, so there are no bytes to quote and none to reject.
   *
   * BEFORE `apiBase`, not after it. `apiBase` is defaulted and unused by every caller, and a
   * third positional behind it would mean every call site had to name the base to pass a
   * filter.
   */
  q = '',
  apiBase: string = DEFAULT_API_BASE,
): Promise<BranchesResult> {
  const headers = await authorize({})
  if (headers === null) {
    return { ok: false, error: 'not_signed_in', detail: 'Sign in to Varic to list branches.' }
  }
  let res: Response
  try {
    // URLSearchParams, following createAsset above: hand-concatenating one `encodeURIComponent`
    // was fine for one parameter and is how the next one gets forgotten.
    const query = new URLSearchParams({ origin, q })
    res = await fetch(`${apiBase}${BRANCHES_PATH}?${query}`, { headers })
  } catch {
    return { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || `Varic could not list the branches (${res.status}).`,
    }
  }
  const body = (await res.json()) as {
    branches?: unknown
    default_branch?: unknown
    truncated?: unknown
    query?: unknown
    match?: unknown
    total?: unknown
  }
  const branches = Array.isArray(body.branches) ? body.branches.filter(isName) : []
  return {
    ok: true,
    branches,
    default_branch: typeof body.default_branch === 'string' ? body.default_branch : '',
    truncated: body.truncated === true,
    // ATTRIBUTION AND THE MATCH COUNT, RE-READ LIKE EVERY OTHER FIELD — see BranchesResult's
    // doc. The defaults are what a server that never heard of `q` sends, and the panel reads
    // 'all' as "this server did not search".
    query: typeof body.query === 'string' ? body.query : '',
    match: typeof body.match === 'string' ? body.match : 'all',
    total: typeof body.total === 'number' ? body.total : 0,
  }
}

const isName = (value: unknown): value is string => typeof value === 'string' && value !== ''
