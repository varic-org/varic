// "Use a model ID…": a model the list does not show yet, typed exactly, for a vendor that takes an
// API key. Never for a server the user runs — there only a model that passed Test server runs (D2).
// A wrong id is not caught here: it fails when it runs, with the provider's own error.
import type { CatalogModel } from '../modelCatalog'
import { ID_NAMESPACES, NAMESPACE_ID, TYPED_VENDORS, providerDef, providerVendor } from '../../providers/registry'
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

/** A vendor "Use a model ID…" offers: one with catalog models that takes an API key and is
 *  shown. Never the user's own server, never a gateway namespace (its ids are its own list's). */
const typedVendor = (p: string) => {
  const def = providerDef(p)
  return TYPED_VENDORS.includes(p) && !!def && !def.hidden && def.methods.some(m => m.kind === 'api_key')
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

/** The provider and its own id of a stored `<prefix>/<id>`, as the catalog's `typed()` reads it:
 *  a catalog vendor's id, or a gateway namespace's `<vendor>/<model>`. Null when `model` opens
 *  with neither. Parsing only: what "Use a model ID…" offers is `typedProviders`. */
export function splitTyped(model: string): { provider: string; id: string } | null {
  const at = model.indexOf('/')
  if (at <= 0) return null
  const provider = model.slice(0, at)
  const id = model.slice(at + 1)
  if (ID_NAMESPACES.includes(provider)) return NAMESPACE_ID.test(id) ? { provider, id } : null
  return id.trim() && TYPED_VENDORS.includes(provider) ? { provider, id } : null
}

/** The vendor and its own id of a stored id that was typed in "Use a model ID…": a typed
 *  vendor's, never a namespace's (it parses, but its ids come from its own list). */
export function typedPick(model: string): { provider: string; id: string } | null {
  const t = splitTyped(model)
  return t && typedVendor(t.provider) ? t : null
}
const wasTyped = (model: string) => !!typedPick(model)

/** A saved id no row holds that was never typed (a server gone, a model it no longer lists). */
export const isStale = (model: string, provider = '') =>
  !wasTyped(model) && !(provider && wasTyped(`${provider}/${model}`))
export const staleLabel = (model: string) => `No longer available · ${shortModelName(model)}`
export const STALE_DETAIL = 'This model isn’t offered by any connected provider anymore. Pick another.'

/** What the picker shows for a typed id: "gpt-5.7 · typed". */
export const typedLabel = (id: string) => `${id} · typed`
