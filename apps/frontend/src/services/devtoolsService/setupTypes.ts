// "How to run this project" — the wire shapes.
//
// Mirrors `services/setup_core/model.py`. A field either side omits is client-defaulted, the
// same rule the preview types follow, so an older orchestrator does not break a newer panel.

export type PredicateKind =
  | 'exit_zero' | 'http_ok' | 'port_listening' | 'port_free' | 'file_exists' | 'cmd_exit_zero'

export interface SetupPredicate {
  kind: PredicateKind
  url?: string
  status?: number
  contains?: string
  port?: number
  path?: string
  argv?: string[]
  timeout_s?: number
}

export type StepKind = 'shell' | 'service' | 'check'

export interface SetupStep {
  id: string
  kind: StepKind
  argv: string[]
  cwd?: string
  /** NAMES only. A value never travels on this wire. */
  env_names?: string[]
  stdin?: string
  timeout_s?: number
  precondition?: SetupPredicate | null
  predicate?: SetupPredicate | null
  readiness?: SetupPredicate | null
  capture?: { var: string; regex: string } | null
  /** What in the repo justified this step, naming the file. Rendered under the command. */
  because: string
}

export interface SetupRequirement {
  id: string
  kind: 'secret' | 'file' | 'consent' | 'tool'
  name: string
  lands_in?: string
  where_from?: string
  why?: string
  required?: boolean
}

export interface SetupVerified {
  status: 'never' | 'ok' | 'failed'
  at?: string
  commit?: string
  by?: string
  machine?: { os?: string; arch?: string; docker?: string }
  classifier_version?: number
  replays?: Array<{ user?: string; at?: string; result?: string; first_failed_step?: string }>
}

export interface SetupRecipe {
  schema_version: number
  repo_sig?: string
  project_ref?: string
  runtime_needs?: Array<{ tool: string; wants?: string; version?: string; source?: string }>
  variables?: Record<string, { default?: string; resolve?: string } | string>
  /** Agent-owned. Replaced wholesale by a green capture. */
  system_steps: SetupStep[]
  /** Human-owned. A capture never touches these, and they always run last. */
  user_steps: SetupStep[]
  requires?: SetupRequirement[]
  /** ALL must pass. An empty set can never verify. */
  end_predicate: SetupPredicate[]
  verified: SetupVerified
  generated_by?: 'observed' | 'human'
}

export type StepState = 'ok' | 'failed' | 'skipped' | 'stopped' | 'not_run'

export interface StepResult {
  id: string
  state: StepState
  reason?: string
  exit_code?: number | null
  duration_s?: number
  output?: string
  /** varic will not run this at all — the command is printed instead. */
  refused?: boolean
  /** It is waiting on a person, not broken. */
  needs_you?: boolean
}

export interface SetupReport {
  steps: StepResult[]
  end_passed: boolean
  end_details: Array<{ kind: string; passed: boolean; detail: string }>
  verified: boolean
  why_not_verified: string
  side_effects: Array<{ what: string; detail: string }>
}

/** The newest capture attempt, however it ended — including one that happened with nobody
 *  looking.
 *
 *  THE STATES ARE FOUR, AND A SKIP IS NOT A FAILURE. `failed` means a run happened and
 *  produced no recipe (a refusal and "it needed your say-so" are failures too — the nuance is
 *  in the reason, not in a fifth state). `skipped` means varic NEVER TRIED, and there is
 *  therefore no event to date and nothing to paint red. `stopped` means a person closed the
 *  page on it. `running` is the live row's own state and belongs to the running surface, not
 *  to the last-attempt line.
 *
 *  `reason` is what that run itself said, and the surface renders it VERBATIM as its own
 *  sentence — the orchestrator guarantees it is one (`setup_session._sentence`). There is no
 *  transcript to open: the frames go with the connection they were written for. */
export interface SetupLastAttempt {
  state: 'running' | 'done' | 'failed' | 'skipped' | 'stopped'
  reason: string
  at: string
  /** '' on a row written before origin was recorded. Neither 'auto' nor 'manual'. */
  origin: 'auto' | 'manual' | ''
  /** A `failed` row the SANDBOX ended — its egress allowlist refused a host the project
   *  needed. A limit of the deployment, not a fault of the project, so nothing paints it red. */
  blocked?: boolean
}

/** The 202 a capture answers with when no box is connected: queued, no stream (R425). */
export interface SetupQueued {
  state: 'queued'
  work_id: number
  reason: string
}

export interface SetupStatus {
  supported: boolean
  reason?: string
  /** Whether this plane can honour a Stop at all. The SERVER says it, because the plane's
   *  own route is the only thing that knows. True on the laptop and on a box; false only on
   *  a project whose setup is turned off. ABSENT MEANS TRUE — it is additive on a superset
   *  mirror, and an older orchestrator that never heard of it is a local plane.
   *
   *  It also stands for "this plane emits per-step frames", because they are the same loop:
   *  a cancel the agent honours at command boundaries is exactly the loop that emits steps.
   *  See `useSetupGates.ts`. */
  can_stop?: boolean
  /** The run happens in a sandbox thrown away afterwards (a box's cage), so nothing stays up
   *  and "not running now" is the resting state. For the WORDS only — controls read
   *  `can_stop`. Absent on the laptop. */
  sandboxed?: boolean
  running?: boolean
  /** Who started the run that is going: 'auto' is the create-time try nobody asked to watch.
   *  Absent when nothing is running — `status_extras` OMITS these keys rather than emptying
   *  them, so an empty string is never a value either of them takes. */
  running_origin?: 'auto' | 'manual'
  /** WHICH kind of run holds the project's one slot: 'capture' works out how to run it,
   *  'replay' starts it up from what was already recorded. Both make `running` true, and
   *  every surface that reports a run said "setting this up" about either until this
   *  existed. Absent for the same reason `running_origin` is: a claim another process holds
   *  is not one this one can describe. */
  running_kind?: 'capture' | 'replay'
  running_since?: string
  /** Stop was taken and the run has not let go yet: the server's word, so a reload says so. */
  stopping?: boolean
  /** A press made while no box was connected: waiting, not running (R425). Omitted when
   *  nothing waits. `queued_reason` is the server's sentence for why. */
  queued?: boolean
  queued_reason?: string
  last_attempt?: SetupLastAttempt
  /** The conversation, as `setup_core.transcript` keeps it on both planes: what a page that
   *  reloads mid-run rebuilds its whole thread from. */
  transcript?: TranscriptEntry[]
  /** The questions still open: asked, not answered, not ended by a Stop since. */
  pending_asks?: SetupAsk[]
  state?: ConversationState
  /** Said while the last run's Stop landed: the opening of the next run, not sent yet. */
  queued_messages?: string[]
  /** Nothing recorded, nothing said, never run: the one moment the mode chooser shows. */
  first_time?: boolean
  /** "I'll tell you how" chosen and nothing sent yet: the page goes straight to the brief. */
  mode?: 'tell' | ''
  /** Auto runs machine-level steps without asking (destructive ones and secrets still ask);
   *  Manual asks first. Remembered per project; absent on an older server means Manual. */
  autonomy?: Autonomy
  /** What the run is doing right now, the box's latest snapshot; {} with nothing live (R733). */
  live_status?: SetupLiveStatus
  /** The model setup runs on and what this plane can run (R732). Absent on an older server. */
  setup_model?: SetupModelBlock
  recipe: SetupRecipe | null
  /** null: unreachable by construction — nothing stays up on this plane after a run. */
  healthy?: boolean | null
  health_details?: Array<{ kind: string; passed: boolean; detail: string }>
  /** Setup v2 keeps a RUNBOOK on disk (SETUP.md), which is the artifact a person reads and
   *  edits. Returned as it is RIGHT NOW, so an edit of theirs is what comes back — not what
   *  the agent originally wrote. Empty on a v1 project. */
  runbook?: string
  runbook_path?: string
  /** The COMMITTED half: the same knowledge the runbook states in prose, in the form a
   *  machine runs. Its presence is what makes a teammate's clone replayable rather than a
   *  document they retype. */
  plan_path?: string
  /** Whether "Start it up" can actually do anything. A runbook with no plan beside it is
   *  worth showing and cannot be run. */
  replayable?: boolean
  /** False when this arrived with the repo: somebody else proved it and committed it, and
   *  this machine has never run it. */
  recorded_here?: boolean
  /** Honesty about age, never a trigger. The recipe was proved at `recorded_at_commit`; this
   *  checkout is at `head_commit`. Most commits do not touch how a project boots, so a
   *  difference is worth SAYING and never worth re-running the agent over. */
  recorded_at_commit?: string
  head_commit?: string
  stale_commit?: boolean
  app_url?: string
  partial?: boolean
  invented?: Array<{ name?: string; why?: string }>
  /** Which plane proved it: `{where: 'cage', image}` means a container recipe, which needs a
   *  container to replay. */
  where?: { where?: string; image?: string }
}

export interface SetupAsk {
  /** Set on every ask a conversation raises; answered by `{answer: {id, value}}`. */
  id?: string
  kind: string
  /** A permission's command, or a secret's variable name. */
  name?: string
  question?: string
  options?: string[]
  recommended?: string
  lands_in?: string
  why?: string
  /** A permission's KIND (`containers`, `install:jq`): one yes covers every spelling of it. */
  key?: string
}

export type Autonomy = 'auto' | 'manual'

/** `setup_engine.live.snapshot` as the server keeps it, stamped `at` (epoch seconds). */
export interface SetupLiveStatus {
  state?: ConversationState | string
  command?: string
  command_s?: number
  done?: number
  failed?: number
  last_failed?: string
  questions?: number
  elapsed_s?: number
  /** Null when the run has no budget (yet). */
  left_s?: number | null
  at?: number
}

/** `devtools/setup_pick.block`. `models` are `GET /harnesses/` rows this plane can run. */
export interface SetupModelBlock {
  /** The model setup runs on: the pick, else the default the first run will fix. '' only for
   *  a project with no AI and nothing picked. */
  picked: string
  models: Array<{ id: string; name: string; provider?: string; runtime?: string; capabilities?: string[];
    reasoning_levels?: string[]; context_window?: number; default_reasoning_level?: string; source?: string }>
  /** Providers whose credential setup can spend here. */
  connected: string[]
  /** Providers setup can run on here; the rest are blocked in the picker, so it offers only
   *  what the server takes (gateways, typed ids). */
  runnable: string[]
  /** What the pick lacks here, '' when nothing. */
  missing: string
}

/** Varic's own account of a run it stopped at a limit: never the agent's words. */
export interface SetupStopReport {
  why: string
  failed: string
  /** One line per attempt. */
  tried: string[]
  /** The one thing the person must do next. */
  you_do: string
  /** The step that was spent, how many attempts there were, and the working minutes used. */
  step?: string
  tries?: number
  minutes?: number
  /** 'limit': Varic stopped it (the fields above); 'blocked': it named what stops it (R745). */
  kind?: 'limit' | 'blocked'
  /** The real cause in one sentence. */
  cause?: string
  /** How production runs it, from the repository's deploy files. */
  production?: string
  /** What is different here: architecture, OS, a system package, the branch. */
  differs?: string[]
}

export interface SetupDiagnosis {
  cls: 'disk_full' | 'port_in_use' | 'daemon_down' | 'wrong_runtime' | 'sandbox'
  message: string
  action?: string
}

export type ConversationState = 'idle' | 'working' | 'waiting_for_you' | 'done' | 'paused' | 'stopped'

export type TranscriptEntry =
  | { kind: 'you' | 'said'; text: string }
  /** A status question and Varic's reply (R733): drawn as both, moves nothing. */
  | { kind: 'status'; asked: string; text: string }
  | { kind: 'ask'; ask: SetupAsk }
  | { kind: 'answered'; id: string; value: unknown }
  /** Withdrawn unanswered: the run finished or stopped with it open. Not an answer. */
  | { kind: 'ask_closed'; id: string; why?: string }
  /** Auto ran this command without asking. */
  | { kind: 'auto'; name: string; key: string }
  | { kind: 'step'; id: string; state: string; why?: string; exit_code?: number | null }
  | {
    kind: 'verdict'; verified: boolean; partial: boolean; blocked_by: string; why_not_recorded: string; app_url: string
    /** The latest verdict only: what Save needs, so an unsaved result survives a Stop or a quit. */
    runbook?: string; end_check?: unknown[]; invented?: Array<{ name?: string; why?: string }>; commands?: unknown[]
    why_partial?: string; weak_check?: string; stop_report?: SetupStopReport | null
    /** Verified earlier in the conversation; its check fails now. */
    down_now?: boolean
  }
  /** `why`: set when the run did not end by the person's Stop (the app was closed under it). */
  | { kind: 'state'; state: ConversationState; why?: string }
  | { kind: 'secret'; name: string }
  | { kind: 'retry'; attempt: number; action?: string }

/** One frame off the capture/run stream. Exactly one terminal frame ends it.
 *
 *  EVERY field the stream can carry is declared here, including the ones the reducer only
 *  passes through. The four scan-phase events (`reading`, `thinking`, `still_working`,
 *  `fix_applied`) were emitted for weeks against a type that did not name their payload, so
 *  the reducer read them through an inline cast and then dropped them on `default:` — an
 *  always-empty scan trace that no type error ever pointed at. */
export interface SetupFrame {
  kind: 'event' | 'done' | 'error'
  /** THE REFUSAL ENVELOPE: `{"error": "…"}` with no `kind` at all, the shape a route that
   *  refused the request outright writes. Terminal, carrying that text — never an unknown
   *  frame that later becomes "the connection dropped". See `setupFrameEnd.ts`. */
  error?: unknown
  /** A terminal frame that is a STOP: the person ended the run. Not a failure, so the
   *  reducer must not take the `done`-and-unverified road into `failed`. `detail` carries
   *  the server's sentence for what stopping did and what it left running. */
  stopped?: boolean
  /** A terminal `error` frame that NOTHING VARIC DOES ON ITS OWN CHANGES — today, the
   *  in-container egress allowlist refusing a host an install needed. It takes the blocked
   *  road rather than the failed one precisely so no surface offers a retry: the next run
   *  hits the identical wall. */
  blocked?: boolean
  /** The run already wrote its own row, so there is nothing for this page to record. Set on
   *  the cloud terminal frame, where the task persists before the frame is emitted — without
   *  it "Save it for the team" flashes between the frame landing and the status re-read, and
   *  a press writes the same thing a second time. */
  stored?: boolean
  /** `live_status` — what the run is doing right now (R733). */
  status?: SetupLiveStatus
  /** `said` / `you_said` — a line of the conversation. Server-masked. */
  text?: string
  /** `answered` — the answer to ask `id`. */
  value?: unknown
  /** `secret_saved` — the variable saved as a project secret. Never its value.
   *  `auto_allowed` — the command Auto ran without asking. */
  name?: string
  /** `auto_allowed` — the kind of action it was (`containers`). */
  key?: string
  /** `step_finished` of a failed command — varic's reading of why, in plain words. */
  diagnosis?: SetupDiagnosis | null
  /** `waiting` — the asks still open. */
  pending?: SetupAsk[]
  /** `done` / `waiting` mid-stream: the judged outcome, as the terminal frame renders it. */
  frame?: SetupFrame | null
  /** A terminal frame for a conversation that PAUSED (30 minutes idle), not one that ended. */
  paused?: boolean
  /** `event: 'follow'`: the server let this request go at its bound and names the body to
   *  post next to keep following the SAME run. `setupApi` posts it; nothing renders it. */
  body?: Record<string, unknown>
  event?: string
  id?: string
  why?: string
  detail?: string
  argv?: string[]
  destructive?: boolean
  state?: StepState
  duration_s?: number
  /** A failed command's exit status: it ran and failed, it did not "not finish". */
  exit_code?: number | null
  verified?: boolean
  recipe?: SetupRecipe | null
  /** The steps as PROPOSED, present even when the run failed and nothing was recorded. */
  plan?: SetupStep[]
  report?: SetupReport | null
  asks?: SetupAsk[]
  /** `needs_you` arrives in the SINGULAR off the executor; only the terminal frame pluralises. */
  ask?: SetupAsk
  rejected?: string[]
  why_not_recorded?: string
  /** Setup v2's terminal frame. The RUNBOOK is the artifact now (D6): prose a teammate
   *  follows, which a person edits freely. `recipe` is null on these runs. */
  runbook?: string
  /** The raw commands the agent ran. What the CACHE needs — `report.steps` are display rows
   *  and carry no argv, so sending those instead makes replay impossible. */
  commands?: unknown[]
  app_url?: string
  end_check?: unknown[]
  /** True when the run came up only on a value the agent MADE UP. It is not verified: a
   *  value nobody found cannot be evidence the project works (R384). */
  partial?: boolean
  why_partial?: string
  /** Every value it invented, by name, with why. Empty on an honest verified run. */
  invented?: Array<{ name?: string; why?: string }>
  /** Set when the end check only asks whether something is alive. Not a refusal — an
   *  API-only service may have nothing else to ask — but the person should know which
   *  they got: a process answering is not an app working. */
  weak_check?: string
  /** Varic stopped it at a limit: a step failed three times, or the time budget ran out. */
  stop_report?: SetupStopReport | null
  /** It was verified earlier in this conversation, and its end check fails now (R439). */
  down_now?: boolean
  /** What a PERSON must decide before this project can run anywhere — a runtime version
   *  this machine lacks, a tool needing a machine-wide install, a file only a teammate has.
   *  Not a failure of the run: the run found the answer. */
  blocked_by?: string
  /** `reading` — the path or pattern the planner just looked at. */
  what?: string
  /** `thinking` — the tool call about to be made, and whether the harness forced it. */
  call?: string
  forcing?: string
  /** `scanned` — counts only. The probe reports how many, never which. */
  tools?: number
  pins?: number
  /** `scanned` — what the REPO scan found: folders that look runnable, and the specs the
   *  project already carries. Counts, for the same reason as the probe's. */
  units?: number
  specs?: number
  /** `planned` — how many steps the plan proposed. */
  steps?: number
  /** `plan_rejected` / `fix_rejected` — the validator's complaints, verbatim. */
  problems?: string[]
  /** `plan_rejected` — true when the model is being asked to correct it. A refusal under
   *  retry is not a terminal state and must not paint the thread as failed. */
  retrying?: boolean
  /** `gave_up` — the model's own words for why it stopped. */
  reason?: string
  /** `step_skipped` — the precondition already held, so nothing ran. */
  satisfied?: boolean
  /** `fix_applied` — what the fix did, and which attempt this is. */
  action?: string
  attempt?: number
  /** `torn_down` — what the runner stopped on the way out. */
  ids?: string[]
  /** `run_finished` — the executor's own summary. The terminal frame is authoritative. */
  end_passed?: boolean
}
