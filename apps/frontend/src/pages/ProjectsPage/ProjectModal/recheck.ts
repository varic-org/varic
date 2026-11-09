// What the Repository field's re-check control SAYS — a React-free leaf beside the field, the
// `githubStatus.ts` pattern, for the same reason: the wrong sentence here renders perfectly.
//
// WHY THERE IS A RE-CHECK AT ALL. There is no `installation` webhook. Nothing on GitHub's side
// ever tells this app that a repository was granted, so every list it draws is a pull, and the
// one it is showing is as old as the last time somebody asked. The ordinary journey is: open
// the wizard, fail to find the repo, go to github.com, grant it, come back — to the same stale
// list, with no control on the screen that could ask again. A remount was the only refresh.
//
// SO THE STAMP IS NOT DECORATION. A button that re-reads a list is only honest beside a
// sentence saying how old the list is; without it, "Check again" reads as though something were
// wrong rather than as the normal way this screen learns anything.
//
// Run: npm test -w apps/frontend  (test/github_recheck.test.mjs)

/** The button at rest, and the same button with a request in flight. Two constants because
 *  they are the two halves of one control and a test reads both. */
export const CHECK_LABEL = 'Check again'
export const CHECKING_LABEL = 'Checking…'

/**
 * THE LEAD-IN, and the reason the escape hatch was reshaped rather than relabelled.
 *
 * `MANAGE_REPOS` already named the job — *"Grant access to another repository…"* — and it is
 * pinned byte-for-byte by `github_manage_repos.test.mjs`, so nothing here touches its words.
 * What it lacked was the QUESTION it answers. A link under a list reads as another thing to
 * choose; a question with the link beside it reads as the way out of the list, which is the
 * Vercel "Missing Git repository? → …" shape and the thing people already recognise.
 */
export const MISSING_REPO = 'Missing a repository?'

/** The whole of the zero-repository state's sentence. NOT an empty picker: "no repositories
 *  match" over an empty list says the search was too narrow, when the truth is that the grant
 *  covers nothing at all and no amount of typing will change it. */
export const NO_REPOS = 'You granted Varic access to no repositories.'

const MIN = 60000
const HOUR = 3600000
const DAY = 86400000

/** Age in the terse spelling that fits beside a label. '' when nothing has been read yet —
 *  a stamp over a list that has never landed would be dating an empty screen. */
export function checkedStamp(checkedAt: number, now: number = Date.now()): string {
  if (!checkedAt) return ''
  const ms = Math.max(0, now - checkedAt)
  if (ms < MIN) return 'Checked just now'
  if (ms < HOUR) return `Checked ${Math.floor(ms / MIN)} min ago`
  if (ms < DAY) return `Checked ${Math.floor(ms / HOUR)} hr ago`
  return `Checked ${Math.floor(ms / DAY)} d ago`
}

/**
 * THE QUIET CONFIRMATION, and only when there IS something to confirm.
 *
 * 0 is '' rather than "no new repositories", which is the version that makes the button feel
 * broken: the list refreshed, the stamp moved, and nothing was missing — a banner saying so is
 * a second thing to read on every press. The refreshed stamp is the receipt.
 */
export function newRepoNotice(found: number): string {
  if (found < 1) return ''
  return found === 1 ? '1 new repository' : `${found} new repositories`
}

/** The age in prose, for the sentence that has to end in a full stop. */
function listAge(checkedAt: number, now: number): string {
  const ms = Math.max(0, now - checkedAt)
  if (ms < MIN) return 'less than a minute ago'
  const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'} ago`
  if (ms < HOUR) return plural(Math.floor(ms / MIN), 'minute')
  if (ms < DAY) return plural(Math.floor(ms / HOUR), 'hour')
  return plural(Math.floor(ms / DAY), 'day')
}

/**
 * WHAT A FAILED RE-CHECK SAYS, over a list that is still there.
 *
 * R299 in one sentence: a list that failed to refresh is not an account with no repositories.
 * The picker below this keeps working on what it already had, so the message names the AGE
 * rather than apologising — the only thing the user now has to decide is whether a list from
 * four minutes ago is good enough for what they are doing, and that is a question only they
 * can answer.
 */
export function staleNotice(checkedAt: number, now: number = Date.now()): string {
  if (!checkedAt) return 'We couldn’t reach GitHub. Try again in a moment.'
  return `We couldn’t reach GitHub. This list is from ${listAge(checkedAt, now)}.`
}
