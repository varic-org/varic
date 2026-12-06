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
  /** A gateway: its models are typed and looked up live at this address, never listed in the
   *  catalog. Null for a provider whose models the catalog lists. */
  live_models: string | null
  /** Where a person browses a gateway's models and their IDs; the picker's pane links it. */
  models_page: string | null
  methods: ProviderMethod[]
}

/** Where providers are connected: a project, a workspace (its team on the Varic server; just
 *  me on this computer in the desktop app), or a project not yet created (`local`: it will run
 *  on this computer). */
export type ProviderScope = { projectId: number } | { workspaceId: number } | { local: boolean }

/** Whose API key work in a scope would spend: the team's, mine on this computer or the
 *  project's own (null: none). `tail`: its recognisable ends, null for a team key spent through
 *  Varic and for a sign-in. `refused`: its vendor's last check of it said no. */
export interface ActingKey {
  whose: 'team' | 'mine' | 'project' | null
  tail: string | null
  refused: boolean
}

export interface ScopedProvider {
  id: ProviderId
  label: string
  /** The methods this scope may connect it with. */
  methods: MethodKind[]
  /** A login of it acts here. Absent for a project not yet created. */
  connected?: boolean
  /** Absent for a provider no key connects, and for a project not yet created. */
  key?: ActingKey | null
}

/** One model a gateway serves now (`GET /providers/{id}/models/`): `id` is the gateway's own
 *  (`anthropic/claude-sonnet-4.5`); prices are dollars per million tokens, null when unknown. */
export interface LiveModel {
  id: string
  name: string
  vendor: string
  context: number | null
  price_in: number | null
  price_out: number | null
  free: boolean
}

export interface LiveModels {
  models: LiveModel[]
  /** `unavailable`: the gateway could not be read and nothing was kept. */
  source: 'live' | 'cache' | 'unavailable'
  fetched_at: string | null
}

/** A model the workspace ran work on (`GET /providers/{id}/used/`), newest first. */
export interface UsedModel { id: string; last_used_at: string }

export interface ProvidersView {
  scope: 'team' | 'just_me' | 'project' | ''
  /** The desktop app: the hosted workspace whose team key this computer spends; null elsewhere. */
  team_workspace?: { id: number; name: string } | null
  providers: ScopedProvider[]
}
