import { anyPending, placedOf } from './sessionMarks'
import type { BuildMarkStatus, BuildStatusResult, DraftSession } from '../types/messages'

/**
 * A session, as the panel remembers it — and the rules for keeping the list honest.
 *
 * WHAT A SESSION IS. One draft, and therefore exactly one build: `build_id` is minted once
 * when the draft is created, so pressing Build twice on one draft submits THE SAME build by
 * construction (the ingest dedups on the idempotency key). Making a session hold several
 * builds would mean minting a new id per submit — a real change to the dedup contract, not a
 * UI decision (EXTENSION_SESSIONS_PLAN §2.1). To mark more, a new draft is opened, and the
 * content script does that on the first mark after a build rather than making the designer
 * press something.
 *
 * PURE, and every rule that decides what a row SAYS lives here rather than in the renderer or
 * in panel.ts. The panel has no test environment — vitest runs in `node` and there is no
 * renderer — so anything that decides a name, a status or a URL has to be reachable without
 * one, or it is a decision nobody can check.
 */
export interface PanelSession {
  /** The draft's `build_id`. Stable from the moment the draft exists, long before a build. */
  id: string
  /** Auto-named from the page it began on; whatever the designer typed after that. */
  name: string
  /** True once the designer has renamed it — an auto-name may be refreshed, a real one never. */
  named: boolean
  /** ISO. What "newest first" sorts on. */
  created_at: string
  /** ISO once Build was accepted, '' while it is still being marked up. */
  sent_at: string
  /** How many marks it carries (live while unsent, frozen at what was sent afterwards). */
  marks: number
  /** Which pages those marks were made on, first-marked first. */
  pages: string[]
  /** '' while unsent, then the server's own word: accepted | running | done | failed. */
  status: string
  /** The server's plain-language sentence when a build ended without opening anything. */
  failure_reason: string
  /** For `See the build ↗`. Absent until the poll answers — see `linkFor`. */
  project_id?: number
  run_id?: number
  /**
   * What the build DID. Absent until a poll answers — and absent is not zero: "no
   * changes" is a claim the panel makes to a designer's face, and it may only make it
   * from a number the server actually sent.
   */
  changed?: number
  asked?: number
  skipped?: number
  /** The pull request, once the runner has opened it. */
  pr_url?: string
  /**
   * The project runs on the LOCAL plane (a desktop project). Its run lives in the
   * desktop app, and `project_id` above is the CLOUD twin's id — so its link is keyed
   * `twin`, which the desktop resolves to the local project (see `linkFor`). Absent (an
   * older backend never sends it) keeps the cloud link.
   */
  local?: boolean
  /**
   * The per-mark ledger the poll carries (EVIDENCE_THROUGH_PLAN §4) — WHICH marks changed
   * and why the others did not, not just the tallies above. Absent until a poll that
   * carries it answers; a backend that predates the ledger never sends one, and the row
   * then renders exactly what it rendered before the ledger existed. NOT `marks`, which
   * this row already uses for the count the designer made.
   */
  ledger?: BuildMarkStatus[]
}

/**
 * What a row SAYS, once the status alone stops being enough.
 *
 * THE CASE THIS EXISTS FOR. A build whose every mark came back class C finishes `done`,
 * with every node in the workflow green, having changed nothing — the arc skipped
 * honestly, and skipping honestly is a successful run of the arc. A panel that renders
 * the status verbatim tells that designer their build succeeded, and they go looking for
 * a pull request that was never opened. That is a real afternoon lost.
 */
export type Outcome =
  | 'draft'
  | 'sent'
  | 'building'
  // Queued, and the runner has not opened the pull request yet. NOT `done`: the build's own
  // status settles at the report step, minutes before the code is delivered, so a row that
  // rendered the build status verbatim said "done" while the workflow run was still parked
  // waiting — two surfaces telling one designer two different things.
  | 'delivering'
  | 'done'
  | 'nothing'
  | 'needs-you'
  | 'failed'

export function outcomeOf(session: PanelSession): Outcome {
  if (session.sent_at === '') return 'draft'
  if (session.status === 'failed') return 'failed'
  // A PENDING MARK OUTRANKS EVERY TERMINAL WORD. The build's status settles at the report
  // step and the tallies land with it — minutes before the marks themselves are worked
  // through — so a build still visibly in progress would wear the amber "no changes" pill,
  // "0 of 5 changed" and "Nothing was changed". While any ledger mark is
  // pending the only honest at-a-glance state is the in-flight one.
  if (session.ledger !== undefined && anyPending(session.ledger)) return 'building'
  if (session.status !== 'done') return session.status === 'running' ? 'building' : 'sent'
  // Settled, marks and all. Now what was placed decides — see placedIn.
  const placed = placedIn(session)
  if (placed === undefined) return 'done'
  if (placed > 0) {
    // Done means DELIVERED. Until the pull request exists it is still moving; once the wait
    // window has passed with nothing claiming the tickets, `done` is the honest word and the
    // row's own sentence says no runner took them.
    return session.pr_url || isSettled(session) ? 'done' : 'delivering'
  }
  if ((session.asked ?? 0) > 0) return 'needs-you'
  return 'nothing'
}

/**
 * How many marks were actually placed. The settled ledger, when the poll carried one, is
 * the truth — the tallies land at the report step and can lag or disagree; they cover
 * builds polled off a backend that predates the ledger. `undefined` means nobody has said,
 * which is never a licence to claim "no changes".
 */
function placedIn(session: PanelSession): number | undefined {
  if (session.ledger !== undefined && session.ledger.length > 0) return placedOf(session.ledger)
  return session.changed
}

/**
 * The sentence under a row that did not simply work. '' when the status says it all.
 *
 * Says what happened AND what to do about it. "Nothing was changed" on its own is the
 * same dead end as a green tick — a designer cannot act on it without knowing that a
 * region scribble is always a question, never a diff.
 */
export function explain(session: PanelSession): string {
  const outcome = outcomeOf(session)
  if (outcome === 'failed') return session.failure_reason
  const skipped = session.skipped ?? 0
  const asked = session.asked ?? 0
  if (outcome === 'needs-you') {
    return `${asked} mark${asked === 1 ? '' : 's'} came back as a question — open the build to answer.`
  }
  if (outcome === 'nothing') {
    // With the per-mark ledger on the row, the marks themselves say why — repeating the
    // old generality over them would bury the specific reasons under a paragraph. The
    // long sentence survives for builds polled off a backend that sent no ledger.
    if (session.ledger !== undefined && session.ledger.length > 0) {
      return 'Nothing was changed — each mark below says why.'
    }
    return (
      `Nothing was changed. ${skipped} mark${skipped === 1 ? '' : 's'} could not be ` +
      'pinned to code with enough confidence to edit it, and this install cannot ask you ' +
      "about them. Region and drawing marks are always questions; a text or spacing mark " +
      'on an element with a stable selector is what becomes a diff.'
    )
  }
  // CHANGED, BUT NO PULL REQUEST YET — and the row was silent about it, so pressing it
  // opened the workflow run and looked like the PR link was simply missing. The build ends
  // at "tickets queued"; a runner claims them and opens the PR minutes later, and if no
  // runner is running it never comes. Both cases have to say so.
  const changed = session.changed ?? 0
  // `delivering` while the wait is live; `done` once it has lapsed with nothing claiming
  // the tickets — both need the sentence, and they need a different one.
  if ((outcome === 'delivering' || outcome === 'done') && changed > 0 && !session.pr_url) {
    const n = `${changed} change${changed === 1 ? '' : 's'}`
    return isSettled(session)
      ? `${n} queued, but no runner has opened a pull request for them. Start one and it ` +
        'will pick them up.'
      : `${n} queued. The pull request appears here as soon as a runner opens it.`
  }
  return ''
}

/** The statuses the ARC will never move again. */
const SETTLED = ['done', 'failed']

/**
 * Nothing more will change on this row, so nothing more needs asking about.
 *
 * A `done` build is NOT the end of the story: the runner claims its tickets minutes
 * later and only then is there a pull request, which arrives on this same poll. So a
 * build that queued changes stays live until its PR is known — otherwise the panel stops
 * asking exactly one poll before the answer it is waiting for.
 *
 * A build that changed nothing has no PR coming and settles immediately; so does a
 * failure. `changed === undefined` means the server has not said yet, which is a reason
 * to keep asking, not to stop.
 */
/**
 * How long a settled build keeps being asked about while its pull request is opened. The
 * runner claims within seconds and a small job takes a few minutes; past this the honest
 * reading is that no runner is coming, and a panel left open must not poll until the
 * browser closes.
 */
export const PR_WAIT_MS = 10 * 60 * 1000

export function isSettled(session: PanelSession, now: number = Date.now()): boolean {
  if (session.sent_at === '' || !SETTLED.includes(session.status)) return false
  if (session.status === 'failed') return true
  // A `done` status over a ledger with pending marks is a build still being worked
  // through (the outcomes are written mark by mark, after the status settles), so the
  // early settles below do not apply — the poll is exactly what will move those marks.
  // Bounded by the same wait the missing PR gets: past it, a forever-pending mark is a
  // server defect, not a reason to poll until the browser closes.
  const pending = session.ledger !== undefined && anyPending(session.ledger)
  if (!pending) {
    const placed = placedIn(session)
    if (placed !== undefined && placed === 0) return true
    if (session.pr_url) return true
  }
  const sent = new Date(session.sent_at).getTime()
  return !Number.isNaN(sent) && now - sent > PR_WAIT_MS
}

/** Sent, and still moving — the rows worth asking the server about. */
export function polling(sessions: PanelSession[], now: number = Date.now()): PanelSession[] {
  return sessions.filter((s) => s.sent_at !== '' && !isSettled(s, now))
}

/**
 * What a session is called before anybody names it.
 *
 * The page's own title, which is what the designer was looking at ("Pricing — Test Co").
 * A page with no title falls back to the route the panel is showing, and a tab with neither
 * gets a word rather than an empty row — a list of blank names is not a list.
 */
export function autoName(title: string, route: string): string {
  const clean = title.trim()
  if (clean !== '') return clean
  const path = route.trim()
  return path === '' ? 'Untitled session' : path
}

/**
 * Fold the CURRENT draft into the list: the live row, created on the first sight of a draft
 * and updated in place after that.
 *
 * NEVER OVERWRITES A NAME THE DESIGNER TYPED (`named`). It does refresh an auto-name while
 * the session is still empty, because a designer who opens the panel on /pricing, changes
 * their mind and walks to /demo before marking anything has not started a session about
 * pricing. Once there is a mark, the name freezes: the first page marked is what it is about.
 */
export function syncCurrent(
  sessions: PanelSession[],
  draft: DraftSession,
  marks: number,
  route: string,
): PanelSession[] {
  const found = sessions.find((s) => s.id === draft.build_id)
  if (found === undefined) {
    return [
      {
        id: draft.build_id,
        name: autoName(draft.title, route),
        named: false,
        created_at: draft.created_at,
        sent_at: draft.sent_at,
        marks,
        pages: draft.pages,
        status: draft.sent_at === '' ? '' : 'accepted',
        failure_reason: '',
      },
      ...sessions,
    ]
  }
  return sessions.map((s) =>
    s.id !== draft.build_id
      ? s
      : {
          ...s,
          name: s.named || marks > 0 ? s.name : autoName(draft.title, route),
          // The draft's own stamp wins over ours: a build accepted while the panel was
          // closed still has to read as sent when it comes back.
          sent_at: s.sent_at !== '' ? s.sent_at : draft.sent_at,
          status: s.status === '' && draft.sent_at !== '' ? 'accepted' : s.status,
          marks,
          pages: draft.pages,
        },
  )
}

/** Stamp the session that was just accepted. `buildId` is the SERVER's id for it. */
export function markSent(
  sessions: PanelSession[],
  id: string,
  buildId: string,
  at: string,
): PanelSession[] {
  return sessions.map((s) =>
    s.id !== id ? s : { ...s, id: buildId || s.id, sent_at: at, status: 'accepted' },
  )
}

/** Rename. Blank is refused rather than stored — a row with no name cannot be pointed at. */
export function rename(sessions: PanelSession[], id: string, name: string): PanelSession[] {
  const clean = name.trim()
  if (clean === '') return sessions
  return sessions.map((s) => (s.id !== id ? s : { ...s, name: clean, named: true }))
}

/**
 * Fold a poll answer in.
 *
 * A FAILED POLL CHANGES NOTHING. It is called on a timer, and a dead network or an expired
 * token must not rewrite a row that was fine a second ago — the row keeps the last thing the
 * server actually said. `project_id` and `run_id` are only ever written, never cleared: the
 * run is created after the 202, so the first poll legitimately has no run and a later one
 * does, and a build with no run at all keeps neither.
 */
export function applyStatus(
  sessions: PanelSession[],
  answer: BuildStatusResult,
): PanelSession[] {
  if (!answer.ok) return sessions
  const at = sessions.findIndex((s) => s.id === answer.build_id)
  if (at === -1) return sessions
  const before = sessions[at]
  // The ledger is an ARRAY, so a fresh copy arrives on every poll — folded in by
  // reference it would defeat `unchanged` below and cost a storage write and a full
  // repaint every five seconds. Same content keeps the row's OWN array.
  const sameLedger =
    answer.marks !== undefined &&
    before.ledger !== undefined &&
    JSON.stringify(before.ledger) === JSON.stringify(answer.marks)
  const after: PanelSession = {
    ...before,
    status: answer.status || before.status,
    failure_reason: answer.failure_reason || before.failure_reason,
    ...(answer.project_id !== undefined ? { project_id: answer.project_id } : {}),
    ...(answer.run_id !== undefined ? { run_id: answer.run_id } : {}),
    ...(answer.changed !== undefined ? { changed: answer.changed } : {}),
    ...(answer.asked !== undefined ? { asked: answer.asked } : {}),
    ...(answer.skipped !== undefined ? { skipped: answer.skipped } : {}),
    // NEVER CLEARED once seen. The PR is opened by the runner minutes after the
    // build settles, so the poll that first reports `done` legitimately has no url
    // and a later one does.
    ...(answer.pr_url ? { pr_url: answer.pr_url } : {}),
    ...(answer.marks !== undefined
      ? { ledger: sameLedger ? before.ledger : answer.marks }
      : {}),
    ...(answer.local !== undefined ? { local: answer.local } : {}),
  }
  if (unchanged(before, after)) return sessions
  const next = [...sessions]
  next[at] = after
  return next
}

/**
 * SAME ARRAY MEANS NOTHING MOVED, and the caller is built on that.
 *
 * `sessionController.pollOnce` writes `chrome.storage.session` and repaints the whole list
 * when `applyStatus` hands back a different array. This used to end in `sessions.map(...)`,
 * which allocates a fresh array whether or not a single field changed — so the condition was
 * true on the first live row of every tick, and a poll that learned nothing still cost a
 * storage write and a full repaint (which replaces `listwrap` outright, re-resolves the tab
 * id and re-messages the worker for crop bytes) every five seconds.
 *
 * Compared by KEY SET AND VALUES rather than against a hand-listed set of fields: `after` is
 * `{...before}` plus whatever the answer carried, so a field added to the row later is
 * covered without anybody remembering to add it here. A gained optional key counts as a
 * change even when every key that already existed still matches.
 */
function unchanged(before: PanelSession, after: PanelSession): boolean {
  const keys = Object.keys(after) as (keyof PanelSession)[]
  if (keys.length !== Object.keys(before).length) return false
  return keys.every((key) => after[key] === before[key])
}

/** Newest first (§2.1). Ties break on id so the order is stable across repaints. */
export function newestFirst(sessions: PanelSession[]): PanelSession[] {
  return [...sessions].sort((a, b) =>
    a.created_at === b.created_at
      ? b.id.localeCompare(a.id)
      : b.created_at.localeCompare(a.created_at),
  )
}

/**
 * Where `See the build ↗` goes — or `null` when there is nowhere honest to send anyone yet.
 *
 * THREE CASES, and the middle one is the whole reason this returns a string rather than
 * building the URL at the call site:
 *
 *   run known      -> the workflow run, opened at the run
 *   project known  -> the Workflows tab, no run selected. Either the run does not exist yet
 *                     (it is created after the 202) or it never will — with no active Pointer
 *                     workflow the build runs down the arc's own celery task and no
 *                     WorkflowRun row is written at all (§3.2c). Both are the same link.
 *   neither        -> null. Nothing has been polled successfully yet; the button says so
 *                     rather than opening a page about somebody else's project.
 */
export function linkFor(appBase: string, session: PanelSession): string | null {
  if (session.project_id === undefined) return null
  // `/open`, NOT `/devtools`. Since the desktop-only pivot the browser app no longer has a
  // DevTools page to land on — that route folds into the download page — so this points at
  // the hand-off interstitial, which fires `varic://open?…` at the installed app and offers
  // the download when nothing answers. ONE VOCABULARY (project_id or twin / tab / run)
  // spans this link, the interstitial and the desktop's lib/deeplink.js parser, so there
  // is no translation step to drift.
  //
  // A LOCAL-plane build is keyed `twin`, NEVER `project_id`. The poll's `project_id` is
  // the CLOUD twin's id, and desktop ids and cloud ids both count from 1 — `project_id=3`
  // would open whichever desktop project happens to be third. `twin=3` is what the
  // desktop resolves to the local project. A cloud build keeps `project_id`.
  //
  // Note the caller prefers `pr_url` when the build has opened one (panel.ts), so this is
  // reached mainly for a run still in flight — the case where the app is the only place
  // with anything to show.
  const key = session.local === true ? 'twin' : 'project_id'
  const base = `${appBase}/open?${key}=${session.project_id}&tab=workflows`
  return session.run_id === undefined ? base : `${base}&run=${session.run_id}`
}

/**
 * Reviving what came out of `chrome.storage.session`.
 *
 * Storage survives the worker, not the extension update that changed this shape, so every
 * field is checked and a row that is not one is dropped. A dropped row costs the designer a
 * line of history; a trusted one costs them a panel that throws on load and shows nothing.
 */
export function reviveSessions(value: unknown[]): PanelSession[] {
  const out: PanelSession[] = []
  for (const raw of value) {
    if (typeof raw !== 'object' || raw === null) continue
    const r = raw as Partial<PanelSession>
    if (typeof r.id !== 'string' || r.id === '') continue
    out.push({
      id: r.id,
      name: typeof r.name === 'string' && r.name !== '' ? r.name : 'Untitled session',
      named: r.named === true,
      created_at: typeof r.created_at === 'string' ? r.created_at : '',
      sent_at: typeof r.sent_at === 'string' ? r.sent_at : '',
      marks: typeof r.marks === 'number' ? r.marks : 0,
      pages: Array.isArray(r.pages) ? r.pages.filter((p) => typeof p === 'string') : [],
      status: typeof r.status === 'string' ? r.status : '',
      failure_reason: typeof r.failure_reason === 'string' ? r.failure_reason : '',
      ...(typeof r.project_id === 'number' ? { project_id: r.project_id } : {}),
      ...(typeof r.run_id === 'number' ? { run_id: r.run_id } : {}),
      ...(typeof r.changed === 'number' ? { changed: r.changed } : {}),
      ...(typeof r.asked === 'number' ? { asked: r.asked } : {}),
      ...(typeof r.skipped === 'number' ? { skipped: r.skipped } : {}),
      ...(typeof r.pr_url === 'string' && r.pr_url !== '' ? { pr_url: r.pr_url } : {}),
      ...(Array.isArray(r.ledger) ? { ledger: reviveLedger(r.ledger) } : {}),
      ...(typeof r.local === 'boolean' ? { local: r.local } : {}),
    })
  }
  return out
}

/** The stored ledger, field by field — same trust level as everything else in storage. */
function reviveLedger(value: unknown[]): BuildMarkStatus[] {
  const str = (v: unknown) => (typeof v === 'string' ? v : '')
  const out: BuildMarkStatus[] = []
  for (const raw of value) {
    if (typeof raw !== 'object' || raw === null) continue
    const r = raw as Record<string, unknown>
    out.push({
      key: str(r.key),
      mode: str(r.mode),
      label: str(r.label),
      outcome: str(r.outcome),
      reason: str(r.reason),
      commit: str(r.commit),
    })
  }
  return out
}
