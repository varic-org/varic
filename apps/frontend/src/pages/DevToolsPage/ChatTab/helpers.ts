// ─── The fence layer ──────────────────────────────────────────────────────────
// The ONE module that reads and writes the metadata fences (varic-questions,
// varic-answers). It imports NOTHING — not a sibling,
// not an icon — which is why three node suites can transpile it on its own, and why
// `fence_parity.test.mjs` can hold it against the Python twin over a shared corpus.
// ─── The fence scanner ────────────────────────────────────────────────────────
//
// ONE scanner for every fence the chat speaks (varic-questions,
// varic-answers), and it is a line-by-line port of services/orchestrator/plans.py
// `_scan_fences` / `_names_tag`. It has to be: the client renders what the SERVER will
// accept, and a block the server refuses must never render as a pressable affordance
// that goes nowhere. Every failure returns null and the message renders as ordinary
// prose (R6: never dead UI).

export const QUESTIONS_TAG = 'varic-questions'
export const ANSWERS_TAG = 'varic-answers'

const FENCE_OPEN_RE = /^ {0,3}(`{3,})[ \t]*([^`]*)$/
const FENCE_CLOSE_RE = /^ {0,3}(`{3,})[ \t]*$/

interface ScannedFence {
  info: string
  body: string[]
  start: number
  end: number | null   // null = never closed
}

// Every fenced block in order, closed or not. Walking the blocks (rather than regexing for
// the tag) is what stops a ```python block earlier in the message from swallowing ours — or
// a stray ``` inside prose from inventing one.
function scanFences(lines: string[]): ScannedFence[] {
  const out: ScannedFence[] = []
  let i = 0
  while (i < lines.length) {
    const m = FENCE_OPEN_RE.exec(lines[i])
    if (!m) { i += 1; continue }
    const ticks = m[1].length
    let close: number | null = null
    for (let j = i + 1; j < lines.length; j++) {
      const c = FENCE_CLOSE_RE.exec(lines[j])
      if (c && c[1].length >= ticks) { close = j; break }
    }
    out.push({
      info: m[2].trim(),
      body: lines.slice(i + 1, close ?? lines.length),
      start: i,
      end: close,
    })
    i = close === null ? lines.length : close + 1
  }
  return out
}

// The info string must NAME the tag. A bare ```json fence does NOT count — treating any
// JSON block as an ask is how a code example in the answer becomes a question.
function namesTag(info: string, tag: string): boolean {
  return info.replace(/,/g, ' ').split(/\s+/).includes(tag)
}

function splitLines(content: string): string[] {
  return (content || '').split(/\r?\n/)
}

// The single `tag` fence's JSON object, or null. `terminal` enforces §4's terminal-fence
// rule: trailing PROSE is ordinary turn content and still renders, but another FENCE after
// ours means the block was an illustration mid-message, not the end of the turn.
function fenceJson(content: string, tag: string, terminal: boolean): Record<string, unknown> | null {
  const fences = scanFences(splitLines(content))
  const mine = fences.filter(f => namesTag(f.info, tag))
  if (mine.length !== 1) return null              // absent | multiple_fences
  const fence = mine[0]
  if (fence.end === null) return null             // unclosed — a streaming half-fence
  if (terminal && fences[fences.length - 1] !== fence) return null
  const raw = fence.body.join('\n').trim()
  if (!raw) return null
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
  return parsed as Record<string, unknown>
}

// Drop the tag's fence lines from the rendered text. Render-time only: `content` itself is
// never rewritten, so copy, persistence and reload all keep the model's original bytes
// CRLF normalizes to LF in the RENDERED residue only.
function stripFence(content: string, tag: string): string {
  const lines = splitLines(content)
  const drop = new Set<number>()
  for (const f of scanFences(lines)) {
    if (!namesTag(f.info, tag)) continue
    const end = f.end ?? lines.length - 1
    for (let i = f.start; i <= end; i++) drop.add(i)
  }
  // Trimmed on BOTH paths: the server's `plan_body` always trims, and a lone trailing
  // newline is exactly the kind of difference a parity corpus exists to catch.
  if (!drop.size) return content.trim()
  // CLOSE THE GAP THE FENCE LEFT — and only that gap. This was a global
  // `.replace(/\n{3,}/g, '\n\n')`, which rewrote blank-line runs ANYWHERE in the
  // message, including inside the answer's own fenced code blocks: a snippet the model
  // wrote with three blank lines rendered with two. Removing a metadata fence does not
  // license reformatting the prose around it. Reported on PR #451 — the server twin
  // (plans_core.plan_body) had the identical bug and was fixed without this one.
  //
  // Removing a fence can leave the blank line above it adjacent to the blank line
  // below; one of the pair goes with the fence. Trailing is preferred, because the
  // blank ABOVE belongs to whatever preceded the fence.
  for (const start of [...drop].sort((a, b) => a - b)) {
    if (drop.has(start - 1)) continue          // not a seam, mid-fence
    let end = start
    while (drop.has(end)) end++
    const beforeBlank = start > 0 && !lines[start - 1].trim()
    const afterBlank = end < lines.length && !lines[end].trim()
    if (beforeBlank && afterBlank) drop.add(end)
  }
  return lines.filter((_, i) => !drop.has(i)).join('\n').trim()
}

// ─── The questions / answers fences (plan §4) ─────────────────────────────────
//
// THE PROTOCOL IS TEXT, AND THE TRANSCRIPT IS THE STATE. An asking turn ENDS with one
// ```varic-questions block; the answer is the next ordinary send carrying the mirror
// ```varic-answers block this file composes. Nothing is parked, nothing is fetched, and
// there is no per-block state anywhere in the client.
//
// LIVE-VS-RELOAD EQUIVALENCE IS STRUCTURAL, NOT A CONVENTION. Both the just-streamed
// message and the reloaded row are decoded by THESE functions from the SAME bytes (the
// message's own content), so there is only one path to keep in agreement — there is no
// second, done-frame-fed shape that could drift from the persisted one. The done frame's
// `questions` key is therefore deliberately unread: reading it would create exactly the
// second path this design exists to avoid. (Reading it would also be wrong on reload,
// where no frame exists.) A questions block writes nothing on the server, which is why
// the bytes alone can be trusted here and a plan card still waits for the done frame.
//
// The decoders below mirror plans.py — the terminal-fence rule, the id normalization and
// the badge honesty rule all included.

const MAX_QUESTIONS = 2
const MIN_OPTIONS = 2
const MAX_OPTIONS = 5
const OPTION_IDS = 'abcde'   // positional ids when the model omits them (len === MAX_OPTIONS)

export interface QuestionOption {
  id: string
  label: string
  /** THE badge is this flag and nothing else. Evidence-vs-badge reconciliation happens
      once, here in the decoder (below) — the renderer never re-derives it. */
  recommended: boolean
  evidence: string
}

/** Absent means 'choice' — every question the chat fence produces, unchanged. 'repos' and 'channel' need a `pickers` entry. */
export type QuestionKind = 'choice' | 'consent' | 'secret' | 'file' | 'repos' | 'channel'

export interface Question {
  id: string
  text: string
  options: QuestionOption[]
  /** Absent = 'choice' = the chat fence's behaviour, which is the only one it emits. */
  kind?: QuestionKind
  /** The EARNED 'It hit this:' line — the command that failed and what it said. Only a
   *  question a real failure produced has one; a question asked up front does not. */
  hit?: { cmd: string; error: string }
  /** Where a secret or a file ends up, in the user's own terms ('.env', 'db/dump.sql'). */
  lands_in?: string
  /** What answering YES approves, in the exact form the server matches. Setup's two consent
   *  kinds carry different tokens — a v1 step id, a v2 command line — and deriving that from
   *  the question id meant a v2 approval was silently dropped and the command refused for
   *  ever. Carrying it here cannot drift from how the question was built. */
  approves?: string
  /** Pick any number of options (checkboxes) instead of one. Absent: the chat's single pick. */
  multi?: boolean
}

const str = (v: unknown): string => (typeof v === 'string' ? v.trim() : '')

// The ```varic-questions block, NORMALIZED — ids filled in positionally when the model
// omitted them — so the block, the fold-back and the server read one shape and never a
// half-populated one. null on every failure, including the ones that are only failures
// against the server's rules (>2 questions, duplicate ids, 6 options): a block the server
// would refuse must not render as a pressable ask that goes nowhere.
export function decodeQuestionsFence(content: string): { questions: Question[] } | null {
  if (!content.includes(QUESTIONS_TAG)) return null
  const data = fenceJson(content, QUESTIONS_TAG, true)
  if (!data) return null
  const raw = data.questions
  if (!Array.isArray(raw) || !raw.length || raw.length > MAX_QUESTIONS) return null

  const questions: Question[] = []
  const seen = new Set<string>()
  for (let i = 0; i < raw.length; i++) {
    const rq = raw[i]
    if (!rq || typeof rq !== 'object') return null
    const { text: rawText, id: rawId, options: rawOptions, multi } = rq as Record<string, unknown>
    const text = str(rawText)
    if (!text) return null
    const id = str(rawId) || `q${i + 1}`
    if (seen.has(id)) return null   // the answers block maps BY id — two q1s answer the wrong one
    seen.add(id)

    if (!Array.isArray(rawOptions)) return null
    if (rawOptions.length < MIN_OPTIONS || rawOptions.length > MAX_OPTIONS) return null
    const options: QuestionOption[] = []
    const optionIds = new Set<string>()
    for (let j = 0; j < rawOptions.length; j++) {
      const ro = rawOptions[j]
      if (!ro || typeof ro !== 'object') return null
      const { label: rawLabel, id: rawOid, evidence: rawEvidence, recommended } = ro as Record<string, unknown>
      const label = str(rawLabel)
      if (!label) return null
      const oid = str(rawOid) || OPTION_IDS[j]
      if (optionIds.has(oid)) return null
      optionIds.add(oid)
      const evidence = str(rawEvidence)
      options.push({
        id: oid,
        label,
        // No citation, no badge (§4) — the flag drops, the option stays pressable.
        recommended: Boolean(recommended) && Boolean(evidence),
        evidence,
      })
    }
    // Two evidenced recommendations mean the model contradicted itself about what it
    // recommends: both flags drop, the question stays answerable.
    if (options.filter(o => o.recommended).length > 1) options.forEach(o => { o.recommended = false })
    questions.push({ id, text, options, ...(typeof multi === 'boolean' && { multi }) })
  }
  return { questions }
}

// One of `option` / `other` / `skip` means something. SKIP IS DERIVED, never trusted, and
// `other` beats `option` — the same resolution the server does, so the fold-back shows what
// the model will read.
export interface Answer {
  id: string
  option: string
  /** Every option chosen, when several could be. */
  options?: string[]
  /** A picker's answer as it travelled, read by `foldBackRows`; `skip` knows nothing of it. */
  picks?: object
  other: string
  skip: boolean
}

export function decodeAnswersFence(content: string): { answers: Answer[] } | null {
  if (!content.includes(ANSWERS_TAG)) return null
  // No terminality rule on answers: the user composed this send and may type anything —
  // including a code fence — around it.
  const data = fenceJson(content, ANSWERS_TAG, false)
  if (!data) return null
  const raw = data.answers
  if (!Array.isArray(raw) || !raw.length || raw.length > MAX_QUESTIONS) return null

  const answers: Answer[] = []
  const seen = new Set<string>()
  for (const ra of raw) {
    if (!ra || typeof ra !== 'object') return null
    const { id: rawId, other: rawOther, option: rawOption } = ra as Record<string, unknown>
    const id = str(rawId)
    if (!id || seen.has(id)) return null
    seen.add(id)
    const other = str(rawOther)
    const options = !other && Array.isArray(rawOption) ? rawOption.map(str).filter(Boolean) : []
    const option = other ? '' : options[0] ?? str(rawOption)
    answers.push({ id, option, other, skip: !option && !other, ...(options.length && { options }), ...(('repos' in ra || 'channel' in ra) && { picks: ra }) })
  }
  return { answers }
}

// ─── ONE strip for the transcript, used by EVERY assistant render path ─────────
// Three outcomes: text survives → show it; the message was ONLY our metadata → the caller
// shows `FENCE_ONLY_NOTE`, never nothing and never the raw fence; genuinely empty → nothing.
export const FENCE_ONLY_NOTE = '_(This reply carried only metadata — no message text.)_'

// TRIMMED ON BOTH PATHS. `stripFence` trims, so a message that happened to contain one of
// our tags was trimmed while an ordinary one was not — the same string flipping on whether
// an unrelated tag is present. `summaryText` already normalises on both paths.
export function transcriptBody(content: string | null | undefined): string {
  let out = (content || '').trim()
  if (!out.includes('varic-')) return out
  for (const tag of [QUESTIONS_TAG, ANSWERS_TAG]) {
    if (out.includes(tag)) out = stripFence(out, tag)
  }
  return out
}

// ─── Message bytes as a one-line SUMMARY ──────────────────────────────────────
// Every surface that renders raw message text as a label runs through here. It drops a
// tag's lines whether or not the block decodes: these strings arrive already truncated,
// so the fence that leaks is usually a half one. A message that is ONLY such a block
// (a chart) is summarised by the block's name.
export function summaryText(content: string | null | undefined): string {
  let out = content || ''
  let name = ''
  for (const [tag, label] of [[QUESTIONS_TAG, 'Questions'], [ANSWERS_TAG, 'Answers'], ['chart', 'Chart']]) {
    if (out.includes('```' + tag) || out.includes('~~~' + tag)) { out = stripFence(out, tag); name ||= label }
  }
  return out.replace(/\s+/g, ' ').trim() || name
}

// What the client sends back: exactly one block, nothing else. The send is an ORDINARY
// message — there is no answers endpoint, and that is the whole point of §4.
type Sent = Partial<Record<'option' | 'other', string>> & Partial<Record<'options' | 'repos', string[]>> & { id: string; channel?: { id: string; name: string } }
export function composeAnswersFence(answers: Sent[]): string {
  const payload = answers.map(a => (
    a.other ? { id: a.id, other: a.other }
      : a.repos?.length ? { id: a.id, repos: a.repos } : a.channel ? { id: a.id, channel: a.channel }
      : a.options?.length ? { id: a.id, option: a.options }
      : a.option ? { id: a.id, option: a.option }
        : { id: a.id, skip: true }
  ))
  return '```' + ANSWERS_TAG + '\n' + JSON.stringify({ answers: payload }) + '\n```'
}
