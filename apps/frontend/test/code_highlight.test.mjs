// CODE FENCES GET HIGHLIGHTED — by a tokenizer this repo owns, not a 200-language library.
//
// WHY OURS. The frontend bundle already trips vite's 500 kB chunk warning at 3 MB, the
// runtime has no network, and every off-the-shelf highlighter (highlight.js, prism,
// shiki) ships either a megabyte of grammars or a WASM blob and a theme in hard-coded
// hex that would ignore this app's four palette × mode combinations. What chat answers
// actually contain is this repo: python, ts/tsx, sql, shell, json, yaml. So: seven
// families, four token kinds, three colour tokens, ~100 lines, zero dependencies. A
// fence in a language we do not know renders exactly as it does today — plain — which
// is honest, not degraded.
//
// THE INVARIANT THAT MATTERS is not prettiness: it is that highlighting never eats,
// reorders or invents a character. A highlighter that loses the last quote of a string
// silently corrupts the code a person is about to copy into a terminal.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'code-highlight-test-'))

const load = async (src, name) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const CHAT = '../src/pages/DevToolsPage/ChatTab'
const { highlight, HIGHLIGHTED } = await load(`${CHAT}/highlight.ts`, 'highlight.mjs')

const kinds = (code, lang) => highlight(code, lang).map(t => `${t.kind}:${t.text}`)
const of = (code, lang, kind) => highlight(code, lang).filter(t => t.kind === kind).map(t => t.text)

// ── the invariant ────────────────────────────────────────────────────────────

const CORPUS = [
  ['python', 'def f(x):\n    # add one\n    return x + 1  # done\n'],
  ['python', 'name = "o\'brien"\nq = \'\'\'triple\nquoted\'\'\'\n'],
  ['ts', "const s = `a ${b} c`\n// tail\n/* block\n   comment */\nexport default 0xff\n"],
  ['tsx', '<Box px="14px" />\n'],
  ['sql', "SELECT count(*) FROM t WHERE a = 'x' -- why\n"],
  ['bash', 'set -e\n# comment\necho "$HOME" | wc -l\n'],
  ['json', '{"a": [1, 2.5e3, true, null], "b": "c"}'],
  ['yaml', 'key: value  # note\nlist:\n  - 1\n  - "two"\n'],
  ['rust', 'fn main() { println!("hi"); }'],
  ['', 'just some prose in a bare fence'],
  ['python', ''],
  ['python', 'x = "unterminated\n'],
  ['ts', '/* never closed\n'],
  ['sql', "'unterminated"],
  ['python', '\n\n\n'],
  ['python', '# comment with no newline at end'],
]

test('tokens re-join into exactly the input — nothing eaten, nothing invented', () => {
  for (const [lang, code] of CORPUS) {
    const toks = highlight(code, lang)
    assert.equal(toks.map(t => t.text).join(''), code, `${lang || 'bare'}: text changed`)
    for (const t of toks) assert.ok(t.text.length > 0, `${lang}: empty token`)
  }
})

test('every token wears one of the four kinds and nothing else', () => {
  const allowed = new Set(['plain', 'comment', 'literal', 'keyword'])
  for (const [lang, code] of CORPUS) {
    for (const t of highlight(code, lang)) assert.ok(allowed.has(t.kind), `${t.kind} is not a kind`)
  }
})

test('a pathological fence neither throws nor blows up', () => {
  const nasty = ['`'.repeat(500), '"'.repeat(500), '#'.repeat(500), '/*'.repeat(500), 'x'.repeat(20000)]
  for (const lang of [...HIGHLIGHTED, 'nope', undefined]) {
    for (const code of nasty) {
      assert.doesNotThrow(() => highlight(code, lang), `${lang} on ${code.slice(0, 3)}`)
    }
  }
})

// ── what each family actually recognises ─────────────────────────────────────

test('python: hash comments, its keywords, its strings and numbers', () => {
  assert.deepEqual(of('# note\n', 'python', 'comment'), ['# note'])
  assert.deepEqual(of('def f():\n  return 1\n', 'python', 'keyword'), ['def', 'return'])
  assert.deepEqual(of('s = "hi" + \'there\'\n', 'python', 'literal'), ['"hi"', "'there'"])
  assert.deepEqual(of('n = 42 + 3.5\n', 'python', 'literal'), ['42', '3.5'])
  // A keyword is a whole word, never a substring: `default_return` is one identifier.
  assert.deepEqual(of('default_return = 1\n', 'python', 'keyword'), [])
})

test('ts: both comment styles, template strings, its keywords', () => {
  assert.deepEqual(of('// a\nx\n/* b */\n', 'ts', 'comment'), ['// a', '/* b */'])
  assert.deepEqual(of('const x = `t`\n', 'ts', 'literal'), ['`t`'])
  assert.deepEqual(of('export const f = async () => await g()\n', 'ts', 'keyword'),
    ['export', 'const', 'async', 'await'])
  // `#` is not a comment here — it is a private field.
  assert.deepEqual(of('class A { #n = 1 }\n', 'ts', 'comment'), [])
})

test('sql: double-dash comments and case-insensitive keywords', () => {
  assert.deepEqual(of('-- why\n', 'sql', 'comment'), ['-- why'])
  assert.deepEqual(of('select A from t where b = 1\n', 'sql', 'keyword'),
    ['select', 'from', 'where'])
  assert.deepEqual(of('SELECT * FROM t\n', 'sql', 'keyword'), ['SELECT', 'FROM'])
  // A bare `-` is arithmetic, not the start of a comment.
  assert.deepEqual(of('select a - b from t\n', 'sql', 'comment'), [])
})

test('json has no comments — a `//` in JSON is broken JSON, not a remark', () => {
  assert.deepEqual(of('{"a": 1} // no\n', 'json', 'comment'), [])
  assert.deepEqual(of('{"a": true, "b": null}', 'json', 'keyword'), ['true', 'null'])
})

test('shell and yaml hash comments', () => {
  assert.deepEqual(of('# note\nls\n', 'bash', 'comment'), ['# note'])
  assert.deepEqual(of('key: 1  # note\n', 'yaml', 'comment'), ['# note'])
})

test('an unknown language renders plain — we do not guess a grammar', () => {
  assert.deepEqual(kinds('fn main() {}', 'rust'), ['plain:fn main() {}'])
  assert.deepEqual(kinds('anything at all'), ['plain:anything at all'])
})

test('the aliases a model actually writes all resolve to a family', () => {
  for (const alias of ['py', 'python', 'ts', 'tsx', 'js', 'jsx', 'typescript', 'javascript',
                       'sql', 'sh', 'bash', 'shell', 'zsh', 'json', 'yaml', 'yml']) {
    assert.ok(HIGHLIGHTED.includes(alias), `${alias} is not recognised`)
    // One line every family has something to say about: a quoted string and a number.
    assert.ok(highlight('"a" 1\n', alias).some(t => t.kind !== 'plain'),
      `${alias} highlights nothing`)
  }
})

// ── the wiring: fences reach CodeFence, charts reach ChartBlock, tables survive ──

const MD = readFileSync(join(here, `${CHAT}/AnswerMarkdown.tsx`), 'utf8')
const FENCE = readFileSync(join(here, `${CHAT}/CodeFence.tsx`), 'utf8')

test('a code fence in an answer is rendered by CodeFence', () => {
  assert.match(MD, /from '\.\/CodeFence'/)
  assert.match(MD, /<CodeFence\b/)
  assert.match(FENCE, /from '\.\/highlight'/, 'CodeFence does not highlight')
})

test('inline code is untouched — highlighting a single word is noise', () => {
  // The `code` renderer still owns the inline pill (bg, border, accent ink); only the
  // fenced block goes through CodeFence.
  assert.match(MD, /code: \(/)
  assert.match(MD, /borderRadius="4px"/)
})

test('CodeFence paints with repo tokens only', () => {
  const hexes = [...FENCE.matchAll(/#[0-9a-fA-F]{3,8}\b/g)].map(m => m[0])
  assert.deepEqual(hexes, [], `hard-coded colours: ${hexes.join(', ')}`)
  for (const token of ['colors.muted', 'colors.accent', 'colors.text']) {
    assert.ok(FENCE.includes(token), `${token} unused — a kind is painted by something else`)
  }
})
