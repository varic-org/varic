// Budget + admission arithmetic for the Knowledge tab (VERTICALS_TO_KNOWLEDGE_PLAN §2.4).
// Kept out of the components so the cap meter and the editors agree on one set of numbers.

// Mirrors knowledge_core.render_knowledge's own accounting exactly: it starts at
// len(HEADER) and charges `1 + len('- ' + text)` per entry (the joining newline plus
// the bullet). Same arithmetic here or the meter would promise a budget the renderer
// doesn't honour.
const RENDER_HEADER = '## Product intent (maintainer-blessed)'
const PER_ENTRY_OVERHEAD = 3  // '\n' + '- '

/** The two overheads, named so the help popover quotes the real numbers rather than
 *  prose copies of them that go stale the day a constant moves. */
export const RENDER_HEADER_CHARS = RENDER_HEADER.length
export const ENTRY_OVERHEAD_CHARS = PER_ENTRY_OVERHEAD

/** The entry length at which the two ceilings bite at the same time: write shorter than
 *  this on average and you run out of slots, longer and you run out of characters. */
export function evenEntryChars(maxEntries: number, maxChars: number): number {
  if (maxEntries <= 0) return 0
  return Math.round((maxChars - RENDER_HEADER_CHARS) / maxEntries - PER_ENTRY_OVERHEAD)
}

/** Chars the blessed entries occupy in an injected prompt. */
export function injectedChars(texts: string[]): number {
  if (texts.length === 0) return 0
  return RENDER_HEADER.length + texts.reduce((n, t) => n + t.trim().length + PER_ENTRY_OVERHEAD, 0)
}

export function estTokens(chars: number): number {
  return Math.round(chars / 4)
}

export type BudgetTone = 'accent' | 'warning' | 'danger'

/** Which value BLOCKS: 'reach' = at the ceiling (entries — the server refuses #31 at 30),
 *  'exceed' = only past it (chars — at exactly 4,800 nothing is dropped). */
export type BlockingAt = 'reach' | 'exceed'

/**
 * Comfortable → tight at 80% → over. The two ceilings genuinely differ and the bars must
 * agree with the captions at exactly the cap: `count >= maxEntries` blocks the next add, but
 * `chars === maxChars` drops nothing, so a red chars bar under a calm caption was a lie.
 */
export function toneFor(used: number, max: number, blockingAt: BlockingAt): BudgetTone {
  if (max <= 0) return 'accent'
  if (blockingAt === 'reach' ? used >= max : used > max) return 'danger'
  if (used / max >= 0.8) return 'warning'
  return 'accent'
}

export const TONE_COLOR: Record<BudgetTone, string> = {
  accent: 'accent.solid',
  warning: 'warning.solid',
  danger: 'danger.solid',
}

/**
 * Admission nudge (§2.4): the entry smells like a codebase convention, which has a
 * better home in the Rulebook. A HINT — never a block. The author can always save.
 */
const CONVENTION_RE = /\b(file|folder|import|component|endpoint|migration|test)\b/i

export function smellsLikeConvention(text: string): boolean {
  return CONVENTION_RE.test(text)
}

export const CONVENTION_HINT =
  'Sounds like a codebase convention — the Rulebook tab may be the better home. Save anyway if it really is product intent.'

// ── markdown ────────────────────────────────────────────────────────────────
//
// An entry is ONE LINE in the prompt (`render_knowledge` writes `'- ' + text`), so only
// INLINE markdown is supported: **bold**, *em*, `code`, [text](url), ~~strike~~ all survive
// mid-line intact. Block markdown cannot — a heading after '- ' is literal text — and a
// LEADING block marker is actively harmful: a newline followed by '- Bar' fabricates a
// second maintainer-blessed intent nobody wrote.

const FENCE_RE = /^\s*(?:```|~~~)/
const BLOCK_MARKER_RE = /^(?:[-*+]\s+|\d+[.)]\s+|#{1,6}\s+|>\s*)+/
const WHITESPACE_RE = /\s+/g

/**
 * Flatten an entry to the single line it becomes in the prompt.
 *
 * Mirrors `knowledge_core.normalize_entry_text` character-for-character; when the two
 * disagree the PYTHON one is authoritative — same rule as `render_knowledge`. This copy
 * exists so the author SEES the stored string before saving (normalised on paste and on
 * blur, never keystroke-by-keystroke); the server's pass is the backstop for non-browser
 * clients. An edit that silently changes nothing is exactly how shadow mode lost trust.
 *
 * Lossy on purpose: indenting continuation lines would keep the block valid while leaving
 * '- Bar' a nested item — still a fabricated entry — and would spend budget doing it.
 */
export function normalizeEntryText(raw: string): string {
  return (raw ?? '')
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .filter(line => !FENCE_RE.test(line))
    .map(line => line.trim().replace(BLOCK_MARKER_RE, ''))
    .filter(line => line.trim().length > 0)
    .join(' ')
    .replace(WHITESPACE_RE, ' ')
    .trim()
}

