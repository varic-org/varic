// Everything the "How to run" surface SAYS, and every shape it says it about, decided
// away from React so the node runner can execute it.
//
// The rule this file exists to hold: varic never claims more than it saw. A provenance
// line that says "verified" about a run that failed, a removal sheet that says "related
// resources" instead of naming the containers, a question rendered without the command
// that earned it — each one is a sentence the code can assert, and none of them is a
// sentence a screenshot can.
//
// What this surface says about a run it has NO STREAM FOR — one going on elsewhere, one that
// already ended — is the same rule applied to work nobody watched, and lives in
// `unwatchedCopy`. It left here when this file reached the 500-line ceiling.
//
// React-free leaf with type-only imports.

import type { TraceStep } from '../ChatTab/types'
import type {
  SetupLiveStatus, SetupRecipe, SetupReport, SetupStatus, SetupStep, StepResult,
} from '../../../services/devtoolsService/setupTypes'
import type { ThreadState } from './setupThread'

/** '41s' / '1m 04s'. Seconds are zero-padded past the minute so the column doesn't jump. */
export function formatSeconds(s: number): string {
  const whole = Math.max(0, Math.round(s))
  if (whole < 60) return `${whole}s`
  return `${Math.floor(whole / 60)}m ${String(whole % 60).padStart(2, '0')}s`
}

/** '(1m 04s)', or nothing at all when the stream never said how long it took. */
export function durationSuffix(s?: number): string | undefined {
  return s == null || s <= 0 ? undefined : `(${formatSeconds(s)})`
}

const ALL_STEPS = (recipe: SetupRecipe | null | undefined): SetupStep[] =>
  recipe ? [...recipe.system_steps, ...recipe.user_steps] : []

/** The command a step id stands for, or the id itself when nothing knows better. An id
 *  is never pretty, but it is true — inventing a friendly name for an unknown step is how
 *  a trace stops matching the thing it traces. */
/** A page the agent read (`read_url`): its step id is `read <url>`, drawn as "Read <url>". */
const READ = 'read '
const isRead = (id: string) => id.startsWith(READ)

export function stepLabel(recipe: SetupRecipe | null | undefined, id: string): string {
  const step = ALL_STEPS(recipe).find(s => s.id === id)
  if (step) return step.argv.join(' ')
  return isRead(id) ? `Read ${id.slice(READ.length)}` : id
}

/** The run turn's header: 'step 3 of 7 · 41s' live, '7 steps · 4m 12s' once it is over. */
export function runHeaderLabel(thread: ThreadState, elapsedS: number): string {
  const total = thread.report?.steps.length || thread.plannedSteps || thread.steps.length
  const time = elapsedS > 0 ? ` · ${formatSeconds(elapsedS)}` : ''
  if (thread.phase === 'running' || thread.phase === 'needs-you') {
    const at = Math.min(thread.steps.length || 1, total || 1)
    return total ? `step ${at} of ${total}${time}` : `working${time}`
  }
  if (!total) return `no steps${time}`
  return `${total} step${total === 1 ? '' : 's'}${time}`
}

/** One trace row per step of the run, in the order they happened.
 *
 *  THE STATE MAPPING IS THE POINT. A refusal and a question are not failures: `refused`
 *  means varic declined and printed the command instead, `needs_you` means it is waiting
 *  on a person. Painting either of them red turns "I need you" into "you broke it". */
/** Tagged onto the trace row of a command Auto ran without asking (R439). */
export const AUTO_SUFFIX = '— ran without asking (Auto)'

export function runTraceSteps(thread: ThreadState, recipe: SetupRecipe | null): TraceStep[] {
  const results: StepResult[] = thread.steps.length ? thread.steps : thread.report?.steps ?? []
  // The step id is the command cut at 80: the same cut marks the one Auto let through.
  const auto = new Set((thread.autoAllowed ?? []).map(a => a.name.slice(0, 80)))
  const rows: TraceStep[] = results.map(r => {
    const named = stepLabel(recipe ?? thread.recipe ?? null, r.id)
    const label = auto.has(r.id) ? `${named} ${AUTO_SUFFIX}` : named
    if (r.id === thread.currentStepId && thread.phase === 'running') {
      return { t: 'step', label, state: 'running', detail: r.reason }
    }
    if (r.refused) {
      // Muted like a stop, but it says what happened: varic refused it. "— stopped" read as
      // though a person had pressed Stop on it.
      // A refused read is an address varic will not fetch, not a command it will not run.
      return {
        t: 'step',
        label,
        state: 'stopped',
        stateSuffix: isRead(r.id) ? '— refused'
          : r.id.startsWith('write ') ? '— refused: varic won’t write this' : '— refused: varic won’t run this',
        detail: isRead(r.id) ? r.reason : r.output || r.reason,
      }
    }
    if (r.needs_you) {
      return { t: 'step', label: `${label} — waiting on you`, state: 'stopped', detail: r.reason }
    }
    const state: TraceStep['state'] = r.state === 'ok'
      ? 'done'
      : r.state === 'failed'
        ? 'failed'
        : r.state === 'skipped'
          ? 'skipped'
          : r.state === 'stopped'
            ? 'stopped'
            : 'running'
    return {
      t: 'step',
      label,
      state,
      // It ran and failed: "didn't finish" (the trace's default) read as though it hung.
      stateSuffix: state === 'failed' && typeof r.exit_code === 'number' ? `— failed (exit ${r.exit_code})` : undefined,
      detail: r.output || r.reason,
      durationSuffix: durationSuffix(r.duration_s),
    }
  })
  // Each retry sits after the steps that ran before it: the trace is the order things
  // happened, so a plan that worked on the third go reads as three goes.
  // Varic's own retry after its check failed is not the model changing its plan.
  const retry = (r: ThreadState['retries'][number]): TraceStep => ({
    t: 'step',
    label: r.action === 'correct_end_check'
      ? `The check didn’t pass, so setup tried again (attempt ${r.attempt})`
      : `Adjusted the plan and tried again (attempt ${r.attempt})`,
    state: 'done',
  })
  const out: TraceStep[] = []
  rows.forEach((row, i) => { out.push(...thread.retries.filter(r => r.at === i).map(retry), row) })
  return [...out, ...thread.retries.filter(r => r.at >= rows.length).map(retry)]
}

/** The scan turn's header while it is live: 'reading the repo · 12s'. Empty once the scan
 *  is over — the trace's own derived 'N steps' label is the better one then. */
export function scanHeaderLabel(thread: ThreadState, elapsedS: number): string {
  const time = elapsedS > 0 ? ` · ${formatSeconds(elapsedS)}` : ''
  if (thread.phase === 'scanning') return `reading the repo${time}`
  if (thread.phase === 'planning') return `working out the steps${time}`
  return ''
}

/** The line under the centred loader, before a single row has landed. It names the phase
 *  and NOTHING else — no percentage, no estimate, because neither one is known. */
export function scanPhaseLine(thread: ThreadState, doing = ''): string {
  if (doing) return `${doing}…`
  return thread.phase === 'planning' ? 'Working out the steps…' : 'Reading the repo…'
}


/** Stop ("End session") pressed on a setup that had already finished: still the person's act. */
export const SESSION_ENDED = 'You stopped setup. What it worked out is kept, and what it started has been stopped.'
/** What a stopped run says happened, and what it left behind.
 *
 *  The SERVER's sentence wins when there is one: a stopped replay had been starting the app,
 *  so it names the dev servers and containers still running — a fact only the server knows
 *  and the one a person needs before they go hunting for what is holding a port. The default
 *  is the capture's, for the stop this tab makes against its own stream, where there is no
 *  terminal frame to carry a sentence at all. */
export const NOT_STARTED = 'Setup hasn’t started yet: it starts once the branch question is answered.'
export function stoppedLine(thread: ThreadState, sandboxed = false): string {
  if (thread.stoppedNote) return thread.stoppedNote
  // A session closed AFTER its result is not a setup that was stopped: the result stands.
  if (thread.verified || thread.partial) return SESSION_ENDED
  // Varic stopped it (a runtime it cannot install, a limit): its own card says why, and
  // "you stopped" would blame the person for it.
  if (thread.stopReport || thread.blockedBy) return ''
  // Nothing ran: only the branch question was ever asked. There is no run to have stopped.
  const ran = thread.steps.length || thread.scanned.length || thread.commands.length || thread.runbook || thread.tools
  const branchOnly = [...thread.asks.map(a => a.id ?? ''), ...thread.folds.map(f => f.key)].some(id => id.startsWith('branch-'))
  if (!ran && branchOnly) return NOT_STARTED
  return sandboxed
    ? 'You stopped setup. Its sandbox is thrown away; the secrets you gave it and any runbook it saved are kept.'
    : 'You stopped setup. Anything it already did is still on your machine.'
}

/** The scan turn: what varic read, and what it found on the machine. Counts only — the
 *  probe reports how many, not which, and the rows say exactly that much. */
export function scanTraceSteps(thread: ThreadState): TraceStep[] {
  const rows: TraceStep[] = thread.scanned.map(line => ({ t: 'step', label: line, state: 'done' }))
  if (thread.units) {
    rows.push({
      t: 'step',
      // "Found" and not "there are": this is a fast pass over known manifest names, and a
      // folder it did not recognise is still runnable. The wording may not imply a survey.
      label: `Found ${thread.units} runnable folder${thread.units === 1 ? '' : 's'}`,
      state: 'done',
    })
  }
  if (thread.specs) {
    rows.push({
      t: 'step',
      label: `Read ${thread.specs} thing${thread.specs === 1 ? '' : 's'} the project already `
        + 'says about running itself',
      state: 'done',
    })
  }
  if (thread.tools) {
    rows.push({
      t: 'step',
      label: `Checked ${thread.tools} tool${thread.tools === 1 ? '' : 's'} on this machine`,
      state: 'done',
    })
  }
  if (thread.pins) {
    rows.push({
      t: 'step',
      label: `Read ${thread.pins} pinned version${thread.pins === 1 ? '' : 's'} out of the repo`,
      state: 'done',
    })
  }
  return rows
}

export interface PlanRow {
  id: string
  n: number
  cmd: string
  because: string
  /** 'asks first' / 'keeps running' / 'needs DATABASE_URL' — earned, never decorative. */
  flags: string[]
}

/** The proposed steps, numbered. A recipe only exists on a VERIFIED capture, so a plan
 *  card for a failed one is built from what the report saw run — fewer facts, no guesses. */
export function planRows(thread: ThreadState): PlanRow[] {
  const recipe = thread.recipe
  if (recipe) {
    return ALL_STEPS(recipe).map((s, i) => ({
      id: s.id,
      n: i + 1,
      cmd: s.argv.join(' '),
      because: s.because,
      flags: [
        ...(s.kind === 'service' ? ['keeps running'] : []),
        ...(s.env_names ?? []).map(n => `needs ${n}`),
      ],
    }))
  }
  // A failed capture has no recipe, but it DOES have the plan it proposed. Use it, so the
  // card shows the real commands and the model's own evidence. Falling back to step ids and
  // run outcomes put a sentence like "already true: node_modules exists" under the word
  // "because", which is a different fact wearing the same label.
  if (thread.plan.length) {
    return thread.plan.map((s, i) => ({
      id: s.id,
      n: i + 1,
      cmd: s.argv.join(' '),
      because: s.because,
      flags: [
        ...(s.kind === 'service' ? ['keeps running'] : []),
        ...(s.env_names ?? []).map((n: string) => `needs ${n}`),
      ],
    }))
  }
  const results = thread.report?.steps ?? thread.steps
  return results.map((r, i) => ({
    id: r.id,
    n: i + 1,
    cmd: r.id,
    because: r.reason ?? '',
    flags: r.refused ? ['varic won’t run this'] : r.needs_you ? ['asks first'] : [],
  }))
}

/** What the plan card's title promises about your machine. Two different promises, and
 *  the wrong one is a lie about where the work happens. */
export function planTitle(isLocal: boolean): string {
  return isLocal
    ? 'Your checkout and uncommitted work are untouched'
    : 'Nothing touches your machine'
}

/** The line under the recipe card's header. It states WHERE it was proven, WHO proved it
 *  and WHEN — and when it was never proven it says that instead of implying it was. */
export function provenance(
  recipe: SetupRecipe | null,
  isLocal: boolean,
  removedJustNow = false,
): string {
  if (!recipe) return 'Nothing recorded yet'
  const v = recipe.verified
  const where = isLocal ? 'Verified on this machine' : 'Verified in the cage'
  const head = v.status === 'ok' ? where : 'Not verified'
  const who = v.by ? ` · recorded by ${v.by}` : ' · recorded by you'
  const when = v.at ? ` · ${v.at}` : ''
  const reach = isLocal ? '' : ' · the whole workspace has it'
  return `${head}${who}${when}${reach}${removedJustNow ? ' · removed just now' : ''}`
}

/** The success card's eyebrow: what ran, how long it took, and what proved it. */
export function successMeta(report: SetupReport | null, recipe: SetupRecipe | null): string {
  if (!report) return ''
  const n = report.steps.length
  const secs = report.steps.reduce((t, s) => t + (s.duration_s ?? 0), 0)
  const proof = recipe?.end_predicate.length
    ? `${recipe.end_predicate.length} check${recipe.end_predicate.length === 1 ? '' : 's'} passed`
    : report.end_details.filter(d => d.passed).map(d => d.detail)[0] || ''
  return [`${n} step${n === 1 ? '' : 's'}`, secs ? formatSeconds(secs) : '', proof]
    .filter(Boolean).join(' · ')
}

/** The recheck sheet's naming block. It names what GOES, item by item, because "this will
 *  replace your setup" is exactly the sentence people press through without reading. */
export function recheckReplaced(recipe: SetupRecipe | null): string[] {
  if (!recipe) return []
  const n = recipe.system_steps.length
  const tools = recipe.runtime_needs?.length ?? 0
  const asks = recipe.requires?.length ?? 0
  return [
    `the ${n} recorded step${n === 1 ? '' : 's'}`,
    tools ? `the ${tools} tool${tools === 1 ? '' : 's'} it checked for` : 'the tools it checked for',
    asks ? `the ${asks} thing${asks === 1 ? '' : 's'} it asks you for` : 'what it asks you for',
  ]
}

/** The removal sheet names REAL THINGS — this path, these containers — or it does not
 *  open. "Related resources" is how a person ends up deleting something they needed. */
export function removalTargets(report: SetupReport | null, repoPath: string): string[] {
  const out: string[] = []
  if (repoPath) out.push(`the worktree at ${repoPath}`)
  for (const e of report?.side_effects ?? []) out.push(`${e.what} — ${e.detail}`)
  out.push('nothing in your own checkout')
  return out
}

/** The one line that says whether varic can do anything here at all. */
export function unsupportedReason(status: SetupStatus | null): string {
  if (!status) return ''
  return status.supported ? '' : (status.reason || 'Setup isn’t available for this project.')
}

/** A private registry's login card (`setup_engine.registry_login`): secret-class — asked in
 *  Auto too, for one run only — and recommended only when a real refusal or the project's own
 *  config proves the need. Its no is a plain Don’t: there is no other way to find. */
export const LOGIN_DONT = 'Don’t'

export function isRegistryLogin(a: { key?: string }): boolean {
  return (a.key ?? '').startsWith('registry-login:')
}

/** The runtime install card (`setup_core.runtimes.consent`): its no ends the run, and says so.
 *  `undefined` for every other card. */
export const RUNTIME_DONT = 'Don’t install (setup stops)'
export function runtimeDont(a: { name?: string }): string | undefined {
  return (a.name ?? '').startsWith('varic-runtimes ') ? RUNTIME_DONT : undefined
}

/** Where a runbook that is NOT a file is kept, or '' when it is not kept yet. A backend that
 *  keeps setup as its own rows answers `runbook_path: ''` beside the runbook: there is no file
 *  to write, so Save is never offered for it and this sentence takes its place. The laptop's
 *  orchestrator always names a path, so it never lands here. */
export function keptInApp(
  runbook: string,
  status: Pick<SetupStatus, 'runbook' | 'runbook_path' | 'where'> | null,
): string {
  if (!runbook.trim() || !status?.runbook || status.runbook_path !== '') return ''
  if (status.runbook.trim() !== runbook.trim()) return ''
  return status.where?.where === 'this machine' ? SAVED_HERE : SAVED_WITH_PROJECT
}
export const SAVED_WITH_PROJECT = 'Saved with the project'
export const SAVED_HERE = 'Saved in Varic on this computer. Nothing is written into your folder.'

/** Paused over a result that worked. The CONVERSATION went quiet (thirty idle minutes, or the
 *  app closed); the setup itself finished and is saved. It reads as done everywhere, because
 *  "Paused. Send a message to continue." under "Verified" told people it had not finished. */
export function restingOnSuccess(thread: Pick<ThreadState, 'phase' | 'verified'>): boolean {
  return thread.phase === 'paused' && thread.verified
}

/** The answer to "what's the status?" in the server's words (`devtools/setup_live.reply`), for
 *  a live snapshot: the server writes it, this mirrors it so the two never drift. */
export function statusReply(snap: SetupLiveStatus): string {
  const lead = snap.state === 'waiting_for_you' ? 'Waiting for your answer, running for ' : 'Running for '
  const left = snap.left_s == null ? '' : snap.left_s <= 0 ? ', out of time' : `, ${formatSeconds(snap.left_s)} left`
  const failed = snap.failed ?? 0
  const last = failed && snap.last_failed ? ` — last failed: \`${snap.last_failed}\`.` : '.'
  const n = snap.questions ?? 0
  return [
    `${lead}${formatSeconds(snap.elapsed_s ?? 0)}${left}.`,
    snap.command ? `Now: running \`${snap.command}\`.` : 'Now: thinking.',
    `${snap.done ?? 0} done, ${failed} failed${last}`,
    n ? `${n} question${n === 1 ? '' : 's'} waiting for you.` : 'No questions open.',
  ].join('\n')
}

/** Verified and the turn over: setup closes itself (R865). Nothing is left for the person. */
export function finishedVerified(thread: Pick<ThreadState, 'phase' | 'verified'>): boolean {
  return thread.verified && (thread.phase === 'done' || thread.phase === 'paused')
}

/** A verified run whose result is still being written: nothing to press until it lands or is
 *  refused ("Saving the result…" spins, the save button waits). */
export function savingResult(thread: Pick<ThreadState, 'phase' | 'verified' | 'stored' | 'whyNotRecorded'>): boolean {
  return finishedVerified(thread) && !thread.stored && !thread.whyNotRecorded
}

/** The dock's line over a verified run: saving, saved, or refused (the reason sits below). */
export function verifiedLine(thread: Pick<ThreadState, 'phase' | 'verified' | 'stored' | 'whyNotRecorded'>): string {
  if (!finishedVerified(thread)) return ''
  if (savingResult(thread)) return 'Done. Saving the result…'
  return thread.whyNotRecorded ? 'Done, but not saved. See why below' : 'Done. Saved with the project'
}

/** A verified setup is finished: it closes itself (R865), so the box only offers more. */
export const DONE_PLACEHOLDER = 'Setup is done. Want something else? Describe it and setup runs again.'
