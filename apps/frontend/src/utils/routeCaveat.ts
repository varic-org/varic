// The one caveat that has to cross a route change.
//
// A create whose token could not be sealed for next boot returns a SUCCESS with a
// footnote, and the very same call navigates into the new project — so the page that
// received the footnote unmounts before it can paint it. react-router's location state
// is the channel that survives that hop: ProjectsPage attaches it to the navigate,
// DevToolsPage reads it on arrival (useRouteCaveat) and clears the history entry.
//
// STATE, NOT THE URL, and for the exact reason deepLink.ts chose the opposite: a param
// "survives a reload and a trip through /login?next=", which is what an ask needs and
// the last thing a caveat needs. This one belongs to a single create; dying on reload
// is the feature. What it must not do is die on the navigation that produced it.
//
// A leaf: no react, no router, plain values in, plain values out — so the frontend's
// type-stripping test loader can actually execute it (test/projects_page_warning.test.mjs).

export const CREDENTIAL_CAVEAT = 'credentialCaveat'

/** Where a caveat is fixed. A caveat with no door (the runner did not start) names its own
 *  remedy in its sentence. */
export type CaveatDoor = 'providers' | 'environment' | 'integrations'

/** One create can leave more than one thing unfinished: a sentence each, and the pages that fix them. */
export interface CreateCaveat { parts: string[]; doors: CaveatDoor[] }

/** Key order is the order the buttons are drawn in. */
export const CAVEAT_DOORS: Record<CaveatDoor, { label: string; tab: 'settings' | 'integrations'; section: string }> = {
  providers: { label: 'Open AI providers', tab: 'settings', section: 'providers' },
  environment: { label: 'Open Environment', tab: 'settings', section: 'environment' },
  integrations: { label: 'Open Integrations', tab: 'integrations', section: 'github' },
}

const DOOR_ORDER = Object.keys(CAVEAT_DOORS) as CaveatDoor[]

function caveatOf(parts: unknown, doors: unknown): CreateCaveat | null {
  const said = (Array.isArray(parts) ? parts : [])
    .filter((p): p is string => typeof p === 'string' && p.trim() !== '')
  if (!said.length) return null
  const asked: unknown[] = Array.isArray(doors) ? doors : []
  return { parts: said, doors: DOOR_ORDER.filter(d => asked.includes(d)) }
}

/** Several caveats from one create, as one: every sentence, each door once. */
export function mergeCaveats(...caveats: (CreateCaveat | null | undefined)[]): CreateCaveat | null {
  return caveatOf(caveats.flatMap(c => c?.parts ?? []), caveats.flatMap(c => c?.doors ?? []))
}

/** GitHub could not be linked to a cloud project: fixed on Integrations. */
export function githubCaveat(sentence: string): CreateCaveat {
  return { parts: [sentence], doors: ['integrations'] }
}

/** The desktop shell's create warning. `kind` is absent from a shell older than the field, so
 *  the door is guessed from what the create sent: only a credential can fail to save. */
export function shellCaveat(warning: string | null | undefined, kind: string | undefined, sentCredential: boolean): CreateCaveat | null {
  if (!warning) return null
  const credential = kind === undefined ? sentCredential : kind === 'credential'
  return { parts: [warning], doors: credential ? ['providers'] : [] }
}

/** A new project's variables or vendor keys that the API did not store. */
export function extrasCaveat(envLost: boolean, keysLost: boolean): CreateCaveat | null {
  if (envLost && keysLost) {
    return {
      parts: ['The project was created, but its environment variables and provider keys were not saved. Add them in Settings.'],
      doors: ['providers', 'environment'],
    }
  }
  if (envLost) {
    return {
      parts: ['The project was created, but its environment variables were not saved. Add them in Settings → Environment.'],
      doors: ['environment'],
    }
  }
  if (keysLost) {
    return {
      parts: ['The project was created, but its provider keys were not saved. Add them in Settings → AI providers.'],
      doors: ['providers'],
    }
  }
  return null
}

/** "My model": the server the wizard tested could not be stored on the new project. Said with
 *  the server's own reason; the remedy is the project's Settings › AI, under My model. */
export function myModelCaveat(reason: string): CreateCaveat {
  return {
    parts: [`The project was created, but your model server wasn’t connected: ${reason} Connect it in the project’s Settings › AI, under My model.`],
    doors: [],
  }
}

/** The AI connected in the wizard was the workspace's to keep, and the workspace refused it: it
 *  went on the project instead (today's path), said with the server's own reason. */
export function workspaceScopeCaveat(reason: string): CreateCaveat {
  return { parts: [`Saved for this project only — the workspace write failed: ${reason}`], doors: ['providers'] }
}

/** The workspace's keys landed, but the AI chosen here could not become the workspace's default. */
export function workspaceAiCaveat(reason: string): CreateCaveat {
  return { parts: [`The workspace's AI wasn't set: ${reason} Choose it in Workspace settings → Harness.`], doors: [] }
}

/** The `state` to hand `navigate`. `null` rather than `undefined` when there is nothing
 *  to carry, so a clean create REPLACES whatever the entry was holding. */
export function credentialCaveatState(caveat?: CreateCaveat | null): Record<string, CreateCaveat> | null {
  const carried = mergeCaveats(caveat)
  return carried ? { [CREDENTIAL_CAVEAT]: carried } : null
}

/** What an arriving location's state says to render, if anything. State set by some
 *  other navigation, or lost to a reload, is not a caveat. A bare string is a caveat with
 *  no door: what this state held before it carried doors. */
export function readCredentialCaveat(state: unknown): CreateCaveat | null {
  if (!state || typeof state !== 'object') return null
  const value = (state as Record<string, unknown>)[CREDENTIAL_CAVEAT]
  if (typeof value === 'string') return caveatOf([value], [])
  if (!value || typeof value !== 'object') return null
  const { parts, doors } = value as Record<string, unknown>
  return caveatOf(parts, doors)
}
