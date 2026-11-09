// Where a run looks for a model key, in the words the app shows. A local project: its own key
// (on this computer), then "just me" keys on this computer, then the workspace's team key —
// which never leaves the Varic server: the call goes through it. A cloud project: its own,
// then the team's. Nothing found: the work waits. There is no platform key behind these.
// React-free: test/key_lookup.test.mjs runs it.

export type KeySource = 'project' | 'workspace' | 'team'

const teamOf = (ws: string) => (ws ? `${ws}'s team key` : 'The team key')

/** The one line shown where the acting key is the team's, spent through the Varic server. */
export function teamNote(source: KeySource | undefined, ws: string, server = false): string {
  return source === 'team' ? `Using ${ws ? `${ws}'s` : 'the'} team ${server ? 'server' : 'key'} through Varic` : ''
}

/** The lookup, first match wins. */
export function lookupSteps(isLocal: boolean, ws: string): string[] {
  return isLocal
    ? ['This project (stays on this computer)', 'Just me, on this computer', `${teamOf(ws)}, through Varic`, 'Waits']
    : ['This project', teamOf(ws), 'Waits']
}

export interface SourceLabel { label: string; blocked?: string }

/** The model picker's group per provider: whose key pays, and — for the team's while the Varic
 *  server cannot be reached (`teamOnline` false) — why its models cannot be picked now.
 *  `hosted`: the web, which has no just-me step, so a `workspace` key there is the team's.
 *  `held`: on the desktop, what this computer holds — a key, the Claude subscription, the
 *  ChatGPT sign-in. The last two are not in `key_sources`, and they are just me, never the team. */
export function sourceLabels(
  sources: Record<string, KeySource>, ws: string, teamOnline: boolean,
  { hosted = false, held = [] }: { hosted?: boolean; held?: string[] | null } = {},
): Record<string, SourceLabel> {
  if (hosted) {
    return Object.fromEntries(Object.entries(sources).map(([p, s]) => [p, { label: s === 'project' ? 'This project' : `${ws || 'The'} team` }]))
  }
  const team = `${ws || 'The'} team (through Varic)`
  const offline = `Needs ${ws ? `${ws}’s` : 'the'} team key — Varic can’t reach your server right now.`
  const mine: Record<string, KeySource> = { ...sources }
  for (const p of held ?? []) if (mine[p] !== 'project') mine[p] = 'workspace'
  return Object.fromEntries(Object.entries(mine).map(([provider, source]) => [provider,
    source === 'team' ? { label: team, ...(teamOnline ? {} : { blocked: offline }) }
      : { label: source === 'workspace' ? 'Just me' : 'This project' }]))
}

/** The picker's key for the team's My model server: its rows are labelled apart from mine. */
export const TEAM_SERVER = 'endpoint:team'

/** Which source labels a row: the team's server for a row it serves, else the row's provider. */
export const sourceKey = (m: { provider: string; source?: string }): string => (m.source === 'team' ? TEAM_SERVER : m.provider)

/** The sources with the team's My model in them. The server's own `key_sources` never name it
 *  (the team pass carries the server apart from the keys), so the shell's read of the team's
 *  server (`teamHolds`) adds it — as the team's, never "Just me". This computer's own server,
 *  already a source or held here, wins. */
export function withTeamServer(sources: Record<string, KeySource>, teamHolds: boolean): Record<string, KeySource> {
  return teamHolds ? { ...sources, [TEAM_SERVER]: 'team' } : sources
}

/** The providers the composer may send on: what this computer or project holds, plus what the
 *  team's key covers. null / undefined (not answered, or the read failed) pass through; sources
 *  not answered yet (null) is not answered either. */
export function withTeam(connected: string[] | null | undefined, sources: Record<string, KeySource> | null): string[] | null | undefined {
  if (!connected) return connected
  if (!sources) return null
  // The team's server makes My model sendable: its rows run on it.
  const team = [...new Set(Object.keys(sources).filter(p => sources[p] === 'team').map(p => (p === TEAM_SERVER ? 'endpoint' : p)))]
    .filter(p => !connected.includes(p))
  return team.length ? [...connected, ...team] : connected
}
