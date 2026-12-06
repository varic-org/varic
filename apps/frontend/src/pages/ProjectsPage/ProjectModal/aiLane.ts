// Which providers the chosen AI needs, and what the Configure step says about them.
//
// A REACT-FREE LEAF like `stepGate.ts`: the wrong answer here renders perfectly — a warning about
// a provider the project does not use, or none about one it does.
//
// Run: npm test -w apps/frontend  (test/project_step_gate.test.mjs)
import { gatewayPick, idParts } from '../../../components/ModelPicker/gateway'
import { PROVIDERS, providerDef, providerLabel, providerMethod } from '../../../providers/registry'

/** The providers of the chosen AI that hold credentials, in registry order: one for a
 *  single-vendor AI, several for a mixed crew, none while nothing is chosen. */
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

/** THE AI CHOICE THAT IS NOT A HARNESS: a model server the user runs. Its value is the registry's
 *  id for it, which no built-in harness carries, so the picker can hold both in one list. Chosen,
 *  Create builds the endpoint harness on the tested model (`myModelHarness`: every role on it,
 *  each editable later) and stores the server on the project right after. */
export const MY_MODEL = 'endpoint'
export const MY_MODEL_ITEM = {
  value: MY_MODEL,
  label: providerLabel(MY_MODEL),
  subtext: providerMethod(MY_MODEL, 'server')?.blurb ?? '',
}

/** THE OTHER CHOICES THAT ARE NOT A HARNESS: a gateway -- a provider with no built-in harness
 *  whose models are typed in the one model picker (the registry's `live_models`). Its value is
 *  its registry id too; chosen, the wizard asks for its model and Create builds the person's
 *  harness on it, the way My model's is built on the tested one. */
const modelProviders = () => PROVIDERS.filter(p => p.live_models && !p.builtin)
export const picksModel = (choice: string): boolean => modelProviders().some(p => p.id === choice)

/** The model picked for `choice`, '' while none is or it was picked for another gateway. */
export const modelOn = (choice: string, model: string): string =>
  (picksModel(choice) && gatewayPick({ model })?.provider === choice ? model : '')

/** The model Create builds the harness on, for a choice that is a provider: My model's tested
 *  one or a gateway's picked one, with how it reads in the harness's name. Null: none yet. */
export function chosenModel(choice: string, served: string, picked: string): { id: string; label: string } | null {
  if (choice === MY_MODEL) return served ? { id: `${choice}/${served}`, label: served } : null
  const model = modelOn(choice, picked)
  const own = gatewayPick({ model })
  return own ? { id: model, label: idParts(own.id).model } : null
}

export interface AiItem { value: string; label: string; subtext: string; connected: boolean }
interface BuiltIn { id: string; name: string; description?: string; provider?: string }

/** The picker's list: the single-vendor AIs and the gateways -- what is connected first, the
 *  rest after, each group in its own order -- then "My model" (after the vendors a returning
 *  user expects, R549), then the mixed crews. */
export function aiItems(builtins: BuiltIn[], connected: ReadonlySet<string>, crewOf: (provider: string) => string | null): AiItem[] {
  const item = (b: BuiltIn): AiItem => ({
    value: b.id, label: b.name, subtext: crewOf(b.provider ?? '') ?? b.description ?? '',
    connected: !b.provider || connected.has(b.provider),
  })
  const vendors = [
    ...builtins.filter(b => b.provider).map(item),
    ...modelProviders().map(p => ({ value: p.id, label: p.label, subtext: p.methods[0]?.blurb ?? '', connected: connected.has(p.id) })),
  ]
  return [...vendors.filter(v => v.connected), ...vendors.filter(v => !v.connected),
    { ...MY_MODEL_ITEM, connected: true }, ...builtins.filter(b => !b.provider).map(item)]
}

/** What the picker follows until the person chooses: the first connected vendor's AI, else the
 *  first connected gateway. */
export function followed(builtins: BuiltIn[], connected: ReadonlySet<string>): string | undefined {
  return builtins.find(b => b.provider && connected.has(b.provider))?.id ?? modelProviders().find(p => connected.has(p.id))?.id
}

/** The one sentence under the step about the AI choice, or null when there is nothing to say.
 *  `needsModel`: the chosen gateway's name while its model is not picked -- Create is held. */
export function accessNotice(a: { harnessId: string; harnessesFailed: boolean; missing: string[]; needsModel?: string }): string | null {
  // Create is held on this one (`stepGate.ts`); the other only warns.
  if (!a.harnessId) {
    return a.harnessesFailed ? 'The list of AIs didn’t load. Close this dialog and open it again.' : CHOOSE_AI
  }
  if (a.needsModel) {
    return a.missing.length ? `${a.needsModel} isn’t connected yet. Connect it below, then choose its model.`
      : `Choose the ${a.needsModel} model that builds this project.`
  }
  if (a.missing.length === 0) return null
  const [verb, it] = a.missing.length > 1 ? ['aren’t', 'them'] : ['isn’t', 'it']
  return `${a.missing.join(' and ')} ${verb} connected yet. You can still create the project, but tickets `
    + `won’t run until you connect ${it} in Settings → AI providers.`
}
