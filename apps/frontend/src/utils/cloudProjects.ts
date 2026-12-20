// Project-card helpers and the desktop page's door to the Varic server (apps/desktop): the
// hosted swap and the one sentence to show when it did not happen.
// Import-free.
//
// Run: npm test -w apps/frontend  (test/cloud_projects.test.mjs)

/** Where a project's credentials are kept: its Integrations. */
export const credentialsPath = (id: number): string => `/devtools?project_id=${id}&tab=integrations&section=github`

/** The look the local page is in, handed to the hosted page so the swap does not change it:
 *  `vt` = light | dark, `vp` = the palette (`data-palette`). Read and stripped before first
 *  paint by `index.html`; a value it does not know is ignored there. */
export interface Look { theme?: string | null; palette?: string | null }

export function withLook(path: string, look: Look): string {
  const [rest, hash = ''] = path.split('#')
  const add = [look.theme ? `vt=${encodeURIComponent(look.theme)}` : '', look.palette ? `vp=${encodeURIComponent(look.palette)}` : '']
    .filter(Boolean).join('&')
  if (!add) return path
  return `${rest}${rest.includes('?') ? '&' : '?'}${add}${hash && `#${hash}`}`
}

/** The look of THIS page, off <html>: next-themes' class and the shell's palette attribute. */
export function currentLook(root: { classList: { contains: (c: string) => boolean }; getAttribute: (n: string) => string | null }): Look {
  return { theme: root.classList.contains('dark') ? 'dark' : 'light', palette: root.getAttribute('data-palette') }
}

const OPEN_FAILED = 'The project could not be opened.'

type Opener = (path: string) => Promise<{ ok: boolean; error?: string }>

/** Swap to the hosted side at `path`. Resolves '' when it did, else the one sentence to show. */
export async function openCloud(open: Opener, path: string): Promise<string> {
  try {
    const res = await open(path)
    return res.ok ? '' : res.error || OPEN_FAILED
  } catch {
    return OPEN_FAILED
  }
}

export type CardAction = 'edit' | 'credentials' | 'delete'

/** A project card's ⋮ menu, in order. `owner` false is a project shared WITH this user, which
 *  only its owner changes. */
export function projectMenu(owner: boolean): CardAction[] {
  return owner ? ['edit', 'credentials', 'delete'] : []
}

/** What a deleted project's agents do: go with it, or stay in the workspace with no project. */
export type AgentsChoice = 'delete' | 'detach'

/** A delete's answer: '' when it was made, else the sentence; `agents` non-null when the server
 *  asks what to do with the project's agents first (their names, when it gave them). */
export interface Removal { sentence: string; agents: string[] | null }

/** The card's line naming the project's agents (R576), or '' with none or from a server
 *  that does not list them. */
export function agentsLine(project: { card_agents?: string[] }): string {
  return project.card_agents?.length ? `Agents: ${project.card_agents.join(', ')}` : ''
}

/** The delete dialog's agents question, asked up front off the list row (`ProjectOut.agents`),
 *  so Delete is one dialog. Null with none, or from a server that does not list them: its 409
 *  still asks (`agentsAsked`). */
export function agentsUpFront(project: { name: string; agents?: string[] }): Removal | null {
  if (!project.agents?.length) return null
  return {
    sentence: `"${project.name}" has agents. Delete them with it, or keep them in the workspace without a project.`,
    agents: project.agents,
  }
}

/** A local delete the server refused (409) because the project has agents: the ask, else null. */
export function agentsAsked(e: unknown): Removal | null {
  const res = (e as { response?: { status?: number; data?: { detail?: string; agents?: { name: string }[] } } })?.response
  const agents = res?.data?.agents
  if (res?.status !== 409 || !Array.isArray(agents)) return null
  return { sentence: res.data?.detail ?? '', agents: agents.map(a => a.name) }
}
