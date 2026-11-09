// The provider registry's shapes. The data is `registry_gen.ts`, generated from the backend's
// one registry (services/backend/devtools/providers.py); the reads are `registry.ts`.
import type { ProviderId } from './registry_gen'

export type { ProviderId }

/** How a provider connects: an API key, a personal plan (a Claude subscription, a ChatGPT
 *  sign-in) or a server the user runs. */
export type MethodKind = 'api_key' | 'subscription' | 'chatgpt' | 'server'

export interface ProviderMethod {
  kind: MethodKind
  /** One person's plan: kept just me, on this computer, or by a local project — never the team's. */
  personal: boolean
  label: string
  /** The button that starts a personal plan's sign-in. */
  action?: string
  placeholder?: string
  /** Where a key is made. */
  url?: string
  /** A key's shape, loose on the suffix. */
  pattern?: string
  blurb: string
}

export interface ProviderDef {
  id: ProviderId
  /** The name every screen shows ("Claude", "OpenAI", "Gemini", "My model"). */
  label: string
  /** Who makes it, where models are grouped by maker ("Anthropic"). */
  vendor: string
  long_label: string
  /** The engine its models run on. */
  harness: 'claude' | 'codex' | 'pi'
  /** Its colour, a semantic token. */
  dot: string
  /** Its Integrations catalog id, if it has one. */
  integration: string | null
  proxy: string
  proxied: boolean
  builtin: string | null
  /** In the registry, offered nowhere yet. */
  hidden: boolean
  decides: { model: string; name: string; label: string; rank: number } | null
  methods: ProviderMethod[]
}

/** Where providers are connected: a project, a workspace (its team on the Varic server; just
 *  me on this computer in the desktop app), or a project not yet created (`local`: it will run
 *  on this computer). */
export type ProviderScope = { projectId: number } | { workspaceId: number } | { local: boolean }

export interface ScopedProvider {
  id: ProviderId
  label: string
  /** The methods this scope may connect it with. */
  methods: MethodKind[]
  /** A login of it acts here. Absent for a project not yet created. */
  connected?: boolean
}

export interface ProvidersView {
  scope: 'team' | 'just_me' | 'project' | ''
  providers: ScopedProvider[]
}
