import { authorize } from './auth'
import { DEFAULT_API_BASE } from '../lanes'
import { serverReason } from './transport'
import type { AttachOriginResult, ProjectsResult } from '../types/messagesProjects'

/**
 * The panel's project picker, on the network.
 *
 * IN ITS OWN FILE because `transport.ts` is at 417 lines against the 500-line ceiling and
 * these two calls with the reasoning they need are ~85. Nothing else differs: same
 * `authorize` (the token never leaves the worker), same `serverReason` for the server's own
 * sentence, same field-by-field re-read of every JSON value.
 */

const PROJECTS_PATH = '/api/devtools/extension/projects/'
const ATTACH_PATH = '/api/devtools/extension/site-origins/'

/**
 * The projects this designer can attach a site to.
 *
 * EVERY NON-200 IS A FAILURE, NEVER AN EMPTY LIST. An empty `projects` from a 200 means the
 * account genuinely has none — which is a real answer the picker draws a real sentence for —
 * and a 401, a 500 or a dead network mean we did not find out. Drawing the second as the
 * first would tell a designer with twelve projects to go and create another one.
 *
 * Signed out is a VALUE, never a throw, like `fetchSite`: the sheet can be opened in the
 * frames before anyone has signed in.
 */
export async function fetchProjects(
  apiBase: string = DEFAULT_API_BASE,
): Promise<ProjectsResult> {
  const headers = await authorize({})
  if (headers === null) {
    return { ok: false, error: 'not_signed_in', detail: 'Sign in to Varic to list your projects.' }
  }
  let res: Response
  try {
    res = await fetch(`${apiBase}${PROJECTS_PATH}`, { headers })
  } catch {
    return { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || `Varic could not list your projects (${res.status}).`,
    }
  }
  const body = (await res.json()) as unknown
  // RE-READ, NOT TRUSTED — this is JSON from the network, and a `projects` that is not an
  // array of objects would reach `Array.prototype.map` in the panel. A row missing an `id`
  // is DROPPED rather than defaulted to 0: a row the designer can press must name a real
  // project, and `project:0` would post an attach against a project that does not exist.
  const rows = Array.isArray(body) ? body : []
  const projects = rows.flatMap((row: unknown) => {
    const r = row as { id?: unknown; name?: unknown; github_repo?: unknown }
    if (typeof r?.id !== 'number' || r.id <= 0) return []
    return [
      {
        id: r.id,
        name: typeof r.name === 'string' ? r.name : '',
        repo: typeof r.github_repo === 'string' ? r.github_repo : '',
      },
    ]
  })
  return { ok: true, projects }
}

/**
 * Attach `origin` to `projectId`.
 *
 * THE 409 IS ITS OWN ARM, not a generic failure, because the panel treats it differently:
 * the origin is claimed, so no project in the open list can take it and every row goes dead.
 * `mine` is read from the server's `error` field — `origin_claimed_mine` means the holder is
 * a project this designer can reach and a recovery control is worth drawing. It is NOT
 * inferred from `detail`: the panel would be pattern-matching prose, and the first rewording
 * of that sentence would silently remove the button with no test failing. Anything
 * unrecognised reads as `false`, which draws nothing — the safe direction.
 */
export async function attachOrigin(
  projectId: number,
  origin: string,
  apiBase: string = DEFAULT_API_BASE,
): Promise<AttachOriginResult> {
  const headers = await authorize({ 'Content-Type': 'application/json' })
  if (headers === null) {
    return { ok: false, error: 'not_signed_in', detail: 'Sign in to Varic to connect this site.' }
  }
  let res: Response
  try {
    res = await fetch(`${apiBase}${ATTACH_PATH}`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ project_id: projectId, origin }),
    })
  } catch {
    return { ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }
  }
  if (res.status === 409) {
    const body = (await res.json().catch(() => ({}))) as { detail?: unknown; error?: unknown }
    return {
      ok: false,
      taken: true,
      detail:
        typeof body.detail === 'string' && body.detail !== ''
          ? body.detail
          : 'This site is already connected to another project.',
      mine: body.error === 'origin_claimed_mine',
    }
  }
  if (!res.ok) {
    return {
      ok: false,
      error: `http_${res.status}`,
      detail: (await serverReason(res)) || `Varic could not connect this site (${res.status}).`,
    }
  }
  return { ok: true }
}
