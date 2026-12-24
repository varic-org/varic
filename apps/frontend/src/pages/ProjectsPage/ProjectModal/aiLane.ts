// Which providers the chosen AI needs, and what the Configure step says about them.
//
// A REACT-FREE LEAF like `stepGate.ts`: the wrong answer here renders perfectly — a warning about
// a provider the project does not use, or none about one it does.
//
// Run: npm test -w apps/frontend  (test/project_step_gate.test.mjs)
import { gatewayPick } from '../../../components/ModelPicker/gateway'
import { PROVIDERS, providerDef, providerLabel, providerMethod } from '../../../providers/registry'

/** The providers of the chosen AI that hold credentials: its one provider, none while nothing
 *  is chosen or for a server the user runs. */
export function laneKinds(providers: string[]): string[] {
  return providers.filter(p => providerDef(p) && !providerMethod(p, 'server'))
}

/** The providers the form holds no credential for, by the provider names it will deliver. */
export function missingLanes(lanes: string[], delivered: ReadonlySet<string>): string[] {
  return lanes.filter(p => !delivered.has(p))
}

/** The vendors a create will have a credential for: what the form delivers, Claude when its
 *  choice is covered, and every key the workspace already holds (a project inherits those, so
 *  "isn't connected yet" about them is false). */
export function connectedVendors(delivering: string[], claudeDelivers: boolean, workspaceHeld: string[]): Set<string> {
  const out = new Set(delivering)
  if (claudeDelivers) out.add('anthropic')
  for (const p of workspaceHeld) if (p !== 'anthropic' && p !== 'subscription') out.add(p)
  return out
}

export const CHOOSE_AI = 'Choose which AI builds this project.'

/** A model server the user runs. Chosen, Create sends the model Test server answered on
 *  (`endpoint/<name>`) and stores the server on the project right after. */
export const MY_MODEL = 'endpoint'
const MY_MODEL_ITEM = {
  value: MY_MODEL,
  label: providerLabel(MY_MODEL),
  subtext: providerMethod(MY_MODEL, 'server')?.blurb ?? '',
}

/** A vendor whose models the catalog lists. */
const vendors = () => PROVIDERS.filter(p => !p.live_models && p.id !== MY_MODEL)
/** A gateway: a provider whose models are typed in the one model picker (the registry's
 *  `live_models`), never listed in the catalog. */
const gateways = () => PROVIDERS.filter(p => p.live_models)
export const picksModel = (choice: string): boolean => gateways().some(p => p.id === choice)

/** The model picked for `choice`, '' while none is or it was picked for another gateway. */
export const modelOn = (choice: string, model: string): string =>
  (picksModel(choice) && gatewayPick({ model })?.provider === choice ? model : '')

interface Row { id: string; provider?: string; tier?: string }

/** The model a vendor's field opens on: its balanced (`mid`) catalog row, else its first. */
export function startingModel(rows: Row[], provider: string): string {
  const own = rows.filter(m => m.provider === provider)
  return (own.find(m => m.tier === 'mid') ?? own[0])?.id ?? ''
}

/** The model Create sends for `choice`: My model's tested one, a gateway's picked one, a vendor's
 *  picked catalog row. '' while there is none. */
export function chosenModel(choice: string, served: string, picked: string, rows: Row[]): string {
  if (choice === MY_MODEL) return served ? `${MY_MODEL}/${served}` : ''
  if (picksModel(choice)) return modelOn(choice, picked)
  return rows.some(m => m.id === picked && m.provider === choice) ? picked : ''
}

export interface AiItem { value: string; label: string; subtext: string; connected: boolean }

/** The picker's list: the vendors and the gateways -- what is connected first, the rest after,
 *  each group in registry order -- then "My model" (after the vendors a returning user expects). */
export function aiItems(connected: ReadonlySet<string>): AiItem[] {
  const all = [...vendors(), ...gateways()]
    .map(p => ({ value: p.id, label: p.label, subtext: p.methods[0]?.blurb ?? '', connected: connected.has(p.id) }))
  return [...all.filter(v => v.connected), ...all.filter(v => !v.connected), { ...MY_MODEL_ITEM, connected: true }]
}

/** What the picker follows until the person chooses: the first connected vendor, else the first
 *  connected gateway. */
export function followed(connected: ReadonlySet<string>): string | undefined {
  return vendors().find(p => connected.has(p.id))?.id ?? gateways().find(p => connected.has(p.id))?.id
}

/** The one sentence under the step about the AI choice, or null when there is nothing to say.
 *  `needsModel`: the chosen gateway's name while its model is not picked -- Create is held. */
export function accessNotice(a: { choice: string; listFailed: boolean; missing: string[]; needsModel?: string }): string | null {
  // Create is held on this one (`stepGate.ts`); the other only warns.
  if (!a.choice) return CHOOSE_AI
  if (a.listFailed && !picksModel(a.choice) && a.choice !== MY_MODEL) {
    return 'The list of models didn’t load. Close this dialog and open it again.'
  }
  if (a.needsModel) {
    return a.missing.length ? `${a.needsModel} isn’t connected yet. Connect it below, then choose its model.`
      : `Choose the ${a.needsModel} model that builds this project.`
  }
  if (a.missing.length === 0) return null
  const [verb, it] = a.missing.length > 1 ? ['aren’t', 'them'] : ['isn’t', 'it']
  return `${a.missing.join(' and ')} ${verb} connected yet. You can still create the project, but nothing `
    + `will run until you connect ${it} in Settings → AI providers.`
}
