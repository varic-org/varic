// SYNTAX HIGHLIGHTING, OURS, ~100 LINES — see code_highlight.test.mjs for why not a library.
//
// Short version: the bundle already trips vite's 500 kB chunk warning at 3 MB, the runtime
// has no network, and every off-the-shelf highlighter ships its theme as hard-coded hex,
// which would ignore three of this app's four palette × mode combinations.
//
// SEVEN FAMILIES — python, ts/js, sql, shell, json, yaml — the languages a chat answer
// about THIS repo actually contains. A fence in anything else renders plain, exactly as
// it does today. Guessing a grammar is worse than not having one: a wrong keyword set
// paints identifiers as reserved words and the reader trusts it.
//
// FOUR KINDS, not twenty. comment / literal (strings and numbers together) / keyword /
// plain, because there are three ink tokens in this design system to paint them with. A
// nine-role Dracula clone would need nine hexes that exist in no palette.
//
// A leaf: imports nothing, and every token it emits is a slice of the input, so
// `tokens.join('') === code` always holds. That invariant — not prettiness — is the point:
// a highlighter that drops the closing quote of a string corrupts code someone is about
// to paste into a terminal.

export type TokenKind = 'plain' | 'comment' | 'literal' | 'keyword'
export type Token = { text: string; kind: TokenKind }

type Family = {
  /** Comment openers that run to end of line. */
  line: string[]
  /** Block comment delimiters, if the language has them. */
  block?: [string, string]
  /** String delimiters. A triple of any of them is scanned as one long string. */
  quotes: string[]
  keywords: Set<string>
  /** SQL means SELECT and select equally. */
  foldCase?: boolean
}

const words = (s: string) => new Set(s.split(/\s+/))

const PY: Family = {
  line: ['#'],
  quotes: ['"', "'"],
  keywords: words(`def class return if elif else for while in not and or is None True False
    import from as with try except finally raise lambda yield async await pass break
    continue global nonlocal del assert print self`),
}

const JS: Family = {
  line: ['//'],
  block: ['/*', '*/'],
  quotes: ['"', "'", '`'],
  keywords: words(`const let var function return if else for while do switch case break
    continue new delete typeof instanceof in of class extends super this null undefined
    true false async await try catch finally throw yield import export from default
    interface type enum implements readonly as satisfies public private protected static
    void never unknown any string number boolean`),
}

const SQL: Family = {
  line: ['--'],
  block: ['/*', '*/'],
  quotes: ["'", '"'],
  foldCase: true,
  keywords: words(`select from where group by order limit offset join left right inner outer
    full on as and or not null is in between like ilike exists distinct having union all
    insert into values update set delete create table view index drop alter add primary key
    foreign references default case when then else end asc desc count sum avg min max
    coalesce cast with returning`),
}

const SH: Family = {
  line: ['#'],
  quotes: ['"', "'"],
  keywords: words(`if then else elif fi for while do done case esac function return export
    local readonly source echo cd exit set unset trap`),
}

const JSON_F: Family = { line: [], quotes: ['"'], keywords: words('true false null') }

const YAML: Family = { line: ['#'], quotes: ['"', "'"], keywords: words('true false null yes no on off') }

const FAMILIES: Record<string, Family> = {
  py: PY, python: PY,
  js: JS, jsx: JS, javascript: JS, ts: JS, tsx: JS, typescript: JS,
  sql: SQL,
  sh: SH, bash: SH, shell: SH, zsh: SH, console: SH,
  json: JSON_F,
  yaml: YAML, yml: YAML,
}

/** The fence languages that get painted. Anything else renders plain. */
export const HIGHLIGHTED = Object.keys(FAMILIES)

const isWord = (c: string) => /[A-Za-z0-9_$]/.test(c)
const isDigit = (c: string) => c >= '0' && c <= '9'

export function highlight(code: string, lang?: string): Token[] {
  const family = lang ? FAMILIES[lang.toLowerCase()] : undefined
  if (!family || !code) return code ? [{ text: code, kind: 'plain' }] : []

  const out: Token[] = []
  let plain = ''
  const flush = () => { if (plain) { out.push({ text: plain, kind: 'plain' }); plain = '' } }
  const push = (text: string, kind: TokenKind) => { flush(); out.push({ text, kind }) }

  let i = 0
  while (i < code.length) {
    const rest = code.slice(i)

    const opener = family.line.find(o => rest.startsWith(o))
    if (opener) {
      const nl = code.indexOf('\n', i)
      const end = nl === -1 ? code.length : nl
      push(code.slice(i, end), 'comment')
      i = end
      continue
    }

    if (family.block && rest.startsWith(family.block[0])) {
      const close = code.indexOf(family.block[1], i + family.block[0].length)
      const end = close === -1 ? code.length : close + family.block[1].length
      push(code.slice(i, end), 'comment')
      i = end
      continue
    }

    const quote = family.quotes.find(q => rest.startsWith(q))
    if (quote) {
      // A triple quote is one string that spans lines (python docstrings); a single one
      // stops at its pair, at a newline, or at end of input — an unterminated string
      // must not swallow the rest of the file.
      const triple = quote.repeat(3)
      const end = rest.startsWith(triple)
        ? scanTo(code, i + 3, triple, false)
        : scanTo(code, i + 1, quote, true)
      push(code.slice(i, end), 'literal')
      i = end
      continue
    }

    const c = code[i]
    if (isDigit(c) && !isWord(code[i - 1] ?? ' ')) {
      let j = i
      while (j < code.length && /[0-9a-fA-FxXoObB._]/.test(code[j])) j += 1
      push(code.slice(i, j), 'literal')
      i = j
      continue
    }

    if (isWord(c) && !isWord(code[i - 1] ?? ' ')) {
      let j = i
      while (j < code.length && isWord(code[j])) j += 1
      const word = code.slice(i, j)
      const probe = family.foldCase ? word.toLowerCase() : word
      if (family.keywords.has(probe)) push(word, 'keyword')
      else plain += word
      i = j
      continue
    }

    plain += c
    i += 1
  }
  flush()
  return out
}

/** Index just past the closing delimiter, or at the stop point if it never closes. */
function scanTo(code: string, from: number, close: string, stopAtNewline: boolean): number {
  let i = from
  while (i < code.length) {
    const c = code[i]
    if (c === '\\') { i += 2; continue }
    if (stopAtNewline && c === '\n') return i
    if (code.startsWith(close, i)) return i + close.length
    i += 1
  }
  return code.length
}
