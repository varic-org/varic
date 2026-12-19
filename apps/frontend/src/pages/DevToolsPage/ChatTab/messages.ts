import type { MessageOut } from '../../../services/devtoolsService'
import type { Message } from './types'
import { STREAM_LINK_PREFIX } from './modes'
import { decodePlanFence, decodeReviewFence, type Answer, type Question } from './helpers'
import { toShapeMiss } from './shapeMiss'
import { toSourcesUsed } from './sourcesConsulted'
import { toTurnFiles } from './turnFiles'

// ─── Server bytes → client rows, and the small formatters ─────────────────────
// Split out of helpers.ts. The one place a `MessageOut` becomes a `Message`, plus the
// fold-back rows and the two label formatters every chat surface renders through.
// ─── The fold-back rows ───────────────────────────────────────────────────────
// One row per ASKED question, plus any answer whose question fell out of view — mirroring
// chat.py _render_answers, for the same reason: a question that simply vanished is
// indistinguishable from one that was never asked.
export interface FoldBackRow {
  key: string
  question: string
  answer: string
  skipped: boolean
}

const str = (v: unknown): string => typeof v === 'string' ? v.trim() : ''
const texts = (v: unknown): string[] => Array.isArray(v) ? v.map(str).filter(Boolean) : []

/** What a picker's answer on the wire chose, as it reads. */
function pickedIn(answer: object): string[] {
  const { repos, channel } = answer as { repos?: unknown; channel?: { id?: unknown; name?: unknown } | null }
  const id = str(channel?.id)
  return id ? [id === '*' ? 'Any channel' : `#${str(channel?.name) || id}`] : texts(repos)
}

export function foldBackRows(questions: Question[], answers: Answer[]): FoldBackRow[] {
  const byId = new Map(questions.map(q => [q.id, q]))
  const answered = new Set(answers.map(a => a.id))
  const rows: FoldBackRow[] = answers.map(a => {
    const q = byId.get(a.id)
    const chosen = a.options ?? (a.option ? [a.option] : [])
    const picked = a.picks && !a.other ? pickedIn(a.picks) : []
    const said = picked.length ? picked : chosen.map(id => q?.options.find(o => o.id === id)?.label ?? `Option ${id}`)
    return {
      key: a.id,
      question: q ? q.text : 'A question from earlier in this conversation',
      answer: a.other ? `“${a.other}”` : said.length ? said.join(', ') : 'Skipped',
      skipped: a.skip && !said.length,
    }
  })
  for (const q of questions) {
    if (!answered.has(q.id)) rows.push({ key: q.id, question: q.text, answer: 'Skipped', skipped: true })
  }
  return rows
}

// Map a server MessageOut to a client Message, decoding the stream-link breadcrumb
// and (on assistant turns) the plan fence.
/** A stored message as the transcript draws it. A question whose reply was stopped is
 *  followed by the empty reply that reads "Stopped" -- as it did when Stop was pressed. */
export function toClientMessages(m: MessageOut): Message[] {
  const msg = toClientMessage(m)
  return m.stopped ? [msg, { role: 'assistant', content: '', trace: { events: [], stopped: true } }] : [msg]
}

export function toClientMessage(m: MessageOut): Message {
  if (m.content.startsWith(STREAM_LINK_PREFIX)) {
    const rest = m.content.slice(STREAM_LINK_PREFIX.length)
    const sep = rest.indexOf(':')
    const id = parseInt(rest.slice(0, sep), 10)
    const name = rest.slice(sep + 1)
    if (!isNaN(id)) return { role: 'stream-link', content: name, streamId: id, id: m.id }
  }
  // The plan id IS the originating message id, so a reloaded row already carries
  // everything the card needs except `degraded` — which no reload can know, and
  // which the card therefore does not claim (the pane fetches the truth).
  // THE FENCE IS NOT EVIDENCE. It proves the model EMITTED a plan, never that one was
  // stored — a refused turn, or one whose row was later deleted, still carries it, and
  // the card then opened a pane that 404s. `has_plan` is the server's own answer, sent
  // by both planes. `!== false` keeps a server that predates the field working.
  // DECODED ALWAYS, TRUSTED CONDITIONALLY. Gating the decode on `has_plan` killed the
  // dead card AND the only code path that STRIPS the fence, so a refused or deleted plan
  // left the raw ```varic-plan JSON sitting in the transcript for the user to read.
  // The fence still tells us what to strip; `has_plan` only decides whether a CARD is
  // offered. (PR #451 review 2)
  const fence = m.has_plan === false ? null : (m.role === 'assistant' ? decodePlanFence(m.content) : null)
  // A REHYDRATED REVIEW KEEPS ITS SUMMARY AND LOSES ITS BUTTON.
  //
  // Live, a review turn is gated on BOTH the fence parsing AND `read_the_diff` — a
  // review that read nothing is demoted to prose (R145). After a reload that evidence is
  // gone: nothing on either plane records that THIS review passed the gate. Re-deriving
  // the whole card from the fence therefore resurrected reviews the gate had refused,
  // CTA and all, and fix tickets could be drafted from a review of nothing (PR #451).
  //
  // Deleting the row instead would be over-correction: the findings text is the model's
  // own answer and is safe to show. It is the ACTION that consumes an unverified review,
  // so `rehydrated` marks the row and ReviewCard withholds the CTA. The durable fix is a
  // `review_id` column recording that the gate passed — already owed for the same row's
  // ticket link.
  const reviewFence = m.role === 'assistant' && !fence ? decodeReviewFence(m.content) : null
  const review = reviewFence ? { ...reviewFence, rehydrated: true } : null
  const sources = toSourcesUsed(m.sources)
  // THE RELOAD HALF OF THE DOWNLOAD ROW (R412). The files ride the same `sources` account
  // the line above reads, because that is where both planes persist them, and they are
  // read INDEPENDENTLY of it: a project with no connected source that wrote a file has an
  // account with no `used` key at all, so `toSourcesUsed` returns null while the files are
  // right there. Gating one on the other would lose the row on exactly the project the
  // file tool was built for.
  const files = m.role === 'assistant' ? toTurnFiles(m.sources?.files) : []
  // The reload half of the shape-miss notice, through the same narrower as the done frame.
  const shapeMiss = m.role === 'assistant' ? toShapeMiss(m.shape_miss) : null
  return {
    role: m.role as Message['role'],
    content: m.content,
    ...(fence ? { plan: { id: m.id, title: fence.title } } : {}),
    ...(review ? { review: { id: m.id, ...review } } : {}),
    id: m.id,
    highlighted: m.highlighted,
    tokens_input: m.tokens_input ?? null,
    tokens_output: m.tokens_output ?? null,
    cost_usd: m.cost_usd ?? null,
    model_used: m.model_used ?? null,
    attachments: m.attachments,
    // THE RELOAD HALF OF THE SOURCES ACCOUNT. Validated through the same narrower the live
    // done frame goes through, so a row and a frame carrying the same bytes produce the
    // same line — and a host that persists nothing attaches nothing rather than an empty
    // `used` the renderer would read as "consulted none".
    ...(sources ? { sources } : {}),
    ...(files.length ? { files } : {}),
    ...(shapeMiss ? { shapeMiss } : {}),
  }
}

export function relativeTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime()
  const mins = Math.floor(diff / 60000)
  if (mins < 1) return 'just now'
  if (mins < 60) return `${mins}m ago`
  const hours = Math.floor(mins / 60)
  if (hours < 24) return `${hours}h ago`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days}d ago`
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function formatCost(cost: number | string | null | undefined): string {
  if (cost == null) return ''
  const n = typeof cost === 'string' ? parseFloat(cost) : cost
  if (isNaN(n)) return ''
  if (n === 0) return '$0.00'
  // Three decimals under a dollar: a workflow step costs cents, and "$0.18" vs "$0.19"
  // is the whole difference between two model choices (NODE_OBSERVABILITY_PLAN, Phase 1).
  if (n >= 0.01) return '$' + n.toFixed(n < 1 ? 3 : 2)
  // Under a cent, two significant digits and no exponent: a gateway bills micro-costs
  // ($0.0000032), and a floor of "< $0.001" hid every one of them. Rounded half-up on the
  // decimal value (toPrecision(12) drops binary noise, so 3.15e-6 is 31.5, not 31.4999…).
  const places = 1 - Math.floor(Math.log10(n))
  const rounded = Math.round(Number((n * 10 ** places).toPrecision(12))) / 10 ** places
  return '$' + rounded.toFixed(places).replace(/0+$/, '')
}

/** The model turns among `messages` that are unpriced BY DESIGN: metered, with no `cost_usd`, on
 *  a gateway's model (`<gateway>/<vendor>/<model>`), whose price only the gateway knows. Any other
 *  turn with no price keeps counting as nothing, as it always has. */
export function unpricedTurns(
  messages: readonly Pick<Message, 'role' | 'cost_usd' | 'tokens_input' | 'tokens_output' | 'model_used'>[],
  gateways: readonly string[],
): number {
  return messages.filter(m => m.role === 'assistant' && m.cost_usd == null
    && (m.tokens_input != null || m.tokens_output != null)
    && gateways.includes((m.model_used ?? '').split('/')[0])).length
}

/** The conversation's cost as the composer says it. The server's total counts an unpriced turn
 *  as nothing, so with any: `—` when no turn was priced (the run view's `cost —`), else the
 *  priced sum marked as not the whole of it -- never a `$0.00` nobody was charged. */
export function convCost(stats: { cost: number | null; unpriced?: number; tokens?: number }): { label: string; note: string } {
  const cost = stats.cost ?? 0
  const sum = formatCost(cost) || '$0.00'
  if (!stats.unpriced) return { label: sum, note: '' }
  return { label: cost > 0 ? `${sum} + unpriced` : '—', note: `${stats.unpriced} unpriced, not counted` }
}
