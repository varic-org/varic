// Writing one credential, for both things that write one: an identity slot's Replace, and
// the browse dialog's Save and check.
//
// ONE writer, because the two used to be two and the difference was invisible. A connection
// created from the catalog that skipped the validate call would land in `unchecked` — the
// state this whole surface exists to stop being the normal one — while the identity slot
// beside it checked itself. Same call, same order, same silence about failures the caller
// is going to render anyway.
import { connectionService, scopeParams } from '../../../services/connectionService'
import type { ConnectionScope } from '../../../services/connectionService'
import { isWorkspaceScope } from '../../../services/devtoolsService'
import type { Connection } from '../../../services/connectionTypes'
import { devtoolsService } from '../../../services'
import { BY_ADDRESS_ID, byAddressConfig, parseHeaders } from './byAddress'
import { integrationOf } from './catalog'
import type { CatalogEntry } from './catalog'

export interface WriteResult {
  saved: Connection
  /** The row again with the vendor's verdict stamped on it, or null if the check itself
   *  failed to complete. Null is "we could not ask", never "the vendor said no". */
  checked: Connection | null
}

/**
 * A write this function REFUSED to attempt, carrying the sentence to show for it.
 *
 * Not the same thing as a failed call, and the difference is the whole point: nothing was
 * sent, so "try again" is the wrong instruction — the user has to change something first.
 * Both callers render `message` in place of their generic failure line.
 */
export class WriteRefused extends Error {}

/** The backend's answer to a save that needs a server Varic runs which is not on this
 *  computer yet (`agentbuilder/hosted_save.py` `NOT_INSTALLED_STATUS`). */
export const NOT_INSTALLED = 424

const statusOf = (e: unknown) => (e as { response?: { status?: number } }).response?.status

/** Save; and where the desktop can fetch the server the save needs, fetch it once (saying so
 *  through `onNote`) and save again. Anywhere else the backend's sentence stands. */
async function sendInstalling(
  send: () => Promise<Connection>, entry: CatalogEntry, onNote?: (line: string) => void,
): Promise<Connection> {
  try {
    return await send()
  } catch (e) {
    const hosted = entry.preset?.hosted
    const install = window.varic?.installHosted
    if (statusOf(e) !== NOT_INSTALLED || !hosted || !install) throw e
    onNote?.(`Setting up ${entry.name} support (one-time download)…`)
    const got = await install(hosted)
    if (!got.ok) throw new WriteRefused(`Could not set up ${entry.name} support: ${got.reason}. Try again.`)
    return send()
  } finally {
    onNote?.('')
  }
}

export async function writeConnection(
  scope: ConnectionScope,
  entry: CatalogEntry,
  name: string,
  values: Record<string, string>,
  existing: Connection | null,
  onNote?: (line: string) => void,
): Promise<WriteResult> {
  // The preset first, so a vendor's own field can never be shadowed by it — and so
  // `postgres` and `mysql` reach the shared `database` manifest carrying the engine that
  // decides its driver.
  const public_config: Record<string, string> = { ...(entry.preset ?? {}) }
  const secrets: Record<string, string> = {}
  for (const f of entry.fields) {
    const v = String(values[f.key] ?? '').trim()
    if (!v) continue
    if (f.secret) secrets[f.key] = v
    else public_config[f.key] = v
  }
  const integration = integrationOf(entry)

  // ── two refusals, before anything is written ──────────────────────────────────
  // This is the ONE writer on the surface and it was the one unguarded one. Neither
  // guard exists on the backend either: `credentials_core.validate` stamps a secretless
  // row NO_SECRET the instant it is born, and `Connection.Meta` carries an ordering and
  // no uniqueness constraint at all.
  //
  // A create with nothing secret in it therefore lands as a row the vendor rejects on
  // sight — the user's first act on this screen becomes reading a red row they did not
  // cause. Blank still means KEEP on an update: that is what the "•••••• saved — leave
  // blank to keep" placeholder promises, and breaking it would force a re-paste to
  // change a repo.
  const wants = entry.fields.find(f => f.secret)
  if (!existing && wants && Object.keys(secrets).length === 0) {
    throw new WriteRefused(`${wants.label} is required. Paste it and save again.`)
  }
  // And a create where a row already stands is a DUPLICATE, which for an identity is the
  // conflict state this screen exists to resolve — minting one to fix a typo is the
  // screen causing the thing it then asks the user to sort out. An identity clashes on
  // its integration (there is no second GitHub); a list-shaped connection clashes only on
  // its name, because `prod-db` beside `analytics-db` is a normal Tuesday.
  //
  // A list we could not read proves nothing, so it is not grounds to refuse a secret.
  if (!existing) {
    const rows = await connectionService.list(scope, integration).catch(() => null)
    const clash = rows?.find(c => c.integration === integration && (entry.identity || c.name === name))
    if (clash) {
      throw new WriteRefused(entry.identity
        ? `This ${isWorkspaceScope(scope) ? 'workspace' : 'project'} already has a ${entry.name} credential. Replace it from its row.`
        : `A connection called “${name}” already exists. Give this one another name.`)
    }
  }

  // THE RECORD, not only the mirror. `Project.github_repo` is the source of truth (R177
  // v2) and it is what the check below actually validates against — the connection's copy
  // is read by the workflow builder's prefill and by nothing else. Writing only the copy
  // meant the repo the user had just corrected was measured by nobody: the check ran
  // against the OLD repo, failed, and stamped the brand-new row invalid.
  // A workspace's GitHub binds no repo: repos stay with their projects.
  const projectId = isWorkspaceScope(scope) ? undefined : scope
  if (integration === 'github' && public_config.repo && projectId !== undefined) {
    await devtoolsService.putCredentials(projectId, { github_repo: public_config.repo })
  }

  const payload = { ...scopeParams(scope), integration, name, public_config, secrets }
  const saved = await sendInstalling(() => (existing
    ? connectionService.update(existing.id, payload)
    : connectionService.create(payload)), entry, onNote)
  // "Save AND CHECK". A saved secret nobody asked about is `unchecked`, and a screen that
  // leaves every new credential there has just moved the problem.
  //
  // ASKED ONLY WHERE THERE IS SOMEONE TO ASK. `can_check` is served by the plane that would
  // have to make the call, and it is false for most of the catalog; sending the request
  // anyway spends a round-trip to be told 400 and then reports "not checked yet" — a wait
  // for a check that is never coming. The row says `stored` instead, which is true.
  // A server Varic runs (MongoDB) was checked BY the save: a refusal never saves.
  const checked = saved.can_check
    ? await connectionService.validate(saved.id, projectId).catch(() => null)
    : entry.preset?.hosted ? saved : null
  return { saved, checked }
}

/**
 * Save a server this project gave the ADDRESS of.
 *
 * A separate writer from `writeConnection` on purpose: there is no card and no vendor fields,
 * so none of that function's guards mean anything here — there is no secret it must have (a
 * public endpoint is legitimate), no identity to clash on, and nothing to ask a vendor about.
 * Folding it in would mean four `if (byAddress)` branches through a function whose whole job
 * is the vendor-card case.
 *
 * NO CHECK, and no fake one. `Connection.integration` has no registry row for this key, so
 * `can_check` is false and the row lands as `stored` — *"Saved — no check for this one"*, the
 * honest sentence, already written. Release 2's check is a real handshake; a token-shaped fake
 * now would be a wrong mental model to unwind on rows customers had already saved.
 *
 * THE HEADERS ARE A SECRET. That box is where an `Authorization` line goes, and a value the
 * API would hand back to the browser is a token published to anyone who can read the row.
 */
export async function writeByAddress(
  scope: ConnectionScope,
  name: string,
  url: string,
  headers: string,
  /** The preset the address came from (`public_config.preset`), or '' for a typed one. A
   *  preset row is the same write: the form has already composed its token into `headers`. */
  preset = '',
): Promise<Connection> {
  const parsed = parseHeaders(headers)
  const rows = await connectionService.list(scope, BY_ADDRESS_ID).catch(() => null)
  if (rows?.some(c => c.name === name)) {
    throw new WriteRefused(`A connection called “${name}” already exists. Give this one another name.`)
  }
  return connectionService.create({
    ...scopeParams(scope),
    integration: BY_ADDRESS_ID,
    name,
    public_config: byAddressConfig(url, preset),
    // Only when there are any: an empty `headers` secret would make `secret_keys` report a
    // header set on every address row that has none.
    secrets: Object.keys(parsed).length ? { headers: JSON.stringify(parsed) } : {},
  })
}

/** What a failed press SAYS. A REFUSAL is shown verbatim — the writer would not attempt
 *  it, so the user has to change something and "try again" is the wrong instruction.
 *  Anything else is a call that failed, where try-again is the whole of the advice. */
export function failureText(e: unknown): string {
  if (e instanceof WriteRefused) return e.message
  // A 422 is the backend refusing the INPUT in a sentence written for the user (an address a
  // server cannot reach, a Slack team set by hand): "try again" would hide the one thing to fix.
  const r = (e as { response?: { status?: number; data?: { detail?: unknown } } }).response
  // A 424 is a server Varic runs that is not here (and the desktop's fetch did not fix it).
  if ((r?.status === 422 || r?.status === NOT_INSTALLED) && typeof r.data?.detail === 'string') return r.data.detail
  return 'Could not save it. Nothing was changed — try again.'
}
