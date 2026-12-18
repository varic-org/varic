// What the top bar's "Setup repo" control says, and whether it says anything at all.
//
// This is the whole entry point to "How to run this project" — the icon rail no longer
// carries one — so three things about it are load-bearing and none of them is visible in a
// screenshot:
//
//   1. IT RENDERS NOTHING WHEN VARIC CANNOT RUN THE PROJECT. A cloud project, or a local
//      one with no checkout, cannot be set up from here at all. A permanent red warning
//      about something the user has no way to act on is a nag, not a signal.
//   2. GREEN MEANS IT IS RUNNING NOW, NOT THAT A FILE EXISTS. This was wrong in the first
//      version and showed up immediately: a SECOND project pointed at the same
//      repo read the same `setup.varic.json`, saw `verified: ok`, and showed a green tick it
//      had never earned. The recipe lives with the repo, so finding one is real information —
//      but "somebody once proved this" and "this is working right now" are different facts,
//      and painting them the same colour is the exact false green this whole feature exists
//      to prevent. Green now requires the always-on health check to pass as well. A recipe
//      that exists but is not currently running is NEUTRAL: known, not proven, not broken.
//   2b. THE DOT IS BINARY — green or red, nothing else. Green when the project is answering
//      right now; red every other resting state. The NUANCE lives in the words, not in a
//      third colour: "knows how to run this, but it is not running now" is a sentence a
//      person can act on, where a grey dot is one they have to interpret. Amber is the
//      spinner only, while something is actually happening.
//      AMENDED for a plane with no health check. Where nothing is ever meant to stay up —
//      a cloud project's sandbox is destroyed at the end of every run — red would mean
//      "should be running and is not", which is false by construction, and green is
//      unreachable. Those states take tone `none`: no colour claim at all, and the sentence
//      carries the whole meaning. The binary still holds wherever it is meaningful — green
//      ONLY when the project is answering right now, red ONLY when something went wrong.
//   3. EVERY STATE CARRIES WORDS. A coloured tick alone is colour-only signalling, which
//      is unreadable to a third of the people who will look at it.
//
// React-free leaf with type-only imports, so the node runner executes the real thing.

import type { ThreadState } from './setupThread'
import type { SetupStatus } from '../../../services/devtoolsService/setupTypes'

export type RunRepoKind =
  | 'hidden'
  | 'running'
  | 'needs-you'
  /** Nobody spoke to it for 30 minutes: saved its place, a message picks it up. No colour. */
  | 'paused'
  | 'failed'
  /** The last run hit the sandbox's wall, not the project's. No colour: not a failure. */
  | 'blocked'
  /** Verified AND answering right now. The only green. */
  | 'ready'
  /** A recipe is recorded, but the project is not up. Known, not proven, not broken. */
  | 'known'
  | 'never'

/** Which glyph sits before the label. Named by meaning, not by lucide's export. */
export type RunRepoGlyph = 'dot' | 'spinner'

/** The semantic token family the pill is painted in. `.subtle` is the ground, `.solid` the
 *  glyph and the short state label — never a sentence (sentences take `fg.default`). */
export type RunRepoTone = 'none' | 'success' | 'danger' | 'warning'

export interface RunRepoView {
  kind: RunRepoKind
  /** '' only when hidden. Every visible state says "Setup repo" — one action, one name, so
   *  what you pressed and what you got match. The state is the dot and the sentence. */
  label: string
  glyph: RunRepoGlyph
  tone: RunRepoTone
  /** Always the page, in every visible state. It is a button and it opens the thing it
   *  names — a control that sometimes navigates and sometimes opens a popover makes the
   *  person guess which one they are about to get. */
  opens: 'nothing' | 'tab'
  /** The accessible name, and the tooltip: the same sentence in both, so what a screen
   *  reader hears and what a mouse user reads are not two different products. */
  name: string
}

const HIDDEN: RunRepoView = {
  kind: 'hidden', label: '', glyph: 'dot', tone: 'none', opens: 'nothing', name: '',
}

/** The one label. It names an action, because the control is a button that starts one. */
const LABEL = 'Setup repo'

/** A session still open after a turn that ended blocked: `last_attempt` only lands when it ends. */
function openBlocked(status: SetupStatus): boolean {
  if (!status.running) return false
  const verdict = (status.transcript ?? []).filter(e => e.kind === 'verdict').pop()
  return Boolean(verdict && verdict.kind === 'verdict' && verdict.blocked_by)
}

/**
 * The served status decides this, not a thread running in the tab beside it: the control
 * exists for the case where nobody is looking at that tab.
 *
 * ORDER IS THE DECISION. The live states are checked first, because "it needs you right
 * now" outranks "the recipe on disk is stale", and a run in flight outranks whatever the
 * last one concluded.
 */
export function runRepoState(status: SetupStatus | null, thread: ThreadState): RunRepoView {
  // Null is the pre-load state, and it is deliberately hidden rather than optimistic: a
  // control that appears green and then turns red a moment later taught the user nothing.
  if (!status || status.supported === false) return HIDDEN

  if (thread.phase === 'needs-you' || status.state === 'waiting_for_you') {
    return {
      kind: 'needs-you',
      label: LABEL,
      glyph: 'dot',
      tone: 'warning',
      opens: 'tab',
      name: 'Setup repo — waiting for your answer',
    }
  }
  // Paused over a setup that worked is not "paused": the conversation went quiet, the result
  // stands. It falls through to the verdict below (`restingOnSuccess`). A cloud project has no
  // recipe: its proof is a finished last attempt with a runbook (a verified run rests at once).
  const worked = thread.verified || status.recipe?.verified.status === 'ok'
    || (status.last_attempt?.state === 'done' && Boolean(status.runbook))
  if ((thread.phase === 'paused' || status.state === 'paused') && !worked) {
    return {
      kind: 'paused',
      label: LABEL,
      glyph: 'dot',
      tone: 'none',
      opens: 'tab',
      name: 'Setup repo — paused; send a message to continue',
    }
  }
  // A queued press holds the run slot before any box has the work: not running yet. And a
  // session left open after its verdict (`done`) is the person's move: no spinner over it.
  if (status.running && !status.queued && (status.state ?? 'working') === 'working') {
    return {
      kind: 'running',
      label: LABEL,
      glyph: 'spinner',
      tone: 'warning',
      opens: 'tab',
      // ONLY the sentence splits. An auto run is still a run — same spinner, same amber,
      // same page behind it — and a 'running-auto' KIND would ripple into every exhaustive
      // switch over RunRepoKind to buy one string and zero behaviours. What changes is what
      // a person needs to know: nobody pressed anything, so this is varic's doing. No
      // duration here either; the page says how long, and a tooltip cannot tick.
      // On a plane that keeps no transcript there is no `auto` to split on — nothing starts
      // a run there unasked — and what the person needs instead is WHERE it is happening.
      name: status.can_stop === false || status.sandboxed
        ? 'Setup repo — varic is working this out in a sandbox'
        : status.running_origin === 'auto'
          ? 'Setup repo — varic is setting this up on its own'
          : 'Setup repo — setting up, in progress',
    }
  }

  const verified = status.recipe?.verified.status
  // BLOCKED IS NOT FAILED. The sandbox's egress allowlist refusing a host is a limit of the
  // deployment, and the next run hits the identical wall — red would say "you broke it"
  // about a thing nobody can fix from here. Checked before `failed`, because a blocked row
  // IS a failed row with one more bit on it.
  if (openBlocked(status)) {
    return {
      kind: 'blocked',
      label: LABEL,
      glyph: 'dot',
      tone: 'none',
      opens: 'tab',
      name: 'Setup repo — blocked, needs a change only you can make',
    }
  }
  if (status.last_attempt?.state === 'failed' && status.last_attempt.blocked) {
    return {
      kind: 'blocked',
      label: LABEL,
      glyph: 'dot',
      tone: 'none',
      opens: 'tab',
      name: 'Setup repo — the sandbox couldn’t reach something this project needs',
    }
  }
  // `last_attempt` is the only one of these three a cloud project can ever produce: it
  // returns `recipe: null`, and the control is handed `emptyThread()` (it exists for the case
  // where nobody is looking at the tab), so both of the others are unreachable there. Without
  // it a failed cloud run showed as `known` — "varic has worked out how to run this" — behind
  // a runbook an earlier run left, hiding the failure completely. It is correct on local too.
  if (verified === 'failed' || thread.phase === 'failed' || status.last_attempt?.state === 'failed') {
    return {
      kind: 'failed',
      label: LABEL,
      glyph: 'dot',
      tone: 'danger',
      opens: 'tab',
      name: 'Setup repo — the last setup didn’t finish',
    }
  }
  // A v2 project leaves `recipe` null and records a RUNBOOK instead, so keying only off
  // `verified` sent every v2 project -- including a teammate's fresh clone with a perfectly
  // good recipe committed in it -- down to "varic doesn't know how to run this project yet".
  // The bar was describing the shape of the storage, not what varic knows.
  const knows = verified === 'ok' || Boolean(status.runbook)
  if (knows) {
    // The health check is the difference between "this runs" and "a file says it once did".
    // It evaluates the end predicate and starts nothing, so it is cheap enough to be the
    // thing the colour depends on.
    if (status.healthy) {
      return {
        kind: 'ready',
        label: LABEL,
        glyph: 'dot',
        tone: 'success',
        opens: 'tab',
        name: 'Setup repo — this project is running',
      }
    }
    // NOT RED WHERE NOTHING WAS EVER MEANT TO STAY UP. `healthy` is null by construction on
    // a plane whose sandbox is destroyed at the end of every run, so "but it is not running
    // now" states a fault about the ordinary resting state of every project there. Rule 2b's
    // amendment: no colour claim, and the sentence carries all of it.
    // `healthy: null` is the server saying the same of this plane without a sandbox: nothing
    // stays up once the session is closed (a project on this computer, served by the backend).
    if (status.can_stop === false || status.sandboxed || status.healthy === null) {
      return {
        kind: 'known',
        label: LABEL,
        glyph: 'dot',
        tone: 'none',
        opens: 'tab',
        name: 'Setup repo — varic has worked out how to run this',
      }
    }
    return {
      kind: 'known',
      label: LABEL,
      glyph: 'dot',
      tone: 'danger',
      opens: 'tab',
      name: 'Setup repo — varic knows how to run this, but it is not running now',
    }
  }
  // No recipe and no runbook, or a recipe nothing has ever verified. All the same fact to
  // the person
  // looking at the bar: varic cannot start this project. A recorded-but-unproven recipe is
  // not knowledge, and saying it is would be the one lie this surface must never tell.
  return {
    kind: 'never',
    label: LABEL,
    glyph: 'dot',
    tone: 'danger',
    opens: 'tab',
    name: 'Setup repo — varic doesn’t know how to run this project yet',
  }
}
