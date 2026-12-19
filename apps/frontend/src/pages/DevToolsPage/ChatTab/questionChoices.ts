// The questions block's choices, decided away from React so the node runner executes them.
//
// ONE rule the block holds: nothing chosen is never an answer. Send waits until every question
// has one — an option, a typed answer, a value, a file, or an explicit Skip — because a question
// left untouched was sent as "no" and refused a command the person never looked at (Run 2,
// 2026-09-28). An explicit Skip travels as `skipped`, so a caller can tell it from nothing.

import type { Question } from './helpers'

export type Choice =
  | { kind: 'none' }
  | { kind: 'option'; id: string }
  | { kind: 'options'; ids: string[] }
  | { kind: 'repos'; repos: string[] }
  | { kind: 'channel'; id: string; name: string }
  | { kind: 'other'; text: string }
  | { kind: 'skip' }
  | { kind: 'secret'; value: string }
  | { kind: 'file'; file: File; facts: string }

export interface ComposedAnswer {
  id: string
  option?: string
  /** A multi-select question's picks. */
  options?: string[]
  /** A repos question's picks, by full name: any of them, offered or not. */
  repos?: string[]
  channel?: { id: string; name: string }
  other?: string
  /** The value itself, and ONLY for a `secret` question. It never travels in `other`:
   *  `other` is quoted back in the fold-back, and a secret must never be. */
  secret?: string
  /** The chosen file for a `file` question. The bytes stay in the browser until the
   *  caller does something with them. */
  file?: File
  /** The person pressed Skip. Absent with nothing else set: nothing was chosen. */
  skipped?: boolean
}

export function answered(c: Choice | undefined): boolean {
  if (!c) return false
  if (c.kind === 'other') return Boolean(c.text.trim())
  if (c.kind === 'secret') return Boolean(c.value)
  if (c.kind === 'options') return c.ids.length > 0
  if (c.kind === 'repos') return c.repos.length > 0
  return c.kind !== 'none'
}

export function readyToSend(questions: Pick<Question, 'id'>[], choices: Record<string, Choice>): boolean {
  return questions.length > 0 && questions.every(q => answered(choices[q.id]))
}

/** The agent's own "Something else (tell me)" / "Other" option: its answer is typed, not the label. */
export function isOtherOption(label: string): boolean {
  return /^(something else|other)(\s*\([^)]*\))?[\s.…:]*$/i.test(label.trim())
}

function otherPicked(q: Pick<Question, 'id' | 'options'>, choices: Record<string, Choice>): boolean {
  const c = choices[q.id]
  return c?.kind === 'option' && isOtherOption(q.options.find(o => o.id === c.id)?.label ?? '')
}

/** The one question the surface's composer answers: the only one with an "other" option picked.
 *  Two or more picked would share one draft, so then none does — each takes its own field. */
export function composerOther(questions: Pick<Question, 'id' | 'options'>[], choices: Record<string, Choice>): string | null {
  const picked = questions.filter(q => otherPicked(q, choices))
  return picked.length === 1 ? picked[0].id : null
}

/** Where the surface's composer takes the typed answer: the `composerOther` question answers
 *  with the composer's draft; with several "other" picks each answers with its own `inline`
 *  text. Empty ⇒ not answered, so Send waits. Returns `choices` itself when nothing is "other". */
export function withComposerDraft(
  questions: Pick<Question, 'id' | 'options'>[], choices: Record<string, Choice>, draft: string,
  inline: Record<string, string> = {},
): Record<string, Choice> {
  const one = composerOther(questions, choices)
  let out = choices
  for (const q of questions) {
    if (!otherPicked(q, choices)) continue
    out = { ...out, [q.id]: { kind: 'other', text: one ? draft : inline[q.id] ?? '' } }
  }
  return out
}

export function compose(questions: Pick<Question, 'id'>[], all: Record<string, Choice>): ComposedAnswer[] {
  return questions.map(q => {
    const c = all[q.id] ?? { kind: 'none' }
    if (c.kind === 'option') return { id: q.id, option: c.id }
    if (c.kind === 'options') return { id: q.id, options: c.ids }
    if (c.kind === 'repos') return { id: q.id, repos: c.repos }
    if (c.kind === 'channel') return { id: q.id, channel: { id: c.id, name: c.name } }
    if (c.kind === 'other' && c.text.trim()) return { id: q.id, other: c.text.trim() }
    if (c.kind === 'secret' && c.value) return { id: q.id, secret: c.value }
    if (c.kind === 'file') return { id: q.id, file: c.file }
    if (c.kind === 'skip') return { id: q.id, skipped: true }
    return { id: q.id }
  })
}

/** Server and model prose with each spaced " -- " as an em dash, outside code: fenced blocks
 *  and `backticked` runs keep theirs (`npm run dev -- --port 3000` is a command). For text
 *  drawn as markdown or plain words -- narration, the runbook, a verdict's sentences. */
export function dashes(text: string): string {
  return text.split(/(```[\s\S]*?(?:```|$))/).map((chunk, i) => i % 2 === 1
    ? chunk
    : chunk.split('`').map((part, j, all) =>
      j % 2 === 1 && j < all.length - 1 ? part : part.replace(/ -- /g, ' — ')).join('`'),
  ).join('')
}

export interface CardSpan { code: boolean; text: string }

/** A card's words as the person should read them: `backticked` runs are code, and a spaced
 *  " -- " (the server's sentence dash) is an em dash. Inside code nothing changes: `--port`
 *  is a flag. */
export function cardSpans(text: string): CardSpan[] {
  const parts = text.split('`')
  // An unpaired backtick is a character, not code.
  if (parts.length % 2 === 0) return [{ code: false, text: text.replace(/ -- /g, ' — ') }]
  return parts.map((part, i) => ({
    code: i % 2 === 1,
    text: i % 2 === 1 ? part : part.replace(/ -- /g, ' — '),
  })).filter(s => s.text)
}
