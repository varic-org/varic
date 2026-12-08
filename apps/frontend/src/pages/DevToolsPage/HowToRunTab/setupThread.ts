// The decisions the "How to run" surface makes that no screenshot can check.
//
// Three of them, and each one has already been got wrong somewhere:
//
//   1. WHETHER RECORD IS OFFERED. Only a verified run may be recorded, and when it may not
//      be, the control is REPLACED by a sentence rather than disabled — a disabled button
//      invites the user to hunt for the condition that would enable it, and here there is
//      none they can satisfy.
//   2. WHICH STATE A STEP ROW IS IN. `refused` and `needs_you` are not failures and must not
//      be painted as one — one is varic declining, the other is a question.
//   3. THAT A RUN IS A CONVERSATION. What the person says, what setup says back and the
//      answers they give all land in the SAME run's thread; nothing replaces it.
//
// React-free leaf with type-only imports (plus its sibling leaf `setupAsks`), so the node test
// runner executes the real code.
import type { FoldBackRow } from '../ChatTab/messages'
import type {
  SetupAsk, SetupDiagnosis, SetupFrame, SetupReport, SetupStatus, SetupStep, SetupStopReport, StepResult,
} from '../../../services/devtoolsService/setupTypes'
import { answerThread, asksOf, closeAsk, mergeAsks, rowCount } from './setupAsks'

export { answerThread, foldOf, rowCount } from './setupAsks'

/** How many `reading` lines the scan trace keeps: the cap stops the DOM growing without bound. */
const SCAN_TRACE_CAP = 40

/** `awaiting-brief`: the person chose "I'll tell you how" and nothing runs until they send.
 *  `paused`: nobody spoke to it for 30 minutes; a message picks it up again. */
export type Phase =
  | 'idle' | 'awaiting-brief' | 'scanning' | 'planning' | 'running' | 'needs-you' | 'done'
  | 'failed' | 'paused'

/** One line of the conversation. `at`: trace rows (`rowCount`) before it, so talk and trace
 *  interleave in order. `pending`: this tab's own echo, always masked. `secret` names a saved
 *  variable, never its value. `answer`: a question (`text`) and its answer; `verdict`: a result. */
export interface Message {
  kind: 'you' | 'said' | 'secret' | 'answer' | 'verdict'
  text: string
  at: number
  pending?: boolean
  queued?: boolean // sent while a Stop landed: kept by the server as the next run's opening
  answer?: string
  key?: string
  status?: boolean // a status question and the server's reply: not a turn of the conversation
}

export interface ThreadState {
  phase: Phase
  /** What the scan has read so far, newest last. */
  scanned: string[]
  /** What the machine probe actually looked at — counts only, so nothing is implied. */
  tools: number
  pins: number
  /** What the REPO scan found: folders that look runnable, and the specs the project
   *  already carries (CI, Dockerfile, package scripts, READMEs). Counts only, same as
   *  the probe — "14 specs" is a fact; naming them would imply a survey it never did. */
  units: number
  specs: number
  /** How many steps the plan proposed. The plan itself only exists on a VERIFIED done
   *  frame, so this is the one number a failed capture can still state honestly. */
  plannedSteps: number
  /** The model's own words for why it stopped trying. Verbatim, never summarised. */
  gaveUp: string
  steps: StepResult[]
  currentStepId: string
  /** Every fix the model applied and re-ran, in order; `at` is how many steps preceded it,
   *  so the trace draws it where it happened. */
  retries: Array<{ attempt: number; action: string; at: number }>
  messages: Message[]
  /** The questions setup has open. */
  asks: SetupAsk[]
  /** The questions already answered, folded back in the order they were answered. */
  folds: FoldBackRow[]
  /** Questions withdrawn unanswered when the run finished (`ask_closed`), since the last message. */
  closedAsks: number
  /** Commands Auto ran without asking (`auto_allowed`), by kind, where they ran. */
  autoAllowed: Array<{ name: string; key: string; at: number }>
  report: SetupReport | null
  recipe: SetupFrame['recipe']
  /** What it proposed, kept even when nothing was recorded, so a failed run can still show
   *  the real commands instead of step ids. */
  plan: SetupStep[]
  /** Problems the validator found in the model's answer. Shown verbatim; never summarised. */
  rejected: string[]
  /** Setup v2's artifact (D6): the runbook, as prose. Empty on a v1 run. */
  runbook: string
  /** The RAW commands the agent ran, with argv. Distinct from `steps`, which are display
   *  rows: the cache needs the command, and sending steps instead made replay impossible. */
  commands: unknown[]
  appUrl: string
  endCheck: unknown[]
  /** It came up, but only on a value the agent MADE UP — so it is NOT verified. Kept
   *  separate from `verified` precisely so no surface can round one into the other. */
  partial: boolean
  whyPartial: string
  invented: Array<{ name?: string; why?: string }>
  weakCheck: string
  /** What a person must decide before this can run at all — nothing varic retries changes
   *  it. A terminal `error` frame carrying `blocked` (the sandbox's egress wall) lands here
   *  too, so it never reads as a failure anyone could retry into success. */
  blockedBy: string
  /** Varic stopped it at a limit (R439): what failed, what it tried, the one thing to do. */
  stopReport: SetupStopReport | null
  /** Verified earlier in the conversation, down now: never "It’s running". */
  downNow: boolean
  error: string
  verified: boolean
  whyNotRecorded: string
  /** The person pressed Stop. Not a failure and not a phase: the thread goes back to
   *  `idle`, and this is what keeps the transcript on screen and says so. */
  stopped: boolean
  /** The RUN already wrote its own row. Nothing on this page has anything to record, and
   *  offering it would both flash a button for the beat before the status re-read and, if
   *  pressed, write the same thing twice. */
  stored: boolean
  /** The SERVER's own sentence for what stopping did, rendered verbatim (a replay's says
   *  what is still running). Empty when this tab stopped its own stream. */
  stoppedNote: string
  /** Why a free replay stopped and the agent took over MID-RUN. Set only on the self-healing
   *  path, and it is the transcript's explanation for why a run that started free is now
   *  thinking. Empty on every other run. */
  handover: string
}

export function emptyThread(): ThreadState {
  return {
    phase: 'idle', scanned: [], tools: 0, pins: 0, units: 0, specs: 0,
    plannedSteps: 0, gaveUp: '', plan: [],
    runbook: '', commands: [], appUrl: '', endCheck: [], partial: false, whyPartial: '', invented: [],
    weakCheck: '', blockedBy: '', stopReport: null, downNow: false,
    steps: [], currentStepId: '', retries: [], messages: [], asks: [], folds: [], autoAllowed: [], closedAsks: 0,
    report: null, recipe: null, rejected: [], error: '', verified: false, whyNotRecorded: '',
    handover: '', stopped: false, stored: false, stoppedNote: '',
  }
}

/** Finish the step's open row (started, or waiting on a yes), else append: a command run again
 *  later is a new row where it ran, so the trace stays in the order things happened. */
function upsert(steps: StepResult[], next: StepResult): StepResult[] {
  const at = steps.length - 1 - [...steps].reverse().findIndex(s => s.id === next.id && s.state === 'not_run')
  if (at === steps.length) return [...steps, next]
  const out = steps.slice()
  out[at] = { ...out[at], ...next }
  return out
}


/** A name that says secret: `setup_core.redact._SECRET_NAME`, so both echoes agree. */
const SECRET_NAME = /^(?:(?:[A-Za-z0-9]+_)*(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASS|PWD|CREDENTIALS?|AUTH|PRIVATE)(?:_[A-Za-z0-9]+)*|DATABASE_URL|[A-Za-z0-9_]*_DSN)$/i

const URL_PW = /([a-z][a-z0-9+.-]*:\/\/[^\s:/@]*:)([^\s@/]+)(@)/gi
/** Said in words — "the password is hunter22" — the same rule as the server's
 *  `setup_core.redact` for the person's own echo: the word after a secret noun. */
const SAID = /(^|[^A-Za-z0-9_])((?:pass(?:word|wd|phrase)?|pwd|token|secret|api[ _-]?key|key|credentials?)(?:\s+(?:is|was|=|:)\s*|\s*[=:]\s*)["']?)([^\s"']+)/gi

/** A URL's password, `KEY=value` where the NAME says secret, and a secret said in words.
 *  `PORT=3123` is a setting: dots there hid the one thing the person asked for (Run 3). */
export function maskSecrets(text: string): string {
  return text
    .replace(URL_PW, (_w, pre: string, _pw: string, at: string) => `${pre}••••${at}`)
    .replace(/\b([A-Za-z_][A-Za-z0-9_]*)(\s*=\s*)("[^"]*"|'[^']*'|[^\s,;]+)/g, (whole, key: string, eq: string) =>
      SECRET_NAME.test(key) ? `${key}${eq}••••` : whole)
    .replace(SAID, (_w, pre: string, lead: string, value: string) => (value === '••••' ? _w : `${pre}${lead}••••`))
}

/** The server's echo of what the person said takes the place of this tab's own pending one,
 *  so a message is never on screen twice — and the server's copy is the masked one. */
function confirmYou(messages: Message[], text: string, at: number): Message[] {
  const i = messages.findIndex(m => m.pending)
  if (i === -1) return [...messages, { kind: 'you', text, at }]
  const out = messages.slice()
  // Masked here too: the server's echo must never un-mask what this tab already masked.
  out[i] = { kind: 'you', text: maskSecrets(text), at: messages[i].at }
  return out
}

function line(state: ThreadState, kind: Message['kind'], text: string | undefined): ThreadState {
  return text ? { ...state, messages: [...state.messages, { kind, text, at: rowCount(state) }] } : state
}

/** A judged outcome's fields. Shared by the terminal frame and a mid-conversation verdict
 *  (`done`/`waiting` carry one while the run stays open). */
function withVerdict(state: ThreadState, frame: SetupFrame | null | undefined): ThreadState {
  if (!frame) return state
  const marked = state.messages[state.messages.length - 1]?.kind === 'verdict'
  return {
    ...state,
    messages: marked ? state.messages : [...state.messages, { kind: 'verdict', text: '', at: rowCount(state) }],
    verified: Boolean(frame.verified),
    report: frame.report ?? null,
    recipe: frame.recipe ?? null,
    plan: frame.plan ?? state.plan,
    // The streamed rows ARE the order things happened; the report's are rebuilt from the
    // command log (no reads, no retries), and swapping them in moved every message.
    steps: state.steps.length ? state.steps : frame.report?.steps ?? state.steps,
    // `??` treats the v2 terminal frame's `asks: []` as an answer, so every question
    // raised mid-run was wiped the moment the run ended. Only a frame that CARRIES asks may
    // replace them — and a VERIFIED run got past whatever it asked, so it clears them. A
    // conversation's asks carry ids and are settled only by an answer, never by a frame.
    asks: state.asks.some(a => a.id)
      ? state.asks
      : asksOf(frame).length ? asksOf(frame) : frame.verified ? [] : state.asks,
    rejected: frame.rejected ?? [],
    whyNotRecorded: frame.why_not_recorded ?? '',
    runbook: frame.runbook ?? state.runbook,
    commands: frame.commands ?? state.commands,
    appUrl: frame.app_url ?? state.appUrl,
    endCheck: frame.end_check ?? state.endCheck,
    // PARTIAL is not a kind of verified. A run that only came up on an invented value
    // leaves `verified` false, and the card says which values and what went untested.
    partial: Boolean(frame.partial),
    whyPartial: frame.why_partial ?? '',
    invented: frame.invented ?? [],
    weakCheck: frame.weak_check ?? '',
    blockedBy: frame.blocked_by ?? '',
    stopReport: frame.stop_report ?? null,
    downNow: Boolean(frame.down_now),
    stored: Boolean(frame.stored) || state.stored,
  }
}

/** A conversation's verdict: its commands were cards already, so re-asks would be dead ones. */
const live = (f: SetupFrame | null | undefined) => (f ? { ...f, asks: [] } : f)

/** Fold one frame into the thread. Pure: the caller owns the state. */
export function applyFrame(state: ThreadState, frame: SetupFrame): ThreadState {
  if (frame.kind === 'error') {
    // BLOCKED IS NOT FAILED. The sandbox's egress allowlist refusing a host is a property of
    // the sandbox, not of the project, and the next run hits the identical wall — so it takes
    // the road that offers no retry. A `blocked` frame with no sentence is just an error:
    // there is nothing to render in the band, and inventing one would be the worse lie.
    if (frame.blocked && frame.detail) {
      return { ...state, phase: 'failed', blockedBy: frame.detail }
    }
    return { ...state, phase: 'failed', error: frame.detail ?? 'Setup stopped.' }
  }
  // A STOP ARRIVING AS A TERMINAL FRAME. `phase: 'failed'` below would paint a decision
  // red — the thing this surface refuses to do everywhere else — so it takes the same road
  // as the Stop button's own `stopThread`, and keeps the server's sentence.
  if (frame.kind === 'done' && frame.stopped) {
    return {
      ...stopThread(state),
      steps: frame.report?.steps ?? state.steps,
      stoppedNote: frame.detail ?? '',
      // A stopped run can still have asked something; the question outlives the stop.
      asks: asksOf(frame).length ? asksOf(frame) : state.asks,
    }
  }
  // A conversation nobody spoke to for 30 minutes: saved, not over. A message picks it up.
  if (frame.kind === 'done' && frame.paused) {
    // A pause carries no verdict of its own: what the run had proven stays proven.
    const rested = withVerdict(state, frame)
    const verified = frame.verified === undefined ? state.verified : rested.verified
    const partial = frame.partial === undefined ? state.partial : rested.partial
    return { ...rested, phase: 'paused', verified, partial }
  }
  if (frame.kind === 'done') {
    return { ...withVerdict(state, frame), phase: frame.verified ? 'done' : 'failed' }
  }
  switch (frame.event) {
    case 'you_said':
      // A message to a run that was waiting (or done) puts it back to work.
      if (!frame.text) return state
      return {
        ...state,
        messages: confirmYou(state.messages, frame.text, rowCount(state)),
        closedAsks: 0,
        // The stop it answers is behind it: left up, that box sat under the new work.
        stopReport: null,
        phase: state.phase === 'done' || (state.phase === 'needs-you' && !state.asks.length) ? 'running' : state.phase,
      }
    case 'said':
      return line(state, 'said', frame.text)
    case 'secret_saved':
      return line(state, 'secret', frame.name)
    case 'answered':
      return answerThread(state, frame.id ?? '', frame.value)
    case 'ask_closed':
      return closeAsk(state, frame.id ?? '')
    case 'auto_allowed':
      return {
        ...state,
        autoAllowed: [...state.autoAllowed, { name: frame.name ?? '', key: frame.key ?? '', at: rowCount(state) }],
      }
    case 'waiting': {
      // The turn is over and it is the person's move. `pending` is the server's own list of
      // what is still open, so it is the authority on the asks — and with none open (a box on
      // an older release) it is done, never "Waiting for your answer" over no question. A
      // FINISHED result is done too: an older box left its cards open over it (R439).
      const finished = Boolean(frame.frame?.verified || frame.frame?.partial)
      return {
        ...withVerdict(state, live(frame.frame)),
        phase: !finished && frame.pending?.length ? 'needs-you' : 'done',
        currentStepId: '',
        asks: finished ? [] : frame.pending ? mergeAsks([], frame.pending) : state.asks,
      }
    }
    case 'done':
      // A verified result MID-conversation: the session stays open for more.
      return { ...withVerdict(state, live(frame.frame)), phase: 'done', currentStepId: '' }
    case 'paused':
      return { ...state, phase: 'paused', currentStepId: '' }
    case 'stopped':
      return stopThread(state)
    case 'recorded':
      return { ...state, stored: Boolean(frame.stored) }
    case 'reading':
      // THE SCAN TRACE IS THIS LIST: without this case the scan turn renders nothing at all.
      return frame.what
        ? { ...state, scanned: [...state.scanned, frame.what].slice(-SCAN_TRACE_CAP) }
        : state
    case 'handover':
      // The cached recipe no longer works here and the agent is taking over IN THE SAME RUN.
      // Phase goes back to scanning because that is literally what happens next, and the
      // detail is kept so the transcript says why a run that started free is now thinking.
      return {
        ...state,
        phase: 'scanning',
        handover: frame.detail ?? '',
        steps: [],
        currentStepId: '',
      }
    case 'fix_applied':
      // The model changed the plan and ran it again: without this row it looks first-time.
      return {
        ...state,
        retries: [
          ...state.retries,
          { attempt: frame.attempt ?? state.retries.length + 1, action: frame.action ?? '', at: state.steps.length },
        ],
      }
    case 'thinking':
    case 'still_working':
    case 'fix_repeated':
    case 'torn_down':
    case 'run_finished':
      // Deliberate no-ops: the first two only prove the pipe is alive; `fix_repeated` is
      // followed by the rejection in words; teardown and the executor's summary are both
      // restated by the terminal `done` frame, the authority on what actually happened.
      return state
    case 'scanned':
      return {
        ...state,
        phase: 'planning',
        tools: frame.tools ?? 0,
        pins: frame.pins ?? 0,
        units: frame.units ?? 0,
        specs: frame.specs ?? 0,
      }
    case 'plan_rejected':
      // A refusal that is being RETRIED is not a dead end, and must not paint the thread
      // red. The person sees the complaint and then sees it corrected.
      return frame.retrying
        ? { ...state, phase: 'planning', rejected: frame.problems ?? [] }
        : { ...state, phase: 'failed', rejected: frame.problems ?? [] }
    case 'plan_corrected':
      return { ...state, phase: 'planning', rejected: [] }
    case 'fix_rejected':
      return { ...state, phase: 'failed', rejected: frame.problems ?? [] }
    case 'planned':
      return { ...state, phase: 'running', plannedSteps: frame.steps ?? 0 }
    case 'step_started':
      return {
        ...state,
        phase: 'running',
        currentStepId: frame.id ?? '',
        steps: upsert(state.steps, { id: frame.id ?? '', state: 'not_run' }),
      }
    case 'step_finished':
      return {
        ...state,
        currentStepId: '',
        steps: upsert(state.steps, {
          id: frame.id ?? '',
          state: frame.state ?? 'ok',
          reason: frame.diagnosis ? diagnosisLine(frame.diagnosis) : frame.why,
          duration_s: frame.duration_s, exit_code: frame.exit_code,
        }),
      }
    case 'step_skipped':
      return {
        ...state,
        steps: upsert(state.steps, { id: frame.id ?? '', state: 'skipped', reason: frame.why }),
      }
    case 'step_refused':
      // NOT a failure of the run: varic declined. The row says so in words, and the
      // command is printed so the person can run it themselves if they mean to.
      return {
        ...state,
        steps: upsert(state.steps, {
          id: frame.id ?? '',
          state: 'failed',
          refused: true,
          reason: frame.why,
          output: frame.argv ? frame.argv.join(' ') : undefined,
        }),
      }
    case 'step_needs_you':
      return {
        ...state,
        phase: 'needs-you',
        currentStepId: frame.id ?? '',
        steps: upsert(state.steps, {
          id: frame.id ?? '',
          state: 'not_run',
          needs_you: true,
          reason: frame.why,
        }),
      }
    case 'needs_you':
      return { ...state, phase: 'needs-you', asks: mergeAsks(state.asks, asksOf(frame)) }
    case 'gave_up':
      return { ...state, phase: 'failed', gaveUp: frame.reason ?? '' }
    default:
      return state
  }
}

/** A named cause as prose (R439): a fact ends on a period; a cause setup is fixing says the fix. */
export function diagnosisLine(d: SetupDiagnosis): string {
  return d.cls === 'daemon_down' ? 'Docker isn’t running — starting it.' : d.message.replace(/ -- /g, ' — ')
}

/** Pressing Stop. A decision, not a failure — so the phase goes back to `idle` rather than
 *  red, and every row the run already produced stays exactly where it is: what happened on
 *  the machine happened. */
export function stopThread(state: ThreadState): ThreadState {
  return { ...state, phase: 'idle', currentStepId: '', stopped: true }
}

/** Whether the thread has anything to show. `idle` normally means nothing has happened and
 *  the view renders nothing — but a STOPPED run is idle and has a whole transcript, and
 *  unmounting it the moment Stop was pressed is what made the record vanish with nothing
 *  said. */
export function threadVisible(thread: ThreadState): boolean {
  return (thread.phase !== 'idle' && thread.phase !== 'awaiting-brief') || thread.stopped
    || thread.messages.length > 0
}

export type RowTone = 'ok' | 'failed' | 'waiting' | 'refused' | 'skipped' | 'idle'

/** A refusal and a question are not failures, and must not be painted as one. */
export function rowTone(step: StepResult): RowTone {
  if (step.refused) return 'refused'
  if (step.needs_you) return 'waiting'
  if (step.state === 'ok') return 'ok'
  if (step.state === 'failed') return 'failed'
  if (step.state === 'skipped' || step.state === 'stopped' || step.state === 'not_run') return 'skipped'
  return 'idle'
}

export interface RecordOffer {
  /** False means the control is REPLACED by `sentence`, never disabled. */
  offered: boolean
  label: string
  sentence: string
}

/** Whether this project already HAS a recorded setup on disk.
 *
 *  Keyed off the recipe alone this was false for every v2 project ever recorded — v2 writes
 *  a RUNBOOK and leaves `recipe` null — so the card went on offering "Record this setup"
 *  after a successful save, and pressing it again rewrote the files. Either artifact is a
 *  recording. */
export function isRecorded(status: SetupStatus | null): boolean {
  return Boolean(status?.recipe || status?.runbook)
}

export function recordOffer(thread: ThreadState, recorded: boolean, cloud = false): RecordOffer {
  if (recorded) {
    return {
      offered: false,
      label: '',
      sentence: cloud
        ? 'Saved with the project — every run and every teammate starts from this'
        : 'Recorded → setup.varic.json (uncommitted, in your checkout)',
    }
  }
  if (!thread.verified) {
    return {
      offered: false,
      label: '',
      sentence: thread.whyNotRecorded
        ? `Nothing was saved — ${thread.whyNotRecorded}.`
        : 'Nothing was saved — varic only records a setup it has seen work.',
    }
  }
  return {
    offered: true,
    label: cloud ? 'Save it for the team' : 'Record this setup',
    sentence: '',
  }
}
