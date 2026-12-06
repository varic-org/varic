// A GATEWAY in the picker: a provider whose models are typed and looked up live (the registry's
// `live_models`), never listed in the catalog. It is ONE row; its pane takes a model name or id.
// Everything here is pure -- what the row is, what a typed text matches, how a model reads --
// and keyed on the registry field, never on a provider's id.
import { REGISTRY, providerDef, providerLabel } from '../../providers/registry'
import type { ActingKey, LiveModel } from '../../providers/types'
import { rosterUnserved } from '../runnableRuntimes'
import { splitTyped, typedIdError } from './typedId'
import type { ModelSelection } from './types'

/** The gateways a picker offers: live and shown. */
export const gatewayProviders = (): string[] => REGISTRY.filter(p => p.live_models && !p.hidden).map(p => p.id)
const isGateway = (provider: string) => { const def = providerDef(provider); return !!def?.live_models && !def.hidden }

export const gatewayKey = (provider: string) => `g:${provider}`
export const gatewayOfKey = (key: string | null): string | null => (key?.startsWith('g:') ? key.slice(2) : null)

/** A gateway model's stored id (`openrouter/anthropic/claude-x`) from its own, and back. */
export const storedId = (provider: string, id: string) => `${provider}/${id}`

/** The gateway and the model's own id a selection names, or null when it names none: a stored
 *  `<gateway>/<vendor>/<model>`, or an agent's pair (`provider` + the gateway's own id). */
export function gatewayPick(value: ModelSelection): { provider: string; id: string } | null {
  if (value.provider && isGateway(value.provider)) {
    const own = splitTyped(value.model)
    if (own?.provider === value.provider) return own
    return splitTyped(storedId(value.provider, value.model))
  }
  const t = splitTyped(value.model)
  return t && isGateway(t.provider) ? t : null
}

/** Whether `text` can be used as typed: a well-formed `vendor/model` that fits the store. The
 *  shape is the catalog's (`splitTyped`), never restated here. */
export const isExactId = (provider: string, text: string): boolean => {
  const id = text.trim()
  return !!splitTyped(storedId(provider, id)) && typedIdError(id, provider) === null
}

/** `anthropic/claude-x:free` → vendor `anthropic`, model `claude-x:free`. */
export function idParts(id: string): { vendor: string; model: string } {
  const at = id.indexOf('/')
  return at < 0 ? { vendor: '', model: id } : { vendor: id.slice(0, at), model: id.slice(at + 1) }
}

/** What `text` names on this gateway: itself, or -- typed as it is stored, `<gateway>/<vendor>/<model>`
 *  -- the id under that one prefix. An id the gateway's own list holds is itself (its own
 *  `<gateway>/auto`); no more than the one prefix ever comes off. */
export function ownId(provider: string, text: string, models: readonly LiveModel[] = []): string {
  const id = text.trim()
  if (!id.startsWith(`${provider}/`) || models.some(m => m.id === id)) return id
  const rest = id.slice(provider.length + 1)
  return isExactId(provider, rest) ? rest : id
}

/** The models `text` finds, best first: every word must be in the id, the name or the vendor.
 *  The id itself (with or without its vendor), then a model that starts with the text, an id that
 *  does, an id that holds it, and the rest (found by name or vendor) -- each group in the
 *  listing's own order (newest first). */
export function rankMatches(models: readonly LiveModel[], text: string): LiveModel[] {
  const q = text.trim().toLowerCase()
  const words = q.split(/\s+/).filter(Boolean)
  if (!words.length) return []
  const score = (m: LiveModel) => {
    const id = m.id.toLowerCase()
    const model = idParts(id).model
    if (id === q || model === q) return 0
    if (model.startsWith(q)) return 1
    if (id.startsWith(q)) return 2
    return id.includes(q) ? 3 : 4
  }
  return models
    .filter(m => { const hay = `${m.id} ${m.name} ${m.vendor}`.toLowerCase(); return words.every(w => hay.includes(w)) })
    .map((m, i) => ({ m, i, s: score(m) }))
    .sort((a, b) => a.s - b.s || a.i - b.i)
    .map(x => x.m)
}

const trimmed = (n: number, places: number) => String(Number(n.toFixed(places)))

/** `128k`, `1M`, `1.05M`; '' when the gateway named no number. */
export function contextShort(n: number | null | undefined): string {
  if (!n) return ''
  return n >= 1_000_000 ? `${trimmed(n / 1_000_000, 2)}M` : `${Math.round(n / 1000)}k`
}

const dollars = (n: number) => `$${trimmed(n, n < 0.1 ? 3 : 2)}`

/** `$0.6 / $2.2` (in / out, per million tokens), `Free`, or '' when no price is known. */
export function priceShort(m: Pick<LiveModel, 'price_in' | 'price_out' | 'free'>): string {
  if (m.free) return 'Free'
  if (m.price_in === null || m.price_out === null) return ''
  return `${dollars(m.price_in)} / ${dollars(m.price_out)}`
}

/** `128k · $0.6 / $2.2`. */
export const metaLine = (m: LiveModel): string => [contextShort(m.context), priceShort(m)].filter(Boolean).join(' · ')

/** `via OpenRouter`, and the closed picker's `claude-x · via OpenRouter`. */
export const viaLabel = (provider: string) => `via ${providerLabel(provider)}`
export const gatewayLabel = (provider: string, id: string) => `${idParts(id).model} · ${viaLabel(provider)}`

/** How a stored model id reads wherever it is shown as text: a gateway's as the closed picker
 *  says it (`claude-x · via OpenRouter`; `provider` for an agent's pair), any other id as it is.
 *  THE one label: every surface that names a model it has no catalog row for goes through it. */
export function modelIdLabel(model: string, provider?: string): string {
  const pick = gatewayPick({ model, provider })
  return pick ? gatewayLabel(pick.provider, pick.id) : model
}

/** Whose key pays, in words: "your own key", "Acme’s key", "this project’s key". */
export function keyWords(key: ActingKey | null | undefined, workspace: string): string {
  if (key?.whose === 'mine') return 'your own key'
  if (key?.whose === 'project') return 'this project’s key'
  return workspace ? `${workspace}’s key` : 'the workspace’s key'
}

/** A key's last four characters, as every line shows it (`··abcd`); '' when none is shown. */
export const keyTail = (key: ActingKey | null | undefined) => (key?.tail ? `··${key.tail.slice(-4)}` : '')

/** What the gateway's one row is here. `off`: this surface cannot run its models (`reason`).
 *  `wait`: the surface has not said yet whether it can -- not offered, and nothing is wrong. */
export type GatewayState = 'ok' | 'none' | 'bad' | 'off' | 'wait'
export const NOT_HERE = 'Not available here yet'

/** The same answers every vendor's rows are gated on: the surface's runtimes (a gateway is
 *  named there by its own id, as the server's roster does), whose key the surface may spend,
 *  and whether a login of it acts here -- plus the one a gateway adds, its key refused. */
export function gatewayState(provider: string, on: {
  connected: boolean
  blocked?: string
  runnableRuntimes?: string[]
  key?: ActingKey | null
}): { state: GatewayState; reason: string } {
  if (on.runnableRuntimes && !on.runnableRuntimes.includes(provider)) {
    return rosterUnserved(on.runnableRuntimes) ? { state: 'wait', reason: '' } : { state: 'off', reason: NOT_HERE }
  }
  if (on.blocked) return { state: 'off', reason: on.blocked }
  if (!on.connected) return { state: 'none', reason: 'Not connected' }
  if (on.key?.refused) return { state: 'bad', reason: 'Key refused' }
  return { state: 'ok', reason: '' }
}

/** What the closed picker says of a pick whose gateway cannot run it ('' while that is unknown). */
export function triggerProblem(provider: string, state: GatewayState): string {
  const name = providerLabel(provider)
  return state === 'none' ? `${name} not connected` : state === 'bad' ? `${name} key refused`
    : state === 'off' ? `${name} not available here` : ''
}

/** The row's words: the gateway's name, or where a search that names no gateway may go. */
export function rowText(provider: string, query: string): { text: string; carries: boolean } {
  const q = query.trim()
  const name = providerLabel(provider)
  const named = q.toLowerCase().split(/\s+/).filter(Boolean).every(w => name.toLowerCase().includes(w))
  return named ? { text: name, carries: false } : { text: `Find “${q}” on ${name}`, carries: true }
}
