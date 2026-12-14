// A mixed workspace page (Agents, Settings › AI providers): the team's rows live on the Varic
// server, "just me" rows on this computer. Import-free: which groups a host draws, what the
// shell's read of the team rows draws, the hosted paths a team row opens, and what a hosted
// page was asked to open.
//
// Run: npm test -w apps/frontend  (test/team_rows.test.mjs)

/** `app`: the desktop app's own page. `cloudWindow`: the hosted page inside the app's window.
 *  `web`: a browser on the Varic server. */
export type Where = 'app' | 'cloudWindow' | 'web'

export interface Groups {
  /** The team's rows come through the shell (the app page) rather than from this server. */
  teamFromShell: boolean
  /** This computer's rows are drawn here. */
  mine: boolean
  /** One row, "On this computer ›", back to the app's own page. */
  mineLink: boolean
  /** A new agent asks where it runs: in the cloud, or on this computer. */
  ask: boolean
}

export function groupsFor(where: Where): Groups {
  if (where === 'app') return { teamFromShell: true, mine: true, mineLink: false, ask: true }
  return { teamFromShell: false, mine: false, mineLink: where === 'cloudWindow', ask: false }
}

export type TeamNoun = 'agents' | 'keys'
const OFFLINE: Record<TeamNoun, string> = {
  agents: 'Team agents appear when you’re back online.',
  keys: 'Team keys appear when you’re back online.',
}

export interface TeamAnswer { signedIn: boolean; rows?: unknown[]; data?: unknown; error?: string }

export type TeamState<R, D> =
  | { kind: 'none' }
  | { kind: 'loading' }
  | { kind: 'unavailable'; text: string; reason: string }
  | { kind: 'ready'; rows: R[]; data: D | null }

/** `undefined`: the read is in flight. `'none'`: this page has no shell to read through. An
 *  error outranks the rest: the server could not be asked, so "no team rows" would be a guess.
 *  Not signed in draws nothing — the shell is already putting its sign-in page over this one. */
export function teamState<R = unknown, D = unknown>(answer: TeamAnswer | null | undefined | 'none', noun: TeamNoun): TeamState<R, D> {
  if (answer === 'none') return { kind: 'none' }
  if (answer === undefined) return { kind: 'loading' }
  if (!answer || answer.error) return { kind: 'unavailable', text: OFFLINE[noun], reason: answer?.error ?? '' }
  if (!answer.signedIn) return { kind: 'loading' }
  return { kind: 'ready', rows: (Array.isArray(answer.rows) ? answer.rows : []) as R[], data: (answer.data ?? null) as D | null }
}

export const teamAgentPath = (id: number): string => `/devtools?tab=agents&agent=${id}`
export const NEW_TEAM_AGENT_PATH = '/devtools?tab=agents&new=team'
/** The mixed lists: inside the app's window the shell hands these back to the app's own page. */
export const MINE_PATH: Record<TeamNoun, string> = {
  agents: '/devtools?tab=agents',
  keys: '/devtools?tab=settings&section=providers',
}

/** The new-team-agent page, opened on a ready-made agent's setup when `template` is given. */
export const newTeamAgentPath = (template?: string | null): string =>
  template ? `${NEW_TEAM_AGENT_PATH}&template=${encodeURIComponent(template)}` : NEW_TEAM_AGENT_PATH

/** What the app asked the hosted page to open: a team agent, or the new-team-agent form (on a
 *  ready-made agent's setup, `template`). */
export function hostedAsk(search: string): { newTeam: boolean; agent: number | null; template: string | null } {
  const q = new URLSearchParams(search)
  const id = Number(q.get('agent'))
  const newTeam = q.get('new') === 'team'
  return {
    newTeam,
    agent: Number.isSafeInteger(id) && id > 0 ? id : null,
    template: newTeam ? q.get('template') || null : null,
  }
}
