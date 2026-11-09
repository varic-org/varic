import { esc, trunc } from './escape'
import type { BuildMarkStatus } from '../types/messages'

/**
 * The per-mark ledger, rendered where the human is (EVIDENCE_THROUGH_PLAN §4).
 *
 * "3 of 4 changed" is a claim about WHICH marks, and this module is the panel's half of
 * the promise that nothing is ever silently skipped: every ledger row the poll carries is
 * drawn, outcome first, with its reason when it has one. The mapping and the counting are
 * pure and live here — not in the renderer — for the same reason sessions.ts is pure: the
 * panel has no test DOM, so anything that decides what a designer is told has to be
 * checkable without one.
 *
 * HISTORICAL OUTCOMES ARE STILL OUTCOMES. Old builds hold resolver-era decisions
 * (`applied`, `applied_flagged`, `asked`, `skipped`); a list that rendered them as
 * question marks would tell a designer their finished build broke. They map onto the new
 * vocabulary instead: applied is placed, skipped is could-not-place with its reason.
 */

/** How a row is DRAWN — the four looks, not the eight outcome strings. */
export type MarkLook =
  /** A commit carries it: green check. */
  | 'placed'
  /** Still being worked on: neutral pulsing dot. */
  | 'pending'
  /** Settled without a change and without alarm (a question, an unknown word): static dot. */
  | 'neutral'
  /** Worth the designer's eyes: amber warning. */
  | 'attention'

export function markLook(outcome: string): MarkLook {
  switch (outcome) {
    case 'placed':
    case 'applied':
    case 'applied_flagged':
      return 'placed'
    case 'pending':
      return 'pending'
    case 'could_not_place':
    case 'no_outcome':
    case 'skipped':
      return 'attention'
    // `asked` (historical) and any outcome this build of the extension does not know:
    // neutral. An unknown word makes no claim — amber would be a false alarm, green a
    // false promise — and the reason line still says whatever the server said.
    default:
      return 'neutral'
  }
}

/**
 * The reason the row shows. Usually the server's own sentence; `no_outcome` with no
 * sentence still owes the designer words — a bug surfaced must not render as a blank.
 */
export function markReason(mark: BuildMarkStatus): string {
  if (mark.reason !== '') return mark.reason
  return mark.outcome === 'no_outcome' ? 'no outcome reported' : ''
}

/** The 7-char sha the PR conversation uses, or '' when no commit carries this mark yet. */
export function shortSha(commit: string): string {
  return commit.slice(0, 7)
}

/** How many marks a commit actually carries — what the verdicts count. */
export function placedOf(marks: BuildMarkStatus[]): number {
  return marks.filter((m) => markLook(m.outcome) === 'placed').length
}

/**
 * Whether any mark is still being worked on. A pending mark is the build saying it is not
 * finished with this row — whatever the build's own status or tallies claim — so this is
 * what gates every terminal word the row could say (sessions.ts reads it too).
 */
export function anyPending(marks: BuildMarkStatus[]): boolean {
  return marks.some((m) => markLook(m.outcome) === 'pending')
}

/** `2 of 4 changed` — placed count over total, the row's one-line verdict. */
export function summaryLine(marks: BuildMarkStatus[]): string {
  return `${placedOf(marks)} of ${marks.length} changed`
}

/**
 * The closed accordion's one line. The verdict once every mark has settled; just the count
 * while any is pending — "0 of 5 changed" over five pending marks is a verdict nobody has
 * reached yet, and it reads as "my build changed nothing".
 */
export function disclosureLine(marks: BuildMarkStatus[]): string {
  if (anyPending(marks)) return `${marks.length} mark${marks.length === 1 ? '' : 's'} — see each`
  return `${summaryLine(marks)} — see each mark`
}

const GLYPHS: Record<MarkLook, string> = {
  placed: '<span class="mk-g ok" title="changed">✓</span>',
  pending: '<span class="mk-dot live" title="pending"></span>',
  neutral: '<span class="mk-dot"></span>',
  attention: '<span class="mk-g warn" title="not changed">!</span>',
}

/** ~90 chars in the row; the full sentence rides the title attribute. */
const REASON_MAX = 90

function markRow(mark: BuildMarkStatus): string {
  const reason = markReason(mark)
  const sha = shortSha(mark.commit)
  // A row must never be nameless: the label is server-composed, but a sparse old row
  // still has its mode or its key, and a bare glyph with no words is not a report.
  const label = mark.label || mark.mode || mark.key || 'mark'
  return (
    `<li>${GLYPHS[markLook(mark.outcome)]}` +
    `<span class="mk-t" title="${esc(label)}">${esc(trunc(label, 44))}</span>` +
    (reason === ''
      ? ''
      : `<span class="mk-r" title="${esc(reason)}">${esc(trunc(reason, REASON_MAX))}</span>`) +
    (sha === '' ? '' : `<code class="mk-sha">${esc(sha)}</code>`) +
    '</li>'
  )
}

/**
 * The compact ledger under a session row — AN ACCORDION, DEFAULT CLOSED.
 *
 * The full list earned its keep and then took over the row: five reason sentences under
 * every session pushed the history off a 352px column, so the ledger now leads with one
 * disclosure line and opens on demand. A real `<button>` (Enter/Space work for free) whose
 * `aria-expanded` mirrors the list's `hidden`; the open state itself lives with the rest of
 * the list's transient UI state in sessionController.ts, because this markup is replaced
 * wholesale on every repaint and anything kept only in the DOM would slam shut every 5s.
 */
export function renderMarkList(marks: BuildMarkStatus[], open = false): string {
  if (marks.length === 0) return ''
  return (
    `<button class="marksum" data-ledger aria-expanded="${open}">` +
    `${esc(disclosureLine(marks))}<span class="chev">▸</span></button>` +
    `<ul class="marks"${open ? '' : ' hidden'}>${marks.map(markRow).join('')}</ul>`
  )
}

/**
 * What the on-demand ledger fetch is doing for one row, while the row has no ledger:
 * `loading` while the one ask is in flight, `failed` when it came back with nothing
 * (the line it renders is itself the retry — R6, a failure leaves something to press),
 * `absent` when the server answered fine but knows no per-mark outcomes at all — an
 * older backend, which the accordion must say plainly rather than pretend to load.
 */
export type LedgerNote = 'loading' | 'failed' | 'absent'

/**
 * The accordion for a SENT row whose ledger the poll never carried (such a row used to
 * render no opener at all). Same disclosure button as renderMarkList, so the toggle
 * stays keyboard-operable and the row reads the same either way; opening it is what
 * makes sessionController fetch the ledger, and `note` is what there is to say
 * meanwhile.
 */
export function renderLedgerStub(open: boolean, note?: LedgerNote): string {
  const button =
    `<button class="marksum" data-ledger aria-expanded="${open}">` +
    'see each mark<span class="chev">▸</span></button>'
  if (!open) return button
  const line =
    note === 'failed'
      ? '<button class="mk-retry" data-ledger-retry>' +
        'Could not load the mark outcomes — press to try again</button>'
      : note === 'absent'
        ? 'This build predates per-mark outcomes — open the build for the full story.'
        : 'Loading mark outcomes…'
  return `${button}<ul class="marks"><li class="mk-note">${line}</li></ul>`
}
