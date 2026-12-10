// The words for how much setup asks (R439), and for how a run that went further on its own
// ends: Auto / Manual, a card closed unanswered, a run that only partly came up, a run Varic
// stopped at a limit, a cause it named. Split from `setupConversation.ts` at the 500-line wall.
//
// React-free leaf with type-only imports, so the node test runner executes the real code.
import type { Autonomy, SetupStopReport } from '../../../services/devtoolsService/setupTypes'

export const AUTONOMY_LABEL = 'How much setup asks'

/** Manual first: it is the default. */
export const AUTONOMY_ITEMS: Array<{ value: Autonomy; label: string }> = [
  { value: 'manual', label: 'Manual' },
  { value: 'auto', label: 'Auto' },
]

export const AUTONOMY_HINT: Record<Autonomy, string> = {
  manual: 'Asks before anything that touches your machine: containers, ports, installs.',
  auto: 'Goes ahead without asking. Still asks before deleting data and for secrets.',
}

/** On a box the same control, worded for it: the sandbox is thrown away, so Manual asks only
 *  what its safety check holds back, and Auto skips those. */
export const BOX_AUTONOMY_HINT: Record<Autonomy, string> = {
  manual: 'Asks before deleting data, for secrets, and before any step the worker’s safety check holds back.',
  auto: 'Goes ahead without asking on its worker. Still asks before deleting data and for secrets.',
}

export function autonomyHint(v: Autonomy, isLocal: boolean): string {
  return (isLocal ? AUTONOMY_HINT : BOX_AUTONOMY_HINT)[v]
}

/** Said to a screen reader on every switch. */
export function autonomyAnnounce(v: Autonomy): string {
  return v === 'auto'
    ? 'Auto on — setup won’t ask except before deleting data.'
    : 'Manual on — setup asks before it goes ahead.'
}

/** The switch did not save: the control went back, and this says so. `tried` is what failed. */
export function autonomyFailed(tried: Autonomy): string {
  return tried === 'auto' ? 'Couldn’t switch to Auto — still Manual.' : 'Couldn’t switch to Manual — still Auto.'
}

export function autonomyOf(v: unknown): Autonomy {
  return v === 'auto' ? 'auto' : 'manual'
}

/** A question the run withdrew when it finished before anyone answered it. */
export const CLOSED_ASK = 'Closed — setup finished before this was answered.'
/** The same, when the run ended because someone pressed Stop. */
export const CLOSED_ASK_STOPPED = 'Closed — setup was stopped before this was answered.'

export const PARTIAL_TITLE = 'It starts — but not all of it'

/** The partial band's body, from the server's own reason: what never ran, or what was only
 *  reached. Nothing is saved from a run like this. */
export function partialBody(whyPartial: string): string {
  const why = whyPartial.replace(/^It starts, but /, '').replace(/\.$/, '')
  return why ? `Not up: ${why}. Nothing is saved.` : 'Not all of it came up. Nothing is saved.'
}

/** A partial that is about a part not running, not a made-up value: the band shows. */
export function partlyUp(whyPartial: string): boolean {
  return /never ran|exited \(code|checked the login page only/.test(whyPartial)
}

export const STOP_CAPTION = 'It stops here so it doesn’t loop.'

export function stopTitle(r: SetupStopReport): string {
  if (r.kind === 'blocked') return 'Setup can’t finish this here'
  const tries = r.tries ?? r.tried.length
  const used = r.minutes ? `, ${r.minutes} min used` : ''
  return r.step ? `Setup stopped — ${tries} tries on ${r.step}${used}` : `Setup stopped${used ? ` —${used.slice(1)}` : ''}`
}

/** What failed, then one dash line per attempt, the cause, how production does it, what is
 *  different here, then the one thing to do (R745). */
export function stopDetail(r: SetupStopReport): string {
  const tried = r.tried.length ? `\nTried:\n${r.tried.map(t => `- ${t}`).join('\n')}` : ''
  const cause = r.cause && r.cause !== r.failed ? `\nWhy: ${r.cause}` : ''
  const prod = r.production ? `\nProduction: ${r.production}` : ''
  const here = r.differs?.length ? `\nDifferent here:\n${r.differs.map(d => `- ${d}`).join('\n')}` : ''
  return `${r.failed || r.why}${tried}${cause}${prod}${here}\nYou do: ${r.you_do}`
}

/** Only Varic's own limit stops so it doesn't loop; a named block says nothing of the kind. */
export function stopCaption(r: SetupStopReport): string | undefined {
  return r.kind === 'blocked' ? undefined : STOP_CAPTION
}

/** The runbook names the test login setup made (`make_login.RUNBOOK_LINE`); never its value. */
export const TEST_LOGIN_USER = 'SETUP_TEST_USER'
export const TEST_LOGIN_PASSWORD = 'SETUP_TEST_PASSWORD'
export const TEST_LOGIN_NOTE = `Password saved as project secret ${TEST_LOGIN_PASSWORD}.`

export function hasTestLogin(runbook: string): boolean {
  return runbook.includes(`$${TEST_LOGIN_USER}`)
}
