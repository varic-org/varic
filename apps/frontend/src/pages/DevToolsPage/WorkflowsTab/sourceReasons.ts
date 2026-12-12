/** One line per source a step could not ask — the `sources` event's `not_reached` entries,
 *  `{name, reason, id?}`, as the run log shows them under its `N not reached` row.
 *
 *  The reason is the resolver's own fragment (`credentials_core.sources`); this only frames it
 *  as a sentence and finds the word a person clicks. A sign-in row's entry carries its
 *  connection `id`, so "Integrations" lands on that row.
 *
 *  Pure, like nodeLogRows.ts. Run: npm test -w apps/frontend  (test/sign_in.test.mjs) */

export interface ReasonLine {
  /** The sentence, split around the linked word: `before` + `link` + `after`. */
  before: string
  link: string
  after: string
  /** Where `link` goes, or null when the sentence names nothing to open. */
  href: string | null
}

const WORD = 'Integrations'

function sentence(name: string, reason: string): string {
  // `nobody has signed in — connect it in Integrations` → `… signed in. Connect it in Integrations.`
  const framed = reason.trim().replace(/ — (\w)/g, (_m, c: string) => `. ${c.toUpperCase()}`)
  return `${name} wasn’t asked: ${framed}${/[.!?]$/.test(framed) ? '' : '.'}`
}

export function notReachedLines(notReached: unknown): ReasonLine[] {
  if (!Array.isArray(notReached)) return []
  return notReached.flatMap((e): ReasonLine[] => {
    if (!e || typeof e !== 'object') return []
    const { name, reason, id } = e as { name?: unknown; reason?: unknown; id?: unknown }
    if (typeof name !== 'string' || typeof reason !== 'string') return []
    const text = sentence(name, reason)
    const at = text.lastIndexOf(WORD)
    if (at === -1) return [{ before: text, link: '', after: '', href: null }]
    const conn = typeof id === 'string' || typeof id === 'number' ? `&conn=${encodeURIComponent(String(id))}` : ''
    return [{
      before: text.slice(0, at), link: WORD, after: text.slice(at + WORD.length),
      href: `/devtools?tab=integrations${conn}`,
    }]
  })
}
