// What this surface says about a run IT HAS NO STREAM FOR.
//
// Split out of `setupCopy` at the section banner that file already carried, when the ceiling
// made one of them give. The seam is the real one: every sentence here is a claim about work
// NOBODY WATCHED, which is exactly the set of sentences a screenshot of this page can never
// check — and the reason they are asserted in `setup_thread.test.mjs` instead.
//
// A CAPTURE OUTLIVES ITS WATCHER. Switching DevTools tabs, closing the window, a wi-fi blip
// and a lid closing all leave the run going (`setup_session`: "A DISCONNECT IS NOT A STOP"),
// its claim stays with its worker, and a run that verifies with nobody there RECORDS ITSELF.
// So the surface says what one that already ended came to (lastAttemptLine), and that a Stop
// has to reach the server to mean anything (STOP_FAILED, STOPPING_NOTE).
//
// React-free leaf with type-only imports.

import type { SetupLastAttempt } from '../../../services/devtoolsService/setupTypes'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** 'just now' · '4 minutes ago' · '2 hours ago' · 'yesterday' · 'on 12 Sep'. '' when unknown.
 *
 *  MINUTES, NEVER SECONDS. A capture is minutes of work with nothing to watch, and a counter
 *  ticking up beside zero visible progress reads as a stall meter — which is the one thing
 *  this run is not. The granularity is the message.
 *
 *  `now` is passed in rather than read here so every phrase in one paint agrees, and so the
 *  caller owns the clock: this is a pure function of the two, and it is the page's job
 *  (`useSetupStatus`) to move `now` on while a phrase built from it is on screen. */
export function agoPhrase(iso: string | undefined, now: number): string {
  if (!iso) return ''
  const then = Date.parse(iso)
  if (Number.isNaN(then)) return ''
  const s = Math.max(0, Math.round((now - then) / 1000))
  if (s < 60) return 'just now'
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} minute${m === 1 ? '' : 's'} ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} hour${h === 1 ? '' : 's'} ago`
  if (h < 48) return 'yesterday'
  const d = new Date(then)
  return `on ${d.getDate()} ${MONTHS[d.getMonth()]}`
}

/** Said once, in both places, and never softened into a promise of a log somewhere. */
export const NO_TRANSCRIPT =
  'Nothing was recorded, and nothing from that run was kept: that sentence is all there is.'

/** What happened last time, when last time produced nothing — a third paragraph under the
 *  off-card's own body, never a replacement for it: "varic doesn't know how to run this" is
 *  still the true headline.
 *
 *  A SKIP GETS NO AGO PHRASE. Nothing happened, so "20 minutes ago" would date an event that
 *  never occurred — and it gets no NO_TRANSCRIPT either, because there was no run to say was
 *  not kept. The stored reason goes in WHOLE, as its own sentence: the orchestrator writes
 *  sentences (`setup_session._sentence`) precisely so this never has to reformat one.
 *
 *  A STOP IS SOMETHING THE PERSON DID, whoever started the run. The auto-try is varic's; the
 *  ending is theirs, and only a press on Stop can produce this state at all — a closed tab
 *  no longer can. Its reason is the ONE reason dropped rather than rendered: `stopped` is
 *  written with the constant `setup_session.STOPPED`, "Varic stopped setting this project up
 *  because you pressed Stop.", which is the sentence the head clause has just said. */
export function lastAttemptLine(a: SetupLastAttempt | undefined, now: number): string {
  // 'running' belongs to the running card above, not to a line about the last attempt.
  if (!a || a.state === 'done' || a.state === 'running') return ''
  const when = agoPhrase(a.at, now)
  const ago = when ? ` ${when}` : ''
  if (a.state === 'skipped') {
    return ['Varic didn’t try this.', a.reason].filter(Boolean).join(' ')
  }
  if (a.state === 'stopped') return `You stopped this${ago}. ${NO_TRANSCRIPT}`
  // An empty origin is a row from before origin was recorded — and the only path that wrote
  // those was the button, so "You ran this" is true of them.
  const head = a.origin === 'auto'
    ? `Varic tried this on its own${ago}.`
    : `You ran this${ago}.`
  return [head, a.reason, NO_TRANSCRIPT].filter(Boolean).join(' ')
}

/** RED IS ONLY FOR A RUN THAT WENT WRONG. A skip is the person's own choice or a fact about
 *  the project, and a stop is a decision they made — painting either one red says "you broke
 *  it" about something nobody broke. Same law as `runTraceSteps`. A `blocked` failure is the
 *  sandbox's wall, not the project's, and takes the same muted road. */
export function lastAttemptTone(a: SetupLastAttempt | undefined): 'danger' | 'muted' {
  return a?.state === 'failed' && !a.blocked ? 'danger' : 'muted'
}

/** A press made before the box connected (R425). Nothing runs yet, so no spinner and no Stop. */
export const SETUP_QUEUED = 'Setup queued. It starts when your worker connects.'

/** THE BRAKE. On a run this tab has no stream for, the control is Stop — not a disabled
 *  'Setting up…'.
 *
 *  That placeholder was written when an unwatched run could not be stopped, and it outlived
 *  the fact: a capture started by the create-time auto-try, or by another window, or by this
 *  tab before a stall, is spending on a model right now, and the one thing on screen for it
 *  was a dead button. The case where varic spends unasked is exactly the case that needs a
 *  brake, and a disabled button in front of it is the wrong answer. */
export const STOP_LABEL = 'Stop'
export const STOP_NAME = 'Stop setup'

/** The brake's words: Stop while a turn works; once it is the person's move, the same press
 *  ends the open session (and the servers it started). */
export function stopControl(working: boolean): { label: string; name: string } {
  return working
    ? { label: STOP_LABEL, name: STOP_NAME }
    : { label: 'End session', name: 'End the setup session — it stops what it started' }
}

/** What Stop SAYS IT DID, said after the press and kept until the status poll says the run
 *  has actually ended.
 *
 *  A stop is cooperative: it lands at the next command boundary, so a run in the middle of an
 *  install goes on for as long as that install takes. Flipping the page to "stopped" the
 *  moment the request returned would be the same lie in a new place — the run would still be
 *  spending behind a page that said it was over. */
export const STOPPING_NOTE =
  'Varic is stopping this run. A stop lands between commands, so it finishes the one it is ' +
  'on first — this page says so when it has actually stopped.'

/** The same, for whichever kind of run is going.
 *
 *  A STOPPED REPLAY LEAVES THE APP UP, and this is the only place that fact can reach the
 *  person who stopped it from here. The server's own sentence
 *  (`setup_replay.STOPPED_REPLAY`) rides the replay's terminal frame — which goes to the
 *  window that was streaming it, and that is precisely NOT this one. A stopped capture says
 *  nothing of the kind, because it worked in a throwaway worktree and tore its services
 *  down on the way out. */
export function stoppingNote(kind?: string, sandboxed = false): string {
  // A box interrupts the command in flight; a laptop lets it finish.
  if (sandboxed && kind !== 'replay') {
    return 'Varic is stopping this run and cuts short the command it is on — this page says so ' +
      'when it has actually stopped.'
  }
  if (kind !== 'replay') return STOPPING_NOTE
  return `${STOPPING_NOTE} Anything it already started — dev servers, containers, ` +
    'databases — keeps running on your machine.'
}

/** Stop asked the server and the server never answered. THE STREAM IS LEFT OPEN when this is
 *  shown, because aborting it stops nothing now: the run would carry on with the page looking
 *  as though it had ended, which is the one outcome a Stop button may never produce. */
export const STOP_FAILED =
  'Varic could not reach the setup run to stop it, so it is still going. Try Stop again.'
