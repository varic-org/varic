// ─── the harness vocabulary (split out of HarnessSection.tsx) ─────────────────
// The crew and what each agent falls back to, the runtimes a run can execute, the
// draft shape a save sends, and the credential-warning derivation. A LEAF: it imports
// nothing from the harness family, so the three modules sharing it cannot form a cycle.

import { defaultEffort } from '../../../components/ModelPicker'
import { TICKET_RUN_RUNTIMES } from '../../../components/runnableRuntimes'
import { REGISTRY, providerLabel } from '../../../providers/registry'
import { serverId, withShortNames } from '../../../components/ModelPicker/shortName'
import { modelIdLabel } from '../../../components/ModelPicker/gateway'
import type { Harness, HarnessAgentKey, HarnessInput, HarnessModel } from '../../../services/devtoolsService'

interface AgentDef {
  key: HarnessAgentKey
  name: string
  role: string
  always: boolean
  /** Which harness-level model this agent falls back to when unpinned. It is the
      ONLY thing that groups the list: 'review' agents are exactly the ones
      review_model feeds, which is why the review picker can sit at the head of
      their group instead of floating in a card of its own with no agent behind
      it. Also drives the inherit label, replacing a key === 'auditor' ternary. */
  inherits: 'review' | 'scan'
}

const AGENTS: AgentDef[] = [
  { key: 'sherlock', name: 'sherlock', role: 'Pre-maps the codebase before work starts', always: false, inherits: 'review' },
  { key: 'bughunter', name: 'bughunter', role: 'Reviews every change — tests & edge cases', always: true, inherits: 'review' },
  { key: 'architect', name: 'architect', role: 'Final architectural sign-off', always: false, inherits: 'review' },
  // The rulebook scan. It always ran on a hardcoded model, so the one stage that
  // reads your WHOLE codebase was the one you could not choose a model for.
  // always:true because the scan has no enable flag anywhere (Draft, Harness,
  // save payload) — an enabled checkbox here was a silent no-op that absorbed
  // clicks and snapped back checked. Only the MODEL is a real choice.
  { key: 'auditor', name: 'auditor', role: 'Scans the repo to write its rulebook — on a model we pick', always: true, inherits: 'scan' },
]

function agentEnabled(h: { premap_enabled: boolean; arch_review_enabled: boolean }, key: HarnessAgentKey): boolean {
  if (key === 'sherlock') return h.premap_enabled
  if (key === 'architect') return h.arch_review_enabled
  return true // bughunter + auditor are always on
}

function modelName(models: HarnessModel[], id: string): string {
  // A server's model by its short name, full where two on one server read alike (`withShortNames`).
  const model = withShortNames(models).find(m => m.id === id)
  return model ? model.name : serverId(id) ?? modelIdLabel(id)
}

// The badge names a provider the way the connect flow does (the registry's label), and lists
// them in the registry's order.
const vendorName = providerLabel
const ORDER = REGISTRY.map(p => p.id as string)

// Providers this harness runs on but the account holds no credential for.
// undefined connectedProviders (status loading/failed) → [] — never accuse
// while the answer is unknown; models with no catalog provider are skipped.
/** Every vendor a harness's enabled models need. */
function harnessProviders(models: HarnessModel[], h: Harness): string[] {
  const modelIds = new Set<string>()
  modelIds.add(h.worker_model)
  modelIds.add(h.review_model)
  for (const agent of AGENTS) {
    const override = h.agent_models[agent.key]
    if (agentEnabled(h, agent.key) && override) modelIds.add(override)
  }
  return [...new Set(Array.from(modelIds)
    .map(id => models.find(m => m.id === id)?.provider)
    .filter((provider): provider is string => !!provider))]
}

function missingProviders(models: HarnessModel[], h: Harness, connectedProviders?: string[]): string[] {
  if (!connectedProviders) return []
  return harnessProviders(models, h).filter(provider => !connectedProviders.includes(provider))
    .sort((a, b) => {
      const ai = ORDER.indexOf(a)
      const bi = ORDER.indexOf(b)
      if (ai === -1 && bi === -1) return 0
      if (ai === -1) return 1
      if (bi === -1) return -1
      return ai - bi
    })
}

/** Whether `h` can run on what is held: every model it names is a held provider's. False while
 *  what is held is unknown. */
function runsOnHeld(models: HarnessModel[], h: Harness, connectedProviders?: string[]): boolean {
  return !!connectedProviders && missingProviders(models, h, connectedProviders).length === 0
}

/** The team's chooser LEADS with "New harness": the team has made none, and no built-in runs on
 *  what it holds (a provider with no built-in harness, whichever it is). */
function leadsWithNew(models: HarnessModel[], harnesses: Harness[], connectedProviders?: string[]): boolean {
  return !!connectedProviders && !harnesses.some(h => !h.is_builtin)
    && !harnesses.some(h => h.is_builtin && h.listed !== false && runsOnHeld(models, h, connectedProviders))
}

/** The model a new harness starts every role on: the first one a HELD provider lists that a role
 *  can run on now. '' when it holds none with a listed model (a gateway's are typed in the
 *  picker), so the roles are the person's to pick. What is held unknown: the catalog's first. */
function firstHeldModel(models: HarnessModel[], connectedProviders?: string[]): string {
  if (!connectedProviders) return models[0]?.id ?? ''
  const ready = (m: HarnessModel) => !(m.capabilities ?? []).some(c => c === 'untested' || c === 'embedding')
  return models.find(m => !!m.provider && connectedProviders.includes(m.provider) && ready(m))?.id ?? ''
}

interface Draft {
  id: string | null // null = creating
  name: string
  description: string
  worker_model: string
  review_model: string
  // '' = no effort set (the model runs on its own default) — mirrors the wire,
  // where '' clears a stored value.
  worker_effort: string
  review_effort: string
  premap_enabled: boolean
  arch_review_enabled: boolean
  agent_models: Partial<Record<HarnessAgentKey, string>>
  readOnly: boolean
}

// Draft state holds exactly what save will send. A stored effort the model's
// CURRENT ladder no longer contains used to be snapped only in the picker's
// display while the stale value rode the save payload into a 400 — so snap it
// here, in the draft: set-but-stale goes to the ladder's default (the intent
// "an effort was chosen" survives the ladder change); unset stays unset
// ('' = no runtime flag, rendered unarmed by the picker). Model CHANGES need no
// pass — the picker's pick() only ever emits an effort from the new ladder.
function normalizeEffort(models: HarnessModel[], modelId: string, effort: string): string {
  if (!effort) return ''
  const levels = models.find(m => m.id === modelId)?.reasoning_levels ?? []
  if (levels.includes(effort)) return effort
  return defaultEffort(levels) ?? ''
}

function draftFromHarness(models: HarnessModel[], h: Harness, opts: { duplicate?: boolean } = {}): Draft {
  return {
    id: opts.duplicate ? null : h.id,
    name: opts.duplicate ? `${h.name} (copy)` : h.name,
    description: h.description,
    worker_model: h.worker_model,
    review_model: h.review_model,
    worker_effort: normalizeEffort(models, h.worker_model, h.worker_effort ?? ''),
    review_effort: normalizeEffort(models, h.review_model, h.review_effort ?? ''),
    premap_enabled: h.premap_enabled,
    arch_review_enabled: h.arch_review_enabled,
    agent_models: { ...h.agent_models },
    readOnly: opts.duplicate ? false : h.is_builtin,
  }
}

// What a harness SLOT may hold: every runtime a ticket runs, the project's own server included
// (pi runs it; setup and the rulebook scan read the writer and the auditor from here too).
const HARNESS_SLOT_RUNTIMES = TICKET_RUN_RUNTIMES

/** Whether a harness names a model on the project's own server, in any role. */
/** Whether Settings → AI offers "Use My model" (R579): the project has a tested server
 *  model and its AI is not already on that model. Other harnesses in the account that hold the
 *  server do not count — they are not this project's AI. */
function offersMyModel(served: HarnessModel | undefined, assigned: Pick<Harness, 'worker_model'> | undefined): boolean {
  return !!served && assigned?.worker_model !== served.id
}

/** The first model on the project's own server that passed Test server and can chat: what
 *  "My model" builds a harness on. Undefined when there is none yet. */
function testedServerModel(models: HarnessModel[]): HarnessModel | undefined {
  return models.find(m => m.provider === 'endpoint'
    && !(m.capabilities ?? []).includes('untested') && !(m.capabilities ?? []).includes('embedding'))
}

/** A harness of the user's own already on this model: "My model" picks it rather than make a
 *  second one, wherever it is offered (Settings → AI, the create wizard and its retries). */
function ownHarnessOn<H extends Pick<Harness, 'is_builtin' | 'worker_model'>>(harnesses: H[], modelId: string): H | undefined {
  return harnesses.find(h => !h.is_builtin && h.worker_model === modelId)
}

/** "My model": the project's AI on its own server — the writer is the tested model and every
 *  other role starts on it too; each stays editable, like any provider's crew. The same harness
 *  for any provider with no built-in one, named for the provider its model id opens with
 *  (`endpoint/<name>`, a gateway's `<gateway>/<vendor>/<model>`). */
function myModelHarness(modelId: string, label: string): HarnessInput {
  const provider = REGISTRY.find(p => modelId.startsWith(`${p.id}/`))
  return {
    name: `${provider?.label ?? 'My model'} · ${label}`.slice(0, 100),
    description: provider?.live_models ? `Runs on the ${provider.label} model you chose.` : 'Runs on the model server you connected.',
    worker_model: modelId,
    review_model: modelId,
    worker_effort: '',
    review_effort: '',
    premap_enabled: true,
    arch_review_enabled: true,
    agent_models: Object.fromEntries(AGENTS.map(a => [a.key, modelId])),
  }
}

// Declarations that cross a module boundary are exported from a trailing block rather
// than by putting `export` on the declaration, so each body stays byte-identical to
// what the compiler-API guard captured. (WorkflowsTab/context.ts uses the same shape.)
// TICKET_RUN_RUNTIMES is re-exported rather than re-declared: this module is the
// harness vocabulary, and the editor reaches its roster through it — but the roster
// itself lives in components/runnableRuntimes.ts with the other four and is pinned
// against the server there.
export { AGENTS, agentEnabled, draftFromHarness, firstHeldModel, HARNESS_SLOT_RUNTIMES, harnessProviders, leadsWithNew, missingProviders, offersMyModel, modelName, myModelHarness, ownHarnessOn, testedServerModel, TICKET_RUN_RUNTIMES, vendorName }
export type { AgentDef, Draft }
