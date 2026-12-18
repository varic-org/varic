// Setup as a CONVERSATION: what the person and setup say to each other, the questions it asks,
// and every word the surface uses about that — decided away from React so the node runner
// executes the real code.
//
// Three rules this file holds, each a sentence a screenshot cannot check:
//   1. A RELOAD REBUILDS THE WHOLE THREAD. `threadFromStatus` reads the server's transcript,
//      the same shape on both planes, so a page opened mid-run shows what was said, what is
//      still asked and whether it paused — not an empty page over a live run.
//   2. A VALUE NEVER PAINTS. What the person types is masked (`maskSecrets`) before this tab
//      echoes it, and the server masks its own copy; a secret answer folds back as dots.
//   3. AN ANSWER CONTINUES THE RUN THAT ASKED. `answerPlan` turns the questions block's output
//      into `{id, value}` answers for that run — nothing is stopped and started over.
//
// React-free leaf with type-only imports (plus its two sibling leaves).

import { emptyThread, foldOf, rowCount } from './setupThread'
import { DONE_PLACEHOLDER, LOGIN_DONT, finishedVerified, isRegistryLogin, restingOnSuccess, runHeaderLabel, runtimeDont, stepLabel, verifiedLine } from './setupCopy'
import type { ComposedAnswer } from '../ChatTab/questionChoices'
import type { Question } from '../ChatTab/helpers'
import type { Message, Phase, ThreadState } from './setupThread'
import type {
  ConversationState, SetupAsk, SetupRecipe, SetupStatus, StepResult, StepState,
} from '../../../services/devtoolsService/setupTypes'

// ── Copy ──────────────────────────────────────────────────────────────────────────────

export const CHOOSER_PROMPT = 'How should I set this up?'
export const TRY_IT = 'Try it yourself'
export const TELL_YOU = 'I’ll tell you how'
export const TELL_YOU_LINE = 'Write the steps, links and credentials first. Nothing runs until you send.'

export function tryItLine(isLocal: boolean): string {
  return isLocal
    ? 'I’ll read the repo and try the steps on this computer, and ask before installing anything on the machine.'
    : 'I’ll read the repo and try the steps on the worker. Message me any time.'
}

export const BRIEF_PLACEHOLDER =
  'Tell me how to run it: doc or blog URLs, credentials, ‘fake the database’, what to do and what not to do…'
export const RUNNING_PLACEHOLDER = 'Message setup. It reads this before its next step.'
export const ANSWER_PLACEHOLDER = 'Or type your own answer…'
export const CHANGES_PLACEHOLDER = 'Ask for changes…'
export const PAUSED_PLACEHOLDER = 'Send a message to pick up where setup left off.'
export const STOPPING_PLACEHOLDER = 'Tell setup what to do instead. It starts the next run once this one stops.'
/** Under a message sent while the Stop landed. */
export const QUEUED_NOTE = 'Waiting for the stop. This starts the next run.'

export const STEP_FAILED_CAPTION = 'Tell me what to try next below.'
export const ALLOW = 'Allow'
export const DONT = 'Don’t, find another way'
// A skip is not a yes: the agent must not read it as consent to what it recommended.
const SKIPPED = 'Skipped — I haven’t decided. Don’t do it, or take the safe path and tell me what you chose.'
const NO_SECRET = 'Not given — carry on without it.'

/** Both planes alike: a pause tears the sandbox down, so nothing is "kept" but the thread. */
export function pausedLine(_isLocal: boolean): string {
  return 'Paused. Send a message to continue.'
}

export function secretSavedLine(isLocal: boolean): string {
  return isLocal ? 'saved as a project secret on this computer' : 'saved as a project secret, shared with the team'
}

/** The card's question. The server words it from what the command does ("Start containers
 *  with docker compose on this Mac?"); this is only for an ask that arrived without one. */
export function permissionText(a: SetupAsk, isLocal: boolean): string {
  if (a.question) return a.question
  const name = a.name ?? ''
  return isLocal ? `Let setup run \`${name}\` on this computer?` : `Let setup run \`${name}\` on the worker?`
}

/** Whether what setup verified keeps running: it has an address, or its end check asks a port
 *  or a URL. A library's is its tests passing. No end check reported: the wording is unchanged. */
export function serves(v: { appUrl?: string; endCheck?: unknown[] }): boolean {
  if (v.appUrl || !v.endCheck?.length) return true
  return v.endCheck.some(p => ['http_ok', 'port_listening'].includes((p as { kind?: string } | null)?.kind ?? ''))
}

/** The runbook card's verdict line. Blocked outranks everything: nothing varic does changes it.
 *  `running`: the session that verified it is still open. Once it is over — stopped, paused, the
 *  app quit — its services are gone, and the line must not say the app is running now. */
export function verdictLine(
  v: { verified: boolean; partial: boolean; blockedBy: string; whyPartial?: string; downNow?: boolean; appUrl?: string; endCheck?: unknown[] },
  isLocal: boolean,
  running = true,
): string {
  if (v.blockedBy) return `Blocked: ${v.blockedBy}`
  if (v.verified && isLocal && !serves(v)) return 'Verified. Its checks pass'
  if (v.downNow) return 'It worked earlier. It isn’t running now'
  if (v.verified && !running) return 'Verified when setup ran it. It isn’t running now'
  if (v.verified) return isLocal ? 'Verified. It’s running' : 'Verified on the worker'
  if (!v.partial) return ''
  // Partial is more than made-up values now (R439): a part that never ran, a login it could
  // only reach. The server's own reason says which; "made up" is said only when it is that.
  const why = (v.whyPartial ?? '').replace(/^It starts, but /, '').replace(/\.$/, '')
  return why ? `Partly verified: ${why}` : 'Partly verified: some values were made up'
}

/** What the composer invites, which is what sending will do right now. */
export function composerPlaceholder(
  thread: ThreadState,
  { live, questionOpen, knows, stopping = false }: { live: boolean; questionOpen: boolean; knows: boolean; stopping?: boolean },
): string {
  if (stopping) return STOPPING_PLACEHOLDER
  if (questionOpen) return ANSWER_PLACEHOLDER
  if (finishedVerified(thread)) return DONE_PLACEHOLDER
  if (thread.phase === 'done') return CHANGES_PLACEHOLDER
  if (thread.phase === 'awaiting-brief') return BRIEF_PLACEHOLDER
  if (thread.phase === 'paused') return restingOnSuccess(thread) ? CHANGES_PLACEHOLDER : PAUSED_PLACEHOLDER
  if (live) return turnActive(thread, live) ? RUNNING_PLACEHOLDER : CHANGES_PLACEHOLDER
  return knows ? CHANGES_PLACEHOLDER : BRIEF_PLACEHOLDER
}

/** Whether the dock offers Start it up / Set up again. Hidden — not disabled — while a run or
 *  a stop is in flight (a second capture on top of the first), while the first-time chooser
 *  is the choice, and while "I'll tell you how" waits for the brief. */
export function dockShowsStart(
  { running, stopping, loading, chooser, phase }:
  { running: boolean; stopping: boolean; loading: boolean; chooser: boolean; phase: Phase },
): boolean {
  return !running && !stopping && !loading && !chooser && phase !== 'awaiting-brief'
}

/** The agent is taking a turn: reading, planning or running a command. The ONLY time anything
 *  spins or says "Setting up". A turn that ended on a verdict keeps the session open for a
 *  follow-up (`live`), and that is the person's move, not work in progress. */
export function turnActive(thread: ThreadState, live: boolean): boolean {
  // `idle` while live is a run that was just started and has sent nothing yet (its agent has
  // not picked it up): it is being set up, not "not finished". A stopped thread is idle too.
  const starting = thread.phase === 'idle' && !thread.stopped
  return live && (starting || thread.phase === 'scanning' || thread.phase === 'planning' || thread.phase === 'running')
}

export interface BadgeView {
  label: 'Setting up' | 'Waiting for your answer' | 'Paused' | 'Done' | 'Blocked — needs you' | 'Not finished — needs you'
  tone: 'neutral' | 'warning'
}

/** The header badge. A question is not progress, and neither is a verdict the session is
 *  still open after, so neither reads "Setting up". "Done" only over a result that worked:
 *  a turn that ended on a question in prose, or a failed check, saved nothing. */
export function statusBadge(thread: ThreadState, live: boolean): BadgeView | null {
  if (thread.phase === 'paused') return { label: restingOnSuccess(thread) ? 'Done' : 'Paused', tone: 'neutral' }
  if (!live) return null
  if (thread.phase === 'needs-you') return { label: 'Waiting for your answer', tone: 'warning' }
  if (turnActive(thread, live)) return { label: 'Setting up', tone: 'neutral' }
  if (thread.blockedBy) return { label: 'Blocked — needs you', tone: 'warning' }
  if (!thread.verified && !thread.partial) return { label: 'Not finished — needs you', tone: 'warning' }
  return { label: 'Done', tone: 'neutral' }
}

/** The dock's line while a session is open: the badge's words when it waits on the person, so
 *  the two never disagree ("Waiting for your answer" above, "step 6 of 6" below). */
export function dockLine(thread: ThreadState, elapsedS: number): string {
  if (thread.phase === 'needs-you') return 'Waiting for your answer'
  if (!turnActive(thread, true)) {
    if (thread.blockedBy) return 'Blocked. Tell me what changed below'
    return verifiedLine(thread) || (thread.partial ? 'Done. Ask for changes below' : 'Not finished. Reply below to carry on')
  }
  return runHeaderLabel(thread, elapsedS)
}

// ── Never a blank page ────────────────────────────────────────────────────────────────

export const EARLIER_TITLE = 'An earlier setup file was found'
export const EARLIER_NEXT = 'An older varic wrote it, with no runbook. Set it up again to get one.'
export const NOTHING_YET = 'Nothing is recorded for this project yet. Tell setup how to run it below, or press Set up again.'

export type ResultKind = 'runbook' | 'saved' | 'earlier' | 'recipe' | 'none'

/** What the result slot holds. `earlier`: status answered from a file (runbook_path is set)
 *  that has no runbook in it — a root setup.varic.json an older build left. */
export function resultKind(thread: ThreadState, status: SetupStatus | null, recipe: SetupRecipe | null): ResultKind {
  if (thread.runbook) return 'runbook'
  if (status?.runbook) return 'saved'
  if (status?.runbook_path) return 'earlier'
  return recipe ? 'recipe' : 'none'
}

/** The earlier file's end-check verdict, right now. */
export function earlierLine(status: Pick<SetupStatus, 'healthy' | 'health_details' | 'app_url'>): string {
  const checks = status.health_details ?? []
  if (!checks.length) return 'It has no check, so nothing says whether it works.'
  if (status.healthy) return `Its check passes${status.app_url ? `: the app answers at ${status.app_url}` : ''}.`
  const failed = checks.find(c => !c.passed)?.detail?.replace(/\.$/, '')
  return `Its check fails${failed ? `: ${failed}` : ''}.`
}

/** True when nothing but the title would be on screen: the guard's sentence goes there. */
export function pageBlank(p: {
  chooser: boolean; chosen: string; lastAttempt: string; queued: boolean; threadVisible: boolean; result: ResultKind
}): boolean {
  return !p.chooser && !p.chosen && !p.lastAttempt && !p.queued && !p.threadVisible && p.result === 'none'
}

// ── Masking ───────────────────────────────────────────────────────────────────────────

export { maskSecrets } from './setupThread'

// ── The thread, rebuilt from the server ───────────────────────────────────────────────

const PHASE: Record<ConversationState, Phase> = {
  idle: 'idle', working: 'running', waiting_for_you: 'needs-you', done: 'done', paused: 'paused', stopped: 'idle',
}

const confirmedYou = (ms: Message[]) => ms.filter(m => m.kind === 'you' && !m.pending).length

/** The server kept this tab's message for the next run (a Stop was landing): say so. */
export function markQueued(state: ThreadState): ThreadState {
  const i = state.messages.findIndex(m => m.pending)
  if (i === -1) return state
  const messages = state.messages.slice()
  messages[i] = { ...messages[i], pending: false, queued: true }
  return { ...state, messages }
}

/** Non-empty when the page should start the run its queued message opens: the stop has
 *  landed, nothing streams here. The key changes with what is queued, so it fires once. */
export function resumeKey(
  status: Pick<SetupStatus, 'running' | 'queued_messages'> | null,
  { streaming, stopping }: { streaming: boolean; stopping: boolean },
): string {
  if (!status || status.running || streaming || stopping || !status.queued_messages?.length) return ''
  return JSON.stringify(status.queued_messages)
}

/** The thread `/setup/status/` describes. What this tab said that the server has not recorded
 *  yet (`prev`'s pending echoes, its own answers) is kept, so a poll never takes back a message
 *  the person watched themselves send. */
/** Stopping: this tab's own press, or the server's word for one a reload forgot. */
export function stoppingNow(local: boolean, status: Pick<SetupStatus, 'running' | 'stopping'> | null): boolean {
  return local || Boolean(status?.running && status.stopping)
}

export function threadFromStatus(status: SetupStatus, prev: ThreadState = emptyThread()): ThreadState {
  const t = emptyThread()
  const asked = new Map<string, SetupAsk>()
  let lastVerdict: { verified: boolean; partial: boolean } | null = null
  for (const e of status.transcript ?? []) {
    if (e.kind === 'you' || e.kind === 'said') {
      t.messages.push({ kind: e.kind, text: e.text, at: rowCount(t) })
      // Spoken to again: a new attempt, judged afresh. The last verdict stays where it landed.
      if (e.kind === 'you') Object.assign(t, { verified: false, partial: false, blockedBy: '', whyNotRecorded: '', closedAsks: 0, stopReport: null })
    }
    else if (e.kind === 'status') for (const [kind, text] of [['you', e.asked], ['said', e.text]] as const) t.messages.push({ kind, text, at: rowCount(t), status: true })
    else if (e.kind === 'secret') t.messages.push({ kind: 'secret', text: e.name, at: rowCount(t) })
    else if (e.kind === 'ask' && e.ask.id) asked.set(e.ask.id, e.ask)
    else if (e.kind === 'auto') t.autoAllowed.push({ name: e.name, key: e.key, at: rowCount(t) })
    else if (e.kind === 'ask_closed' && asked.has(e.id)) t.closedAsks += 1
    else if (e.kind === 'answered') {
      const a = asked.get(e.id)
      if (a) {
        const f = foldOf(a, e.value)
        t.folds.push(f)
        t.messages.push({ kind: 'answer', text: f.question, answer: f.answer, key: f.key, at: rowCount(t) })
      }
    } else if (e.kind === 'retry') t.retries.push({ attempt: e.attempt, action: e.action ?? '', at: t.steps.length })
    else if (e.kind === 'step') {
      // Appended, never merged by id: a command run again later is a new row where it ran.
      const refused = e.state === 'refused'
      t.steps.push({
        id: e.id,
        state: refused ? 'failed' : ((e.state || 'ok') as StepState),
        refused: refused || undefined,
        reason: e.why,
        exit_code: e.exit_code,
      })
    } else if (e.kind === 'verdict') {
      lastVerdict = e
      if (t.messages[t.messages.length - 1]?.kind !== 'verdict') t.messages.push({ kind: 'verdict', text: '', at: rowCount(t) })
      Object.assign(t, {
        verified: e.verified, partial: e.partial, blockedBy: e.blocked_by,
        whyNotRecorded: e.why_not_recorded, appUrl: e.app_url,
        // The result itself, kept on the latest verdict: a runbook nobody saved survives a
        // Stop or a quit, and Save is offered again.
        runbook: e.runbook ?? '', endCheck: e.end_check ?? [], invented: e.invented ?? [],
        commands: e.commands ?? [], whyPartial: e.why_partial ?? '', weakCheck: e.weak_check ?? '',
        stopReport: e.stop_report ?? null, downNow: Boolean(e.down_now),
      })
    } else if (e.kind === 'state' && e.state === 'stopped') t.stoppedNote = e.why ?? ''
  }
  // A run that is over (stopped, paused, the app quit) made no newer attempt: its latest result
  // is still the one to save, whatever was said after it.
  if (!status.running && lastVerdict) Object.assign(t, { verified: lastVerdict.verified, partial: lastVerdict.partial })
  const open = status.pending_asks ?? []
  if (open.length) t.closedAsks = 0
  const openIds = new Set(open.map(a => a.id ?? ''))
  const mine = prev.folds.filter(f => openIds.has(f.key))
  const answered = new Set(mine.map(f => f.key))
  t.folds.push(...mine)
  t.asks = open.filter(a => !answered.has(a.id ?? ''))
  // This tab's own lines the server has not recorded yet, in the order they were said.
  const pending = prev.messages.filter(m => m.pending)
  const landed = Math.max(0, confirmedYou(t.messages) - confirmedYou(prev.messages))
  const waiting = new Set(status.queued_messages ?? [])
  const unsaid = new Set(pending.slice(landed).filter(m => !waiting.has(m.text)))
  for (const text of status.queued_messages ?? []) t.messages.push({ kind: 'you', text, at: rowCount(t), queued: true })
  t.messages.push(...prev.messages
    .filter(m => unsaid.has(m) || (m.kind === 'answer' && answered.has(m.key ?? '')))
    .map(m => ({ ...m, at: rowCount(t) })))

  const state = status.state ?? 'idle'
  t.phase = PHASE[state]
  // Waiting with no question open is not waiting for an answer: an older box says it after a
  // turn that asked nothing. Done, so no badge claims a question the page cannot show.
  if (t.phase === 'needs-you' && !t.asks.length) t.phase = answered.size ? 'running' : 'done'
  // An ask held open inside a command: the server still says working, the person is to move.
  if (t.phase === 'running' && t.asks.length) t.phase = 'needs-you'
  t.stopped = state === 'stopped' && Boolean(status.transcript?.length)
  return t
}

/** The thread a new run of the SAME conversation starts from — a message sent while nothing
 *  was live. What was said and answered carries over; the last run's rows and verdict do not,
 *  or its same-named rows merge into the new run's and its verdict is read against steps it
 *  never ran (real box, 2026-09-27). Every line so far sits above the new run's trace. */
export function continueThread(state: ThreadState): ThreadState {
  return {
    ...emptyThread(),
    phase: 'scanning',
    messages: state.messages.map(m => ({ ...m, at: 0 })),
    folds: state.folds,
    asks: state.asks,
  }
}

/** The run what was queued during a Stop opens: its echo is those words, as ONE message. */
export function resumedThread(state: ThreadState): ThreadState {
  return continueThread({ ...state, messages: state.messages.filter(m => !m.queued) })
}

export type Segment = { kind: 'talk'; messages: Message[] } | { kind: 'rows'; from: number; to: number }

/** Talk and trace in the order they happened: each message sits after the step rows that
 *  existed when it was said. */
export function threadSegments(messages: Message[], rowCount: number): Segment[] {
  const out: Segment[] = []
  let cursor = 0
  for (const m of messages) {
    const at = Math.min(m.at, rowCount)
    if (at > cursor) { out.push({ kind: 'rows', from: cursor, to: at }); cursor = at }
    const last = out[out.length - 1]
    if (last?.kind === 'talk') last.messages.push(m)
    else out.push({ kind: 'talk', messages: [m] })
  }
  if (cursor < rowCount) out.push({ kind: 'rows', from: cursor, to: rowCount })
  return out
}

// ── Questions ─────────────────────────────────────────────────────────────────────────

function landsIn(a: SetupAsk, isLocal: boolean): string | undefined {
  if (a.kind === 'secret') {
    return isLocal
      ? `Stays on this machine → ${a.lands_in || '.env'}`
      : 'Saved to the project’s environment — shared with the team'
  }
  if (a.kind === 'file') return a.lands_in ? `Lands at ${a.lands_in}` : undefined
  return undefined
}

function choiceOptions(a: SetupAsk): Question['options'] {
  const given = a.options ?? []
  const all = a.recommended && !given.includes(a.recommended) ? [a.recommended, ...given] : given
  return all.map((o, i) => ({ id: String(i), label: o, recommended: o === a.recommended, evidence: a.why ?? '' }))
}

/** `refuse`: the server recommends no (a command reaching the network the machine sits on —
 *  on a cloud VM, its credentials service). The reason sits beside whichever is recommended.
 *  `none`: it recommends neither (a registry login it cannot prove is needed). */
const consentOptions = (why: string, yes = 'Go ahead and try', no = 'No — skip this step and carry on', refuse = false, none = false) => [
  { id: 'yes', label: yes, recommended: !refuse && !none, evidence: refuse || none ? '' : why },
  { id: 'no', label: no, recommended: refuse, evidence: refuse ? why : '' },
]

/** The failed step a card names OUTSIDE the trace: only when the run has ended on it — over,
 *  not verified, no runbook to carry the verdict, and that step the last thing it did. While it
 *  works a failure is one more row in the trace; a card then reads as "it stopped, your move". */
export function attemptFailedStep(thread: ThreadState, questionOpen: boolean): StepResult | null {
  if (questionOpen || thread.verified || thread.phase !== 'failed' || thread.runbook) return null
  const last = thread.steps[thread.steps.length - 1]
  return last?.state === 'failed' && !last.refused ? last : null
}

/** Why this runbook cannot be saved, or '' when Save may be offered. Both planes refuse a run
 *  that never worked and a plan with no end check; a button that can only be refused is not
 *  shown, the reason is — Varic's own (the check that failed) when the verdict carries one.
 *  A blocked result says its wall on the card already, so here it is only called blocked; a row stored
 *  before reasons were written for the person ("the agent's answer was refused…") is not shown. */
export function saveRefusal(t: Pick<ThreadState, 'verified' | 'partial' | 'endCheck' | 'whyNotRecorded' | 'blockedBy'>): string {
  const stored = t.whyNotRecorded ?? ''
  const why = /^the agent/i.test(stored) ? '' : stored
  if (!t.verified && !t.partial) return `Not saved: ${t.blockedBy ? 'setup is blocked' : why || 'it never worked here'}`
  if (!t.endCheck.some(c => c && typeof c === 'object')) return 'Not saved: nothing checks that it works'
  return ''
}

/** The runbook on disk IS this thread's: it was saved already, so Save is not offered again.
 *  The page keeps the saved path only while it is mounted; a reopened page rebuilds the thread
 *  from the transcript and must ask the status. A different runbook (a newer run) is not saved. */
export function savedAs(
  runbook: string,
  status: Pick<SetupStatus, 'runbook' | 'runbook_path' | 'healthy'> | null,
): { path: string; healthy?: boolean | null } | null {
  if (!runbook.trim() || !status?.runbook_path || !status.runbook) return null
  return status.runbook.trim() === runbook.trim() ? { path: status.runbook_path, healthy: status.healthy } : null
}

/** Whether a question opening should bring the questions into view: only the FIRST one. A
 *  later ask scrolling the page moved the card the person was about to press. */
export function questionsOpened(before: number, now: number): boolean {
  return before === 0 && now > 0
}

/** The questions the thread is waiting on, in the order they were raised.
 *
 *  A conversation's ask carries an id and is answered by it. A step the replay executor
 *  stopped in front of (`needs_you`) carries its STEP id, which is what a capture's
 *  `approve` takes — a consent built from anything else approves nothing. */
export function pendingQuestions(thread: ThreadState, recipe: SetupRecipe | null, isLocal: boolean): Question[] {
  const label = (id: string) => stepLabel(recipe ?? thread.recipe ?? null, id)
  const consents: Question[] = thread.steps
    .filter(s => s.needs_you)
    .map(s => ({
      id: `consent:${s.id}`,
      kind: 'consent' as const,
      approves: s.id,
      text: `Run ${label(s.id)}?`,
      hit: s.reason ? { cmd: label(s.id), error: s.reason } : undefined,
      options: consentOptions(s.reason ?? ''),
    }))
  const asked: Question[] = thread.asks.map((a, i) => {
    const name = a.name ?? ''
    const id = a.id ?? `${a.kind}-${name}-${i}`
    if (a.kind === 'secret' || a.kind === 'file') {
      return {
        id,
        kind: a.kind,
        text: a.question || a.why || `varic needs ${name}`,
        lands_in: landsIn(a, isLocal),
        options: [{ id: a.kind, label: a.kind === 'file' ? `Choose ${name}…` : name, recommended: false, evidence: '' }],
      }
    }
    if (a.kind === 'permission') {
      return {
        id,
        kind: 'consent' as const,
        approves: name,
        text: a.id ? permissionText(a, isLocal) : a.why || `varic needs ${name}`,
        options: !a.id
          ? consentOptions(a.why ?? '')
          : isRegistryLogin(a)
            ? consentOptions(a.why ?? '', ALLOW, LOGIN_DONT, false, a.recommended !== 'yes')
            : consentOptions(a.why ?? '', ALLOW, runtimeDont(a) ?? DONT, a.recommended === 'no'),
      }
    }
    return { id, text: a.question || name, options: choiceOptions(a) }
  })
  return [...consents, ...asked]
}

export interface AnswerPlan {
  /** Answers to the conversation's own asks, by id: they continue the run that asked. */
  answers: Array<{ id: string; value: string }>
  /** Values for the project's environment, by variable NAME. Saved before the answer goes. */
  secrets: Record<string, string>
  /** Step ids a replay's consent said yes to: what a fresh capture's `approve` takes. */
  approve: string[]
}

export function answerPlan(thread: ThreadState, questions: Question[], given: ComposedAnswer[]): AnswerPlan {
  const plan: AnswerPlan = { answers: [], secrets: {}, approve: [] }
  const byId = new Map(questions.map(q => [q.id, q]))
  for (const a of given) {
    const q = byId.get(a.id)
    const ask = thread.asks.find(x => x.id && x.id === a.id)
    if (!q) continue
    if (ask?.id) {
      let value: string
      if (ask.kind === 'secret') {
        if (!a.secret && !a.skipped) continue
        if (a.secret && ask.name) plan.secrets[ask.name] = a.secret
        value = a.secret ? 'saved' : NO_SECRET
      } else if (ask.kind === 'permission') {
        // Nothing chosen is never a refusal: it is no answer, and the card stays open.
        if (a.option !== 'yes' && a.option !== 'no' && !a.skipped) continue
        value = a.option === 'yes' ? 'yes' : 'no'
      } else {
        const label = a.other || q.options.find(o => o.id === a.option)?.label
        if (!label && !a.skipped) continue
        value = label || SKIPPED
      }
      plan.answers.push({ id: ask.id, value })
      continue
    }
    if (q.kind === 'consent' && a.option === 'yes' && q.approves) plan.approve.push(q.approves)
    if (q.kind === 'secret' && a.secret) plan.secrets[q.options[0]?.label ?? q.id] = a.secret
  }
  return plan
}
