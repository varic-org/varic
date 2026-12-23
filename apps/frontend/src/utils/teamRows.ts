// Which page this is and what it draws, and what a page was asked to open. Import-free.
//
// Run: npm test -w apps/frontend  (test/team_rows.test.mjs)

/** `app`: the desktop app's own page. `cloudWindow`: the hosted page inside the app's window.
 *  `web`: a browser on the Varic server. */
export type Where = 'app' | 'cloudWindow' | 'web'

/** `mine`: a personal workspace, on this computer. */
export interface Groups { mine: boolean }

export function groupsFor(where: Where): Groups {
  return { mine: where === 'app' }
}

/** What the app asked the hosted page to open: a team agent (at one of its runs, `turn`), or the
 *  new-team-agent form (on a ready-made agent's setup, `template`). */
export function hostedAsk(search: string): { newTeam: boolean; agent: number | null; turn: number | null; template: string | null } {
  const q = new URLSearchParams(search)
  const id = Number(q.get('agent'))
  const turn = Number(q.get('turn'))
  const newTeam = q.get('new') === 'team'
  const agent = Number.isSafeInteger(id) && id > 0 ? id : null
  return {
    newTeam,
    agent,
    turn: agent !== null && Number.isSafeInteger(turn) && turn > 0 ? turn : null,
    template: newTeam ? q.get('template') || null : null,
  }
}
