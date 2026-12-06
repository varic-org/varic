// THE provider list of the app. Every screen that names, offers or colours a provider reads it
// here; a provider list written anywhere else fails `test/one_provider_registry.test.mjs`.
// The data is generated from the backend's registry, so a new provider is one entry there.
import { REGISTRY } from './registry_gen'
import type { MethodKind, ProviderDef, ProviderMethod, ProvidersView } from './types'

export { REGISTRY }
/** The prefixes a stored model id may open with, generated from the model catalog. */
export { ID_NAMESPACES, NAMESPACE_ID, TYPED_VENDORS } from './modelIds_gen'

/** Every provider a screen offers, in order. A `hidden` one stays out until it is switched on. */
export const PROVIDERS: ProviderDef[] = REGISTRY.filter(p => !p.hidden)

export const providerDef = (id: string): ProviderDef | undefined => REGISTRY.find(p => p.id === id)

const capital = (id: string) => id.charAt(0).toUpperCase() + id.slice(1)

/** "Claude", "OpenAI", "Gemini", "My model". */
export const providerLabel = (id: string): string => providerDef(id)?.label ?? capital(id)

/** Who makes it — how a model list groups ("Anthropic", "Google"). */
export const providerVendor = (id: string): string => providerDef(id)?.vendor ?? capital(id)

export const providerDot = (id: string): string => providerDef(id)?.dot ?? 'fg.muted'

export const providerMethod = (id: string, kind: MethodKind): ProviderMethod | undefined =>
  providerDef(id)?.methods.find(m => m.kind === kind)

/** The provider an Integrations catalog id stands for (`gemini` → `google`). */
export const providerOfIntegration = (integration: string): string | undefined =>
  REGISTRY.find(p => p.integration === integration)?.id

/** The Integrations ids whose accounts live in Settings → AI providers. */
export const PROVIDER_INTEGRATIONS: ReadonlySet<string> =
  new Set(REGISTRY.flatMap(p => (p.integration ? [p.integration] : [])))

/** A Claude subscription token, the shape `claude setup-token` prints. */
export const OAUTH_TOKEN_RE = /^sk-ant-oat[0-9A-Za-z_-]{8,}$/

const a = (word: string) => `${/^[AEIOU]/.test(word) ? 'an' : 'a'} ${word}`
const keyPrefix = (pattern: string) => /^\^([\w-]*)/.exec(pattern)?.[1] ?? ''

/** Why a pasted value is not this provider's API key, or null when it is. Named precisely: a
 *  subscription token, or another provider's key, says which. */
export function keyRejection(id: string, value: string): string | null {
  const own = providerMethod(id, 'api_key')?.pattern
  if (!own || new RegExp(own).test(value)) return null
  const vendor = providerVendor(id)
  if (OAUTH_TOKEN_RE.test(value)) return `That’s a Claude subscription token. Paste ${a(vendor)} API key here.`
  const other = REGISTRY.find(p => p.id !== id && keyPrefix(providerMethod(p.id, 'api_key')?.pattern ?? '')
    && new RegExp(providerMethod(p.id, 'api_key')!.pattern!).test(value))
  if (other) return `That’s ${a(other.vendor)} key. Paste ${a(vendor)} API key here.`
  const prefix = keyPrefix(own)
  return `That doesn’t look like ${a(vendor)} API key${prefix ? ` — it should start with ${prefix}` : ''}.`
}

/** The cards a connect surface draws for one scope: the server's answer for that scope (which
 *  providers, which methods), the user's own server first, then the vendors BY NAME so no
 *  vendor is first by choice (R585), with each
 *  provider's own facts. `only`: the
 *  dialog opened for one provider. A project not yet created cannot hold a ChatGPT sign-in —
 *  the sign-in lands on a record — so a draft is offered its key. */
export function scopedRows(view: ProvidersView, { only, draft }: { only?: string[]; draft?: boolean } = {}) {
  return view.providers.flatMap(p => {
    const def = providerDef(p.id)
    if (!def || def.hidden || (only && !only.includes(p.id))) return []
    return [{ def, methods: p.methods.filter(m => !(draft && m === 'chatgpt')), connected: !!p.connected }]
  }).sort((x, y) => Number(y.def.id === 'endpoint') - Number(x.def.id === 'endpoint')
    || x.def.label.localeCompare(y.def.label))
}

/** How Connect opens: on the API key wherever one is taken (every vendor takes one); a sign-in
 *  is one click away. */
export const firstMethod = (methods: MethodKind[]): MethodKind | null =>
  methods.includes('api_key') ? 'api_key' : methods[0] ?? null

/** What a provider's runs spend here (R585): its personal plan only when one is held — and, for
 *  Claude with a key beside it, chosen (`model_access`) — else the API key, the server's default.
 *  '' for a provider no key connects (a server the user runs). */
export function runsUse(def: ProviderDef, held: { plan: boolean; key: boolean },
  modelAccess?: string): 'Subscription' | 'API key' | '' {
  if (!def.methods.some(m => m.kind === 'api_key')) return ''
  if (!held.plan) return 'API key'
  if (held.key && def.id === 'anthropic') return modelAccess === 'subscription' ? 'Subscription' : 'API key'
  return 'Subscription'
}

/** A personal plan's names ("Claude subscription", "ChatGPT sign-in"): one person's sign-in,
 *  acting on this computer only — never sent to the Varic server, never used in the cloud. */
const PLANS = PROVIDERS.flatMap(p => p.methods.filter(m => m.personal).map(m => m.label))
export const SIGN_IN_CLOUD_NOTE = `${PLANS.join(' and ')} work only on this computer — use an API key for the cloud.`
export const SIGN_IN_HELP = 'Signs in this computer only. Never sent to the Varic server or used in the cloud.'

/** Said on a card whose personal plan this scope does not offer, so the card explains its own
 *  absence: a plan is one person's, kept just me on this computer or by a local project. `later`:
 *  a local project not created yet, which takes the sign-in once it exists. */
export function awayNote(def: ProviderDef, methods: MethodKind[], later = false): string {
  const plan = def.methods.find(m => m.personal && !methods.includes(m.kind))
  if (!plan) return ''
  return later
    ? `${plan.action ?? plan.label} in Settings → AI providers once the project exists, or paste an API key here.`
    : `${plan.action ?? plan.label} works only on this computer — use an API key for the cloud.`
}
