// "Use a model ID…": a model the list does not show yet, typed exactly, for a vendor that takes an
// API key. Never for a server the user runs — there only a model that passed Test server runs (D2).
// A wrong id is not caught here: it fails when it runs, with the provider's own error.
import type { CatalogModel } from '../modelCatalog'
import { providerDef, providerVendor } from '../../providers/registry'
import { shortModelName } from './shortName'

export const TYPED_KEY = 'typed'
export const TYPED_ROW = 'Use a model ID…'
/** The shortest limit any store of a model id has (chat's `model`, 100). */
export const MODEL_ID_MAX = 100

/** Why `id` cannot be a model id, or null when it can. Its length counts the vendor it is
 *  stored with (`typedModelId`). */
export function typedIdError(id: string, provider = ''): string | null {
  const v = id.trim()
  if (!v) return 'Type the model’s ID.'
  if (/\s/.test(v)) return 'A model ID has no spaces.'
  const max = MODEL_ID_MAX - (provider ? provider.length + 1 : 0)
  if (v.length > max) return `A model ID is at most ${max} characters.`
  return null
}

/** A vendor a typed id may name: one that takes an API key, never the user's own server. */
const typedVendor = (p: string) => {
  const def = providerDef(p)
  return !!def && !def.hidden && def.methods.some(m => m.kind === 'api_key')
}

/** The providers a typed id may name here: the vendors among `models` this surface can use,
 *  by name (no vendor first by choice). */
export function typedProviders(models: CatalogModel[], usable: (provider: string) => boolean): string[] {
  return [...new Set(models.map(m => m.provider))].filter(p => typedVendor(p) && usable(p))
    .sort((a, b) => providerVendor(a).localeCompare(providerVendor(b)))
}

/** A typed id is stored with its vendor, `openai/gpt-5.7`, the way `endpoint/<name>` names a
 *  model on the user's server: it always runs on that vendor, never one its shape suggests. */
export const typedModelId = (provider: string, id: string) => `${provider}/${id}`

/** The vendor and its own id of a stored typed id; null when `model` names no vendor first. */
export function splitTyped(model: string): { provider: string; id: string } | null {
  const at = model.indexOf('/')
  const provider = model.slice(0, at)
  const id = model.slice(at + 1)
  return at > 0 && id.trim() && typedVendor(provider) ? { provider, id } : null
}

/** A saved id no row holds that was never typed (a server gone, a model it no longer lists). */
export const isStale = (model: string, provider = '') =>
  !splitTyped(model) && !(provider && splitTyped(`${provider}/${model}`))
export const staleLabel = (model: string) => `No longer available · ${shortModelName(model)}`
export const STALE_DETAIL = 'This model isn’t offered by any connected provider anymore. Pick another.'

/** What the picker shows for a typed id: "gpt-5.7 · typed". */
export const typedLabel = (id: string) => `${id} · typed`
