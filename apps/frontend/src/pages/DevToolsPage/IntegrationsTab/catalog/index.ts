// What this screen offers: five fixed IDENTITY slots under Used by varic, one database card
// per engine under Data, and the by-address mechanism under Sources — the rules that map a
// stored row back to its card, and the rules behind the database form's Engine select.
//
// THERE IS NO BROWSE GRID. The catalog is exactly the set of things a run reads, each
// reachable from its own group's door, so the offer/search/sort rules that drove the grid are
// gone with it. What is left is invisible when it is wrong — drawing the wrong vendor's mark
// on a row — so it stays a plain function a `node --test` file executes.
//
// THE RULES ONLY. The rows themselves are `./entries`, re-exported whole below so that
// `from './catalog'` keeps naming one surface.
//
// Run: npm test -w apps/frontend  (test/browse_catalog.test.mjs)
import type { CatalogEngine, CatalogTracker, IntegrationsCatalog } from '../../../../services/integrationsCatalogTypes'
import { BY_ADDRESS, CATALOG, IDENTITY_SLOTS } from './entries'
import type { CatalogEntry, Field } from './entries'

export * from './entries'

// `BY_ADDRESS` is in the LOOKUP and not in `CATALOG`: a row created by address still has to
// find its own label, and `CATALOG` is what has a form.
export const CATALOG_BY_ID: Record<string, CatalogEntry> =
  Object.fromEntries([...CATALOG, BY_ADDRESS].map(e => [e.id, e]))

/** The Data door's card: the one engine with guides of its own. Every other engine reaches
 *  the same form through it (`cardForEngine`), under the id and name the registry serves. */
export const DATABASE_DOOR: CatalogEntry = CATALOG_BY_ID.postgres

/** What a card writes into `Connection.integration`. */
export function integrationOf(entry: CatalogEntry): string {
  return entry.writes ?? entry.id
}

// ── a stored row, back to its card ────────────────────────────────────────────────

/** The address a row carries, trimmed, or '' — the engine's own predicate
 *  (`credentials_core/sources.py`), restated here because this family imports nothing
 *  outside itself (`test-support/ts_dir.mjs`). */
function addressOf(publicConfig: Record<string, unknown>): string {
  return typeof publicConfig.url === 'string' ? publicConfig.url.trim() : ''
}

/** The engine a `database` row names, case-folded, or ''. */
function engineOf(publicConfig: Record<string, unknown>): string {
  return String(publicConfig.engine ?? '').toLowerCase()
}

/**
 * Whether anything on this plane RUNS the engine a database row names: the door's own
 * card (Postgres), or the executing plane's registry naming it in the list the catalog
 * route serves. THE SERVED LIST IS THE AUTHORITY (R385: an engine is one file, on the
 * backend) — read off the card table alone, a MySQL row read "Not supported — remove it"
 * while its queries ran fine, until somebody hand-wrote a card here.
 *
 * Until the catalog has answered (`engines === null`) the row is taken at its word: a
 * "Not supported" for the length of a round trip is a flash nobody asked for, and a row
 * the answer then disowns is the rare case, not the common one. A row with NO engine is
 * claimed by nothing, whatever the list says.
 */
function engineServed(engine: string, engines: CatalogEngine[] | null): boolean {
  if (!engine) return false
  if (CATALOG_BY_ID[engine]?.writes === 'database') return true
  return !engines || engines.some(e => e.id === engine)
}

/**
 * Which vendor mark a stored connection wears — a mark id, NOT a card id.
 *
 * Identity for everything except the shared `database` manifest, whose `engine` says which
 * engine runs it: the mark is the engine's id when the plane serves it (`VendorMark` draws
 * a bordered letter for an id with no artwork, so a new engine needs no svg here), and the
 * bare `database` when nothing does — the row then reads "Not supported — remove it", and
 * a bordered letter is the right answer for a vendor we cannot name, where a generic plug
 * glyph would be claiming to be a logo.
 *
 * A row saved from a PRESET (`public_config.preset`, written beside `url` by Browse) wears
 * that preset's mark — a Sentry row is not a bordered "S". Only while it has an address:
 * the preset is a fact about where the address came from, and with no address there is
 * nothing it is a fact about. `groups.ts` `isSupported` is what keeps such a row from being
 * filed as a vendor that was cut.
 */
export function markIdOf(
  integration: string, publicConfig: Record<string, unknown>, engines: CatalogEngine[] | null,
): string {
  const preset = publicConfig.preset
  if (typeof preset === 'string' && preset && addressOf(publicConfig)) return preset
  if (integration !== 'database') return integration
  const engine = engineOf(publicConfig)
  return engineServed(engine, engines) ? engine : 'database'
}

/** A row's Read only word, for a server Varic runs for it (`public_config.hosted` naming its own
 *  integration): ` · Read only`, saying so when the server has no sign-in at all; '' when
 *  unticked, and for every other row. */
function readOnlyOf(integration: string, publicConfig: Record<string, unknown>): string {
  if (publicConfig.hosted !== integration || publicConfig.read_only === false) return ''
  return publicConfig.no_access_control === true ? ' · Read only (server has no sign-in)' : ' · Read only'
}

/** The type shown after a row's name — `prod-db · Postgres`, `orders · MongoDB · Read only`. A url-bearing row shows its
 *  address's HOST (`Sentry · <the vendor's host>`, `acme logs · logs.acme.com`): the host is
 *  what tells two rows apart, and it is what the node's picker shows for the same row. A
 *  database row says the SERVED engine's name (`MySQL`), then its card's, then its id
 *  capitalised while the catalog is still answering. A row with no card shows its
 *  integration id, capitalised, so a legacy `datadog` row still says what it was. */
export function typeLabelOf(
  integration: string, publicConfig: Record<string, unknown>, engines: CatalogEngine[] | null,
): string {
  const url = addressOf(publicConfig)
  if (url) {
    try { return new URL(url).host || url } catch { return url }
  }
  const id = markIdOf(integration, publicConfig, engines)
  const served = integration === 'database' ? engines?.find(e => e.id === id)?.name : undefined
  const name = served ?? CATALOG_BY_ID[id]?.name ?? id.charAt(0).toUpperCase() + id.slice(1)
  return name + readOnlyOf(integration, publicConfig)
}

/**
 * The card a row's Replace opens, or undefined for a row nothing can write back (a cut
 * vendor — its Replace is never offered). A url-bearing row, preset or not, edits through
 * the by-address entry exactly as a typed one does; a database row through the Data
 * door's card carrying its OWN engine (`cardForEngine`), so a MySQL row is replaced as
 * MySQL and never as Postgres.
 */
export function cardOf(
  integration: string, publicConfig: Record<string, unknown>, engines: CatalogEngine[] | null,
): CatalogEntry | undefined {
  if (addressOf(publicConfig)) return BY_ADDRESS
  const id = markIdOf(integration, publicConfig, engines)
  if (integration === 'database') {
    return id === 'database' ? undefined : cardForEngine(DATABASE_DOOR, id, engines)
  }
  return CATALOG_BY_ID[id]
}

/** A `?section=` deep link naming a slot focuses it. `credentials` is the retired
 *  Settings section: it lands on the identity section, which is where both of its
 *  secrets went. */
export function focusedSlot(section: string | undefined): string | null {
  if (!section) return null
  if (section === 'credentials') return 'github'
  return IDENTITY_SLOTS.some(s => s.key === section) ? section : null
}

// ── the database form's Engine select ─────────────────────────────────────────────
// The engines are what the EXECUTING PLANE's registry serves (R383: never a list kept in
// TypeScript), fetched once per project; these rules turn that answer into a control.

/**
 * The Engine select's list, null until the catalog answers: the engines the plane serves, then
 * the servers it RUNS for a database (MongoDB, `hosted`). A hosted entry has no port; its card
 * (`cardForEngine`) asks for none.
 */
export function engineList(catalog: IntegrationsCatalog | null): CatalogEngine[] | null {
  if (!catalog) return null
  return [...catalog.engines, ...(catalog.hosted ?? []).map(h => ({ id: h.id, name: h.name, default_port: 0 }))]
}

export interface EngineOption {
  value: string
  label: string
}

/**
 * The select's rows, and whether it may be touched yet. Until the catalog has answered the
 * control is DISABLED and shows the one engine the form opened on — the door's card, or the
 * row being replaced — so the user never sees an empty list or a flash of one. A row saved
 * with an engine this plane no longer serves keeps its own line, so the select can still
 * SHOW it rather than silently pointing at another engine.
 *
 * EDITING a saved row offers only engines that save the same kind of row: a Postgres row
 * re-saved as MongoDB would overwrite the database row, not make a MongoDB connection.
 */
export function engineChoices(
  current: string, engines: CatalogEngine[] | null, editing = false,
): { options: EngineOption[]; ready: boolean } {
  const own = { value: current, label: CATALOG_BY_ID[current]?.name ?? current }
  if (!engines) return { options: [own], ready: false }
  const options = engines
    .filter(e => !editing || rowKind(e.id) === rowKind(current))
    .map(e => ({ value: e.id, label: e.name }))
  if (!options.some(o => o.value === current)) options.unshift(own)
  return { options, ready: true }
}

/** The integration an engine's row is saved under, as `cardForEngine` decides it. */
function rowKind(engineId: string): string {
  return CATALOG_BY_ID[engineId]?.preset?.hosted ? engineId : 'database'
}

/**
 * The card a chosen engine writes through: its own when it has one (the door's, Postgres),
 * else the door's card carrying the chosen engine under the id and name the registry
 * serves — so an engine that is one file on the backend (R385) is saved under its own id
 * with no card here. Its fields are the door's WITHOUT their guides: those were written for
 * Postgres and their links opened there, and a Postgres manual under a MySQL form sends the
 * reader to the wrong page. A guide arrives with a card of its own.
 */
export function cardForEngine(
  door: CatalogEntry, engineId: string, engines: CatalogEngine[] | null,
): CatalogEntry {
  const own = CATALOG_BY_ID[engineId]
  // Postgres's card, or a server Varic runs (MongoDB): a card with fields of its own.
  if (own?.writes === 'database' || own?.preset?.hosted) return own
  const served = engines?.find(e => e.id === engineId)
  if (!served) return door
  return {
    ...door, id: served.id, name: served.name, preset: { engine: served.id },
    fields: door.fields.map(f => ({ ...f, help: undefined })),
  }
}

/** A field's placeholder on the database form: the chosen engine's default port, once the
 *  catalog has said what it is; the card's own placeholder otherwise. */
export function fieldPlaceholder(
  field: Field, engineId: string, engines: CatalogEngine[] | null,
): string {
  const served = field.key === 'port' ? engines?.find(e => e.id === engineId) : undefined
  return served ? String(served.default_port) : (field.placeholder ?? '')
}

/** The caption under a connected row Varic reads and creates issues through. */
export const TRACKS_ISSUES = 'Read and create tickets — in chat, workflows and agents'

/** Whether `preset` (a row's `public_config.preset`, or 'github' for the GitHub slot's
 *  `needs`) is one a served tracker works through. */
export function tracksIssues(preset: unknown, trackers: CatalogTracker[] | null): boolean {
  return typeof preset === 'string' && preset !== ''
    && Boolean(trackers?.some(t => (t.needs === 'github' ? t.needs : t.preset) === preset))
}
