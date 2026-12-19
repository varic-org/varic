// ─── The fence layer ──────────────────────────────────────────────────────────
// The ONE module that reads and writes the metadata fences (varic-plan,
// varic-questions, varic-answers, varic-review). It imports NOTHING — not a sibling,
// not an icon — which is why three node suites can transpile it on its own, and why
// `fence_parity.test.mjs` can hold it against the Python twin over a shared corpus.
//
// The mode roster and the model catalog that used to live above this line are in
// modes.ts; the MessageOut→Message mapping and the formatters are in messages.ts.
// ─── The fence scanner ────────────────────────────────────────────────────────
//
// ONE scanner for every fence this epic speaks (varic-plan, varic-questions,
// varic-answers), and it is a line-by-line port of services/orchestrator/plans.py
// `_scan_fences` / `_names_tag`. It has to be: the client renders what the SERVER will
// accept, and a block the server refuses must never render as a pressable affordance
// that goes nowhere. Every failure returns null and the message renders as ordinary
// prose (R6: never dead UI).

export const PLAN_TAG = 'varic-plan'
export const QUESTIONS_TAG = 'varic-questions'
export const ANSWERS_TAG = 'varic-answers'
export const REVIEW_TAG = 'varic-review'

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
// (same discipline as stripPlanFence). CRLF normalizes to LF in the RENDERED residue only.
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

// ─── The plan fence (plan §5) ─────────────────────────────────────────────────
// A plan turn's assistant message carries the model's own metadata block:
//
//   ```varic-plan
//   {"title": "...", "cited_files": ["..."]}
//   ```
//
// The done frame gives the card its title live; on RELOAD there is no frame, only the
// persisted message — so the card is re-derived from this fence, exactly the way
// __STREAM_LINK__ re-derives its breadcrumb.
//
// THE REFUSALS ARE THE SERVER'S, NOT A LOOSER SET OF OUR OWN. This used to be a lone
// regex that took the FIRST varic-plan fence and shrugged at a malformed `cited_files`,
// while plans.parse_plan_fence refuses both — so a message the server had refused as a
// plan (no plan row, no card live) grew a card on reload that opened a pane saying "Plan
// not found". Every branch below is `parse_plan_fence`, in its order: absent |
// multiple_fences | unclosed_fence | empty_fence | bad_json | not_an_object |
// missing_title | bad_cited_files. There is no terminality rule on plans (there is on
// questions), so `terminal: false` — mirroring that omission is as load-bearing as
// mirroring the rules.
//
// A broken card is worse than no card (R6: never dead UI), which is also why the LIVE
// card still comes from the done frame: the fence only says the model asked for a plan,
// while the frame is the server saying a plan ROW exists. See toClientMessage.

export interface PlanFence {
  title: string
  citedFiles: string[]
}

// Python's truth table, not JavaScript's. `parse_plan_fence` reads `data.get('cited_files')
// or []`, and in Python `{}` and `[]` are FALSY — so `cited_files: {}` is accepted as an
// empty list there while a plain `!cited` check here would call it malformed and refuse.
function pyFalsy(v: unknown): boolean {
  if (v == null || v === false || v === 0 || v === '') return true
  if (Array.isArray(v)) return v.length === 0
  if (typeof v === 'object') return Object.keys(v as object).length === 0
  return false
}

export function decodePlanFence(content: string): PlanFence | null {
  if (!content || !content.includes(PLAN_TAG)) return null
  const data = fenceJson(content, PLAN_TAG, false)
  if (!data) return null
  const rawTitle = data.title
  // STRING ONLY, because the server is string-only. Python's `str(title or '').strip()`
  // refuses `{"title": 0}` — 0 is falsy — while accepting a number here produced '0' and
  // DECODED: a card the server refused, opening a pane that 404s. That is the ghost card,
  // rediscovered one type over, and the cross-language corpus now pins it.
  // (PR #451 review 4)
  const title = typeof rawTitle === 'string' ? rawTitle.trim() : ''
  if (!title) return null                                    // missing_title
  const cited = data.cited_files
  if (!pyFalsy(cited) && !Array.isArray(cited)) return null   // bad_cited_files
  return {
    title,
    // STRING ELEMENTS ONLY — `String(p)` invented a different filename on each side
    // (`null`→'null' here, 'None' there; `{}`→'[object Object]' here, '{}' there). The
    // server now drops non-strings too. (PR #451 review 5)
    citedFiles: (Array.isArray(cited) ? cited : [])
      .filter((p): p is string => typeof p === 'string')
      .map(p => p.trim())
      .filter(Boolean),
  }
}

// Render-time only: the fence is metadata for the card, not prose, so it comes out of the
// bubble. `content` itself is never rewritten: copy, persistence and reload all keep the
// model's original bytes.
//
// STRIPPED WHEN THE BLOCK IS OURS, not when its payload decodes. The original rule was
// "only when it decoded", on the reasoning that hiding text we failed to understand is how
// content disappears silently. That instinct is right and the rule drawn from it was too
// broad: a fence whose info string names OUR tag is not text we failed to understand — we
// know exactly what it is and failed only to read its payload. Leaving it put raw
// `{"title": …}` JSON in the transcript for every refused, empty or malformed plan fence,
// which is a reported bug (PR #451 review 2), and it diverged from the server: Python's
// `plan_body` has always removed the tag's block regardless of payload.
//
// The original concern is preserved exactly where it applies: a fence carrying a DIFFERENT
// tag — including one our tag is a prefix of — is not ours and stays visible. Pinned
// against the server by `services/plans_core/fence_corpus.json`.
export function stripPlanFence(content: string): string {
  return stripFence(content, PLAN_TAG)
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

// THE ONE SURVIVING PER-TAG STRIPPER, because a USER message is not a transcript body: the
// only block we may remove from something the user typed is the one WE composed (the
// fold-back renders it properly). Running the full `transcriptBody` there deleted a plan
// fence the user had pasted in order to ask about it. Ungated for the same reason as the
// rest — a malformed answers block is still ours. Pinned in transcript_body.test.mjs.
export function stripAnswersFence(content: string): string {
  return stripFence(content, ANSWERS_TAG)
}

// ─── The review fence (plan §2, slice 3) ──────────────────────────────────────
//
// A review turn ENDS with `{"findings": N, "files_reviewed": [...]}`. Live, the same facts
// arrive on the done frame's `review` key; on RELOAD there is no frame, only the persisted
// message — so this decoder re-derives them, exactly as decodePlanFence re-derives the
// plan card. One rendered result, two paths in, and neither is allowed to be the only one
// that works: a CTA that vanished on refresh is the live-vs-reload divergence the plan
// card's browser gate exists to catch.
//
// A LINE-BY-LINE PORT of chat.parse_review_fence, terminal rule included. Deliberately so:
// `findings` decides whether the turn offers a button at all, and a client that accepted a
// fence the server refused would render "Draft fix tickets" on a turn the server treated
// as ordinary prose.
//
// findings: 0 IS A RESULT, not an absence. It means the review found nothing to fix, and
// the branch that renders it says so — it is the one number that must never be falsy-tested
// into "no review happened".

export interface ReviewFence {
  findings: number
  filesReviewed: string[]
}

export function decodeReviewFence(content: string): ReviewFence | null {
  if (!content || !content.includes(REVIEW_TAG)) return null
  const data = fenceJson(content, REVIEW_TAG, true)
  if (!data) return null
  const findings = data.findings
  // `true` is not a count. JS has no bool-is-int trap, but the server rejects it explicitly
  // and a client that accepted it would decode a fence the server called malformed.
  if (typeof findings !== 'number' || !Number.isInteger(findings) || findings < 0) return null
  const raw = data.files_reviewed
  if (raw !== undefined && raw !== null && !Array.isArray(raw)) return null
  const files = (Array.isArray(raw) ? raw : [])
    .filter((p): p is string => typeof p === 'string')
    .map(p => p.trim())
    .filter(Boolean)
  return { findings, filesReviewed: files }
}

// (`stripReviewFence` removed — see the note where stripQuestionsFence used to be.)

// ─── ONE strip for the transcript, used by EVERY assistant render path ─────────
//
// THIS FUNCTION EXISTS BECAUSE THE ALTERNATIVE KEEPS FAILING. Five review rounds found the
// same defect five times: an assistant message is rendered from six different branches in
// ChatTab (live-with-card, live-with-trace, reload-fallthrough, …), each branch composed its
// own strip list by hand, and every fix landed on the branch a reviewer happened to be
// looking at. The live `msg.trace` branch stripped the plan fence and not the review one, so
// a review turn whose done frame was demoted by R145's gate rendered its raw JSON — while
// its reload twin, five lines away, was correct.
//
// A per-branch strip list is a thing that must be remembered. This is a thing that cannot be
// forgotten: every branch calls this, and a new tag is added in ONE place. `summaryText` has
// always worked this way; the transcript now does too.
//
// THREE OUTCOMES, NOT TWO — and getting this wrong is how the fix for one bug became the
// other one. The strip has three cases, and every previous attempt collapsed them into two:
//
//   1. text survives          → show it
//   2. the message was ONLY our metadata → show `FENCE_ONLY_NOTE`, never nothing
//   3. the message was genuinely empty   → nothing to show
//
// Case 2 is the whole argument. Falling back to `msg.content` there re-displays the very
// JSON the strip removed (the round-2/3 bug). Returning '' and letting the caller render
// NOTHING is worse still: a refused-plan turn — no card, no trace after reload — vanished
// from the transcript completely, so the user saw their own message answered by silence.
// A reply that is not shown at all is a worse failure than a reply shown untidily, and
// blessed R138 says so in as many words: the reply is never silently un-said by a reload.
// So case 2 gets a short honest marker: the turn is visibly present, and the metadata that
// was its entire content is not dumped on the reader. (PR #451 review 5, self-review)
// NAMES NO ARTIFACT, because this one marker substitutes for the whole message on all
// FOUR tags. It said "plan metadata", so a review turn demoted by the R145 gate — no
// card, no trace after reload — told the user its reply "carried only plan metadata"
// about a turn with nothing to do with plans. This string is the only thing the user
// learns about that turn. (PR #451 review 6)
export const FENCE_ONLY_NOTE = '_(This reply carried only metadata — no message text.)_'

// TRIMMED ON BOTH PATHS. `stripFence` trims, so a message that happened to contain one of
// our tags was trimmed while an ordinary one was not — the same string flipping on whether
// an unrelated tag is present. `summaryText` already normalises on both paths.
export function transcriptBody(content: string | null | undefined): string {
  let out = (content || '').trim()
  if (!out.includes('varic-')) return out
  for (const tag of [PLAN_TAG, QUESTIONS_TAG, ANSWERS_TAG, REVIEW_TAG]) {
    if (out.includes(tag)) out = stripFence(out, tag)
  }
  return out
}

// ─── Message bytes as a one-line SUMMARY ──────────────────────────────────────
// Every surface that renders raw message text as a label — the chat list, the room bar's
// chat pill, the Home stream card, the pinned chips, the promote-to-stream name — runs
// through here, or a plan turn's sidebar row reads
// `Here is the login plan. ## Goal … ```varic-plan {"title": …`.
//
// A SUMMARY IS NOT THE TRANSCRIPT, so this is stricter than stripPlanFence in the one way
// that matters: it drops the tag's lines whether or not the block DECODES. The transcript
// keeps an undecodable fence visible on purpose (hiding text we failed to understand is
// how content disappears silently) — but these strings arrive already TRUNCATED by the
// server (conversations.conversation_summary cuts the last assistant message at 120
// chars), so the fence that leaks is usually a half one that can never decode. Refusing to
// strip it would leave exactly the leak this exists to close.
//
// The truncation is also why the real fix is server-side: strip, THEN cut. Until then this
// is the client's half, and it cannot recover the sentence the fence ate.
// A message that is ONLY such a block (a chart, a plan) is summarised by the block's name.
export function summaryText(content: string | null | undefined): string {
  let out = content || ''
  let name = ''
  for (const [tag, label] of [[PLAN_TAG, 'Plan'], [QUESTIONS_TAG, 'Questions'], [ANSWERS_TAG, 'Answers'], [REVIEW_TAG, 'Review'], ['chart', 'Chart']]) {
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
