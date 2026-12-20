// Where a run looks for a model key, in the words the app shows. A personal workspace: the
// project's own key, then the keys on this computer. A team workspace: the project's own, then
// the team's. Nothing found: the work waits. There is no platform key behind these.
// React-free: test/key_lookup.test.mjs runs it.

export type KeySource = 'project' | 'workspace'

/** The lookup, first match wins. */
export function lookupSteps(personal: boolean, ws: string): string[] {
  return personal
    ? ['This project (stays on this computer)', 'Just me, on this computer', 'Waits']
    : ['This project', ws ? `${ws}'s team key` : 'The team key', 'Waits']
}

export interface SourceLabel { label: string; blocked?: string }

/** The model picker's group per provider: whose key pays. `hosted`: a team workspace, where a
 *  `workspace` key is the team's. `held`: on the desktop, what this computer holds — a key,
 *  the Claude subscription, the ChatGPT sign-in; the last two are not in `key_sources`. */
export function sourceLabels(
  sources: Record<string, KeySource>,
  { hosted = false, held = [] }: { hosted?: boolean; held?: string[] | null } = {},
): Record<string, SourceLabel> {
  if (hosted) {
    return Object.fromEntries(Object.entries(sources).map(([p, s]) => [p, { label: s === 'project' ? 'This project' : 'The team' }]))
  }
  const mine: Record<string, KeySource> = { ...sources }
  for (const p of held ?? []) if (mine[p] !== 'project') mine[p] = 'workspace'
  return Object.fromEntries(Object.entries(mine).map(([p, s]) => [p, { label: s === 'workspace' ? 'Just me' : 'This project' }]))
}
