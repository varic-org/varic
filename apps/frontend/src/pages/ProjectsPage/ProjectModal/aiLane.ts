// Which providers the chosen AI needs, and what the Configure step says about them.
//
// A REACT-FREE LEAF like `stepGate.ts`: the wrong answer here renders perfectly — a warning about
// a provider the project does not use, or none about one it does.
//
// Run: npm test -w apps/frontend  (test/project_step_gate.test.mjs)
import { providerDef, providerLabel, providerMethod } from '../../../providers/registry'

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

/** The one sentence under the step about the AI choice, or null when there is nothing to say. */
export function accessNotice(a: { harnessId: string; harnessesFailed: boolean; missing: string[] }): string | null {
  // Create is held on this one (`stepGate.ts`); the other only warns.
  if (!a.harnessId) {
    return a.harnessesFailed ? 'The list of AIs didn’t load. Close this dialog and open it again.' : CHOOSE_AI
  }
  if (a.missing.length === 0) return null
  const [verb, it] = a.missing.length > 1 ? ['aren’t', 'them'] : ['isn’t', 'it']
  return `${a.missing.join(' and ')} ${verb} connected yet. You can still create the project, but tickets `
    + `won’t run until you connect ${it} in Settings → AI providers.`
}
