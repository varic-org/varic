// Everything the picker derives FROM the catalog: the reasoning ladder, the effort
// copy, the connected-provider fold and the default-model rule. Provider names and
// colours are the registry's. A leaf of the family — it imports nothing else from it,
// so the siblings sharing it cannot form a cycle.
import type { CatalogModel } from '../modelCatalog'
import { REGISTRY, providerVendor } from '../../providers/registry'

/** One of the selected model's own reasoning_levels — no static list exists
    anymore, so this can't be narrower than string (FB-19). */
export type Effort = string

export function thinkingLevels(model?: CatalogModel): string[] {
  return model?.reasoning_levels ?? []
}

export function defaultEffort(levels: string[]): Effort | undefined {
  if (levels.includes('medium')) return 'medium'
  return levels[0]
}

/**
 * The level a laddered model is ARMED at. There is no unset state: a row with
 * a ladder always declares a default_reasoning_level —
 * a catalog invariant enforced by gen_model_catalog.py --check — so the dial
 * never has to invent a level and the payload always carries one.
 *
 * `stored` wins when it is on THIS model's ladder (the carry rule), otherwise
 * the model's own default. Ladder-less rows get undefined and no effort ever
 * rides their sends. ONE derivation, shared with the chat send-gate, so what
 * the picker shows armed is exactly what goes on the wire.
 */
export function armedEffort(
  model: CatalogModel | undefined, levels: string[], stored?: Effort,
): Effort | undefined {
  if (!levels.length) return undefined
  if (stored && levels.includes(stored)) return stored
  const dflt = model?.default_reasoning_level
  return dflt && levels.includes(dflt) ? dflt : defaultEffort(levels)
}

/** The picker groups models by who makes them (the registry's `vendor`), and colours them by
 *  provider. */
export const providerLabel = providerVendor
export const PROVIDER_DOTS: Record<string, string> = Object.fromEntries(REGISTRY.map(p => [p.id, p.dot]))

/** Names + one-line descriptions for the known effort levels. Unknown level →
    capitalized name, no description — the picker must render ANY ladder the
    catalog ships unmodified. */
export const EFFORT_COPY: Record<string, { label: string; desc: string }> = {
  none: { label: 'None', desc: 'No reasoning' },
  off: { label: 'Off', desc: 'Answers without thinking first' },
  minimal: { label: 'Minimal', desc: 'Minimal thinking' },
  low: { label: 'Low', desc: 'Faster, lower reasoning effort' },
  medium: { label: 'Medium', desc: 'Balanced reasoning effort' },
  high: { label: 'High', desc: 'Deeper reasoning effort' },
  xhigh: { label: 'XHigh', desc: 'Extra-deep reasoning effort' },
  max: { label: 'Max', desc: 'Maximum reasoning effort' },
}

/** Abbreviations for the labels UNDER the dial notches, where the box is 32px
    and six of them share 287px. Visual only — the full label is what the readout
    and every aria-label carry, so the shortening never reaches assistive tech. */
const SHORT_EFFORT_LABEL: Record<string, string> = {
  medium: 'Med',
  xhigh: 'XHigh',
}

function effortLabel(level: string): string {
  return EFFORT_COPY[level]?.label ?? level.charAt(0).toUpperCase() + level.slice(1)
}

function shortEffortLabel(level: string): string {
  return SHORT_EFFORT_LABEL[level] ?? effortLabel(level)
}

function effortDesc(level: string, m: CatalogModel): string | undefined {
  const base = EFFORT_COPY[level]?.desc
  const marker = m.default_reasoning_level === level
    ? `(${providerLabel(m.provider)} default)` : undefined
  if (base && marker) return `${base} ${marker}`
  return base ?? marker
}

/** "200k context" / "1.05M context". undefined when the catalog has no number. */
function contextLabel(n?: number): string | undefined {
  if (!n) return undefined
  if (n >= 1_000_000) {
    const m = n / 1_000_000
    const s = Number.isInteger(m) ? String(m) : m.toFixed(2).replace(/0$/, '')
    return `${s}M context`
  }
  return `${Math.round(n / 1000)}k context`
}

/**
 * The picker's `connectedProviders` from a project's credential status — ONE
 * derivation for every surface, so "which providers does this project hold a
 * credential for" can't drift between the harness editor and the composer.
 * Anthropic = api key OR subscription token; OpenAI = its key OR a ChatGPT sign-in; the
 * project's own server once its models passed Test server; every other vendor = its key. No
 * deployment key ever stands in for the project's own (R577).
 *
 * `undefined` in (the status could not be read) → `undefined` out, which the picker
 * reads as "don't filter". A status that WAS read and holds nothing is `[]`: every
 * vendor row is then disabled with its reason. It used to be `undefined` too, and a
 * project with nothing connected was offered every model and refused each at send.
 */
export function connectedProvidersFrom(status: {
  anthropic_set: boolean
  provider_keys_set?: string[]
  subscription_set?: boolean
  endpoint_ready?: boolean
  chatgpt_account?: string
} | null | undefined): string[] | undefined {
  if (!status) return undefined
  const connected = new Set<string>(status.provider_keys_set ?? [])
  if (status.anthropic_set || status.subscription_set) connected.add('anthropic')
  // A ChatGPT sign-in is OpenAI's login, as the server counts it (`held_providers`).
  if (status.chatgpt_account) connected.add('openai')
  // The project's own server, once its models passed Test server.
  if (status.endpoint_ready) connected.add('endpoint')
  return [...connected]
}

/** What a surface knows about the project's connections: a list (filter by it), `null`
 *  (asked, not answered yet — offer nothing, accuse nothing) or `undefined` (this surface
 *  does not filter, or the read failed and wrongly disabling a row is the worse error). */
export type Connected = string[] | null | undefined

export function connectionsLoading(connected: Connected): connected is null {
  return connected === null
}

// A row that only EXISTS because a connection exists cannot also need one: both servers
// append `endpoint` rows per project only when that project has a server connected, while
// the credential status has no word for a box the user runs.
function isConnected(provider: string, connected: Connected): boolean {
  return provider === 'endpoint' || !connected || connected.includes(provider)
}

/**
 * Why a model can't be picked, in the user's terms — or null when it can.
 *
 * The embedding check goes FIRST because it is the only one that is a property of the
 * MODEL rather than of this surface: the other two say "not here, not yet", and offering
 * either for a model that cannot chat anywhere would send someone off to connect something
 * that changes nothing. It is also the only reason with no remedy.
 */
export function blockedBy(
  m: CatalogModel, on: { connectedProviders?: Connected; runnableRuntimes?: string[] },
): string | null {
  if (isEmbeddingOnly(m)) return EMBEDDING_ONLY
  if (m.capabilities.includes(UNTESTED)) return TEST_FIRST
  if (!isConnected(m.provider, on.connectedProviders)) return `Needs your ${providerLabel(m.provider)} connection`
  if (on.runnableRuntimes && !on.runnableRuntimes.includes(m.runtime)) return 'Not available here yet'
  return null
}

/** The rows in a vendor-neutral order: providers this project connected first, then by name.
 *  A stable sort, so each provider keeps the catalog's own order inside its group. */
export function neutralOrder(models: CatalogModel[], connected: Connected): CatalogModel[] {
  const rank = (p: string) => (isConnected(p, connected) ? 0 : 1)
  return [...models].sort((a, b) => rank(a.provider) - rank(b.provider)
    || providerLabel(a.provider).localeCompare(providerLabel(b.provider)))
}

/** Whether `provider`'s rows can be used with what is connected (unknown counts as yes). */
export const providerConnected = (provider: string, connected: Connected) => isConnected(provider, connected)

/** A connected gateway (a provider with no catalog rows: its model is typed), if any. */
export function connectedGateway(connected: Connected): string | null {
  if (!Array.isArray(connected)) return null
  return REGISTRY.find(p => p.live_models && !p.hidden && connected.includes(p.id))?.id ?? null
}

/** The status answered and no row's provider is connected: the list says to connect an AI
 *  first rather than leaving ten disabled rows to explain themselves one at a time. A connected
 *  gateway is a connection, though no row is its. */
export function nothingConnected(models: CatalogModel[], connected: Connected): boolean {
  return Array.isArray(connected) && models.length > 0
    && !models.some(m => isConnected(m.provider, connected)) && !connectedGateway(connected)
}

export const NOTHING_CONNECTED = 'Nothing is connected yet.'
export const CONNECT_AN_AI = `${NOTHING_CONNECTED} Pick a model to connect its AI.`
/** Something is connected and none of it holds a chat (the server served no default). */
export const NOTHING_ANSWERS = 'Nothing connected to this project can answer a chat yet.'
/** The project chose no AI: the server's own refusal (`llm_core.runtime.scrub.NO_AI`). */
/** Only a gateway is connected and nothing is picked: a gateway has no default model. */
export const chooseOn = (provider: string) => `Choose a model below: ${providerLabel(provider)} has no default one.`
export const NO_AI = 'No AI chosen for this project — pick one in Settings → AI'

/** Why a selection cannot be sent, in the picker's own words, and what fixes it: one vendor's
 *  Connect (`provider`), any AI's (`any`), choosing the project's AI in Settings → AI
 *  (`chooseAI`), or none (the reason is not a missing connection). */
export interface SendBlock { reason: string; provider: string | null; any: boolean; chooseAI: boolean }

/** The row that runs `id`: of two a model both My model servers list, the one that passed Test
 *  server there, else the first in the order servers are tried (this computer's, its
 *  workspace's, the team's -- `credresolve.pick_server`). */
export function rowFor(models: CatalogModel[], id: string | undefined): CatalogModel | undefined {
  const same = models.filter(m => m.id === id)
  return same.find(m => !m.capabilities.includes(UNTESTED)) ?? same[0]
}

/** A row another server runs instead (a model two servers list): shown with its own status, not
 *  pickable -- a pick names the model, and the server that runs it is `rowFor`'s. */
export const OTHER_SERVER_RUNS = 'Runs on the other server that lists it: a model runs on one server.'
export function shadowed(models: CatalogModel[], m: CatalogModel): boolean {
  return rowFor(models, m.id) !== m
}

/**
 * Why the selection `sel` cannot answer a send here, or null when it can. `model: ''` is the
 * project default, which the server resolves: `defaultModel` is its answer — '' when nothing
 * this project connected can answer, undefined when it has not said. `noAI`: the project chose
 * no AI, so there is no default whatever keys it holds; a model picked by name still runs.
 *
 * One answer for the picker's "Project default" row and for the composer's Send, so the
 * composer never sends what the picker would not offer. Null on anything not answered yet:
 * a send is refused for a reason, never for a read still in flight.
 */
export function sendBlock(
  sel: { model: string; defaultModel?: string; noAI?: boolean }, models: CatalogModel[],
  on: { connectedProviders?: Connected; runnableRuntimes?: string[] },
): SendBlock | null {
  if (!models.length || connectionsLoading(on.connectedProviders)) return null
  if (!sel.model) {
    // Nothing connected is one state whatever the project chose: there is nothing to choose
    // from, so it reads NOTHING_CONNECTED and the fix is connecting, not Settings → AI.
    if (nothingConnected(models, on.connectedProviders)) {
      return { reason: NOTHING_CONNECTED, provider: null, any: true, chooseAI: false }
    }
    // Only a gateway is connected: there is no default to wait for and no built-in to choose in
    // Settings → AI -- the fix is picking a model right here.
    const gateway = models.some(m => isConnected(m.provider, on.connectedProviders)) ? null : connectedGateway(on.connectedProviders)
    if (gateway && (sel.noAI || sel.defaultModel === '')) return { reason: chooseOn(gateway), provider: null, any: false, chooseAI: false }
    if (sel.noAI) return { reason: NO_AI, provider: null, any: false, chooseAI: true }
    if (sel.defaultModel === '') return { reason: NOTHING_ANSWERS, provider: null, any: true, chooseAI: false }
  }
  const row = rowFor(models, sel.model || sel.defaultModel)
  // A model no row carries (kept from a server since disconnected) is the server's to judge --
  // but with nothing connected there is nothing to run it, and no row here to say so.
  if (!row && sel.model && nothingConnected(models, on.connectedProviders)) {
    return { reason: NOTHING_CONNECTED, provider: null, any: true, chooseAI: false }
  }
  const blocked = row ? blockedBy(row, on) : null
  if (!row || !blocked) return null
  const connected = isConnected(row.provider, on.connectedProviders)
  return { reason: `${blocked}.`, provider: connected ? null : row.provider, any: false, chooseAI: false }
}

/** The model a chat on `projectId` has picked: a pick made on another project is not its. */
export function pickFor(pick: { projectId: number | null; model: string }, projectId: number | null): string {
  return pick.projectId === projectId ? pick.model : ''
}

/** `model`, or '' (the project default) when this project cannot run it. An id the catalog
 *  does not carry is kept: it may be the person's own, and the server judges it. */
export function validPick(
  model: string, models: CatalogModel[],
  on: { connectedProviders?: Connected; runnableRuntimes?: string[] },
): string {
  return sendBlock({ model }, models, on) ? '' : model
}

/**
 * The ladder a row may be armed on HERE. Empty where the surface delivers no effort at all
 * (`hideThinking`), and where the server says this row's runtime applies none on this
 * surface (`effortRuntimes`, chat's `chat_effort_runtimes`): a dial whose level never
 * reaches the model must not be drawn. Absent `effortRuntimes` = nobody said, every ladder.
 */
export function ladderFor(
  m: CatalogModel | undefined, on: { hideThinking?: boolean; effortRuntimes?: string[] },
): string[] {
  if (!m || on.hideThinking) return []
  if (on.effortRuntimes && !on.effortRuntimes.includes(m.runtime)) return []
  return thinkingLevels(m)
}

/**
 * The effort a row is armed at when it is PICKED: the level the person set for THAT model
 * earlier (`remembered`, by model id), else the model's own default. Never the level the
 * previous model happened to be on — Sonnet's `high` silently became GPT's `medium`.
 */
export function pickedEffort(
  m: CatalogModel, levels: string[], remembered: Record<string, Effort | undefined>,
): Effort | undefined {
  return armedEffort(m, levels, remembered[m.id])
}

export function supportsThinking(model?: CatalogModel): boolean {
  return thinkingLevels(model).length > 0
}

function hasThinkingToggle(model?: CatalogModel): boolean {
  return !!model?.capabilities.includes('thinking-toggle')
}

/**
 * Why an embedding model cannot be picked, in the user's terms.
 *
 * It renders twice: as the row's `title`, and in the right pane where the picker appends a
 * full stop — so it is a sentence, not a label, and it names the thing before the
 * consequence. No jargon: "vectors" is the correct word and the wrong one here.
 */
export const EMBEDDING_ONLY =
  'Embedding model — it turns text into numbers for search, so it can’t hold a conversation'

/**
 * The same fact as a LABEL, for a surface that has a badge slot rather than a sentence slot —
 * My model's server list (Settings › AI providers), which shows the full reason underneath and needs two or three
 * words beside the id.
 *
 * It lives HERE, next to the sentence, because the drift it prevents is silent: one screen
 * calling a model "Embeddings only" and another explaining it a third way is the same model
 * with two stories, and nothing fails when they diverge. One file, both spellings.
 */
export const EMBEDDING_BADGE = 'Embeddings only'

/**
 * A model on the project's own server that has not passed Test server there (D2): listed,
 * and not pickable until it does. `untested` is the server's capability for it
 * (`llm_core/catalog/endpoint_rows.UNTESTED`). A connection with no test record has every
 * model marked (E1).
 */
export const UNTESTED = 'untested'
export const TEST_FIRST = 'Test this model first — under My model in Settings › AI providers'

/**
 * The same fact as a COUNTED NOUN, for the facts line that tallies a server's models.
 *
 * It is a noun phrase and not the bare word because "1 embedding" names a vector — the thing
 * the model PRODUCES — where the line is counting models. The third spelling of one fact, and
 * the reason it lives here with the other two rather than inline at the call site: drift
 * between them is silent, and nothing fails when one screen invents its own word.
 */
export const EMBEDDING_NOUN = 'embedding model'

/**
 * WHAT THE SERVER ANSWERED ABOUT TOOLS — the wire value, not a sentence.
 *
 * A server can serve the whole Messages wire and still not translate a TOOL CALL: Ollama's
 * shim hands the model's call back as ordinary text, so a step that offered tools completes
 * having read nothing and reports success. The connect probe asks once and records one of
 * three answers; this is the only one anything acts on.
 *
 * Compare with `=== NO_TOOLS`, never `!tool_support`. The other two answers — the probe's own
 * 'unknown', and the empty string a connection stored before this existed carries — mean "we
 * could not ask", and reading either as "cannot" would warn about, and block, every server
 * connected before this landed.
 *
 * Spelled in ONE place per language: `credentials_core/serverprobe.py` owns the Python side
 * and `apps/frontend/test/embedding_rows.test.mjs` reads that file off disk to pin this
 * against it, because the fact crosses a wire and a rename on either side would silently stop
 * matching anything.
 */
export const NO_TOOLS = 'no-tools'

/**
 * The same fact as a sentence, for the two screens that owe it: the connect form's success
 * message, and My model's facts box.
 *
 * ONE SENTENCE FOR BOTH, where the embedding fact needed three spellings, because both slots
 * are full sentences about the same durable property — and the drift it prevents is the silent
 * kind. It leads with what this means for the reader rather than with the protocol ("no
 * `tool_use` content block" is true and useless), names no server product, and names the
 * remedy — LiteLLM in front of the same model emits a real tool call, the fix the connect
 * form already gives for the neighbouring case.
 */
export const NO_TOOLS_NOTE =
  'This server can’t let a model look things up as it works. Chat still answers on it, ' +
  'without reading your code; steps that need to look things up won’t run. Putting LiteLLM ' +
  'in front of it fixes that.'

/**
 * The one capability that SUBTRACTS. Everything else in this list is an affordance to
 * paint; `embedding` is the server's own word for a model with no chat template and no
 * instruction tuning — ask it a question and you get an error or noise.
 *
 * A CATALOG FACT, never inferred from the id. "embed" in a name is a coincidence: a
 * fine-tune can say it and chat perfectly, a locally renamed model says nothing at all,
 * and a row is only marked here because the server the user runs was asked and answered
 * (credentials_core/modelcaps.py). A row that carries nothing is a row nothing said no
 * about, which stays selectable.
 */
export function isEmbeddingOnly(model?: CatalogModel): boolean {
  return !!model?.capabilities.includes('embedding')
}

/** The model thinks on every call and cannot be told not to (the Anthropic API
    rejects thinking:{type:'disabled'} on Fable 5). A CATALOG FACT, never inferred
    from "has a ladder but no toggle" — that shape also describes the three GPT
    rows, which do NOT always think, so inferring it would print a false claim on
    them. */
function hasThinkingAlways(model?: CatalogModel): boolean {
  return !!model?.capabilities.includes('thinking-always')
}

/**
 * The model to land on given what is connected: the first connected provider, in the
 * order the caller gives (its project's own selection first, when it has one). No vendor
 * is preferred, and nothing connected means no answer — never an arbitrary first row.
 */
export function defaultModel(models: CatalogModel[], connected: string[] = []): string | undefined {
  for (const provider of connected) {
    const row = models.find(m => m.provider === provider)
    if (row) return row.id
  }
  return undefined
}

// Left-list row keys: the inherit row vs a model row, flattened to strings so
// one value drives highlight state, aria-activedescendant and DOM ids.
const INHERIT_KEY = 'inherit'
/** A row's key: its id -- and, for a My model row the team's server serves, that server too, so
 *  a model both servers list is two rows, each with its own status. */
const modelKey = (m: string | { id: string; source?: string }) =>
  typeof m === 'string' ? `m:${m}` : `m:${m.source === 'team' ? 'team:' : ''}${m.id}`
const presetKey = (value: string) => `p:${value}`

export {
  INHERIT_KEY, SHORT_EFFORT_LABEL, contextLabel,
  effortDesc, effortLabel, hasThinkingAlways, hasThinkingToggle, modelKey, presetKey,
  shortEffortLabel,
}

/** The providers a project's runs can spend: its own lines plus what its status says the
 *  workspace (just me, or the team) holds for it. A connect closes on this, not on the
 *  project's own lines alone, or a key saved on "Only me" leaves the dialog open forever. */
export function projectConnected(own: string[], status: Parameters<typeof connectedProvidersFrom>[0]): string[] {
  return [...new Set([...own, ...(connectedProvidersFrom(status) ?? [])])]
}
