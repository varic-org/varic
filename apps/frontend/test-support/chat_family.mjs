/**
 * Load the ChatTab helpers FAMILY — the DIRECTORY, not one file.
 *
 * WHY THIS EXISTS. `fence.test.mjs`, `fence_parity.test.mjs` and `transcript_body.test.mjs`
 * each read `ChatTab/helpers.ts` by path, transpiled it, and imported the result. That works
 * exactly until a split moves the code they assert on into a sibling — the path still
 * resolves, the transpile still succeeds, and the suite goes on passing while testing
 * something else. That is this marathon's worst regression, and `test_source_path_refs`
 * cannot see it: it catches a path that stops RESOLVING, not a path that still resolves
 * while the code moves out.
 *
 * The Python half of the repo already fixed this by reading the directory —
 * `_family()` in `orchestrator/tests/test_preview_invariants.py` globs `*.ts*` and joins.
 * Those tests only match TEXT, so a join is enough. These tests RUN the code, so the
 * equivalent is to compile every member and merge their namespaces.
 *
 * THE RULE, stated rather than discovered by try/catch: a member of the family is every
 * plain `.ts` file in the directory whose remaining runtime imports are only (a) other
 * members, or (b) the icon module, which is stubbed. Anything reaching for react, the
 * service layer or a path outside the directory is not part of the pure layer and is left
 * out. Nothing is skipped because it happened to throw — a member that should load and
 * doesn't is an error, not a silent omission.
 *
 * NO REGEXES. Imports are read out of the EMITTED JS (esbuild has already dropped every
 * type-only import) with the TypeScript compiler API — the same parser `tsc` runs, and the
 * same reason `refactor_guard_ts.mjs` uses it: pattern-matching TypeScript is how
 * `devtoolsService.ts` came to have 69 exported types from an original 66.
 */
import { readdirSync, readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { transformSync } = require('esbuild')
const ts = require('typescript')

const here = dirname(fileURLToPath(import.meta.url))
const DIR = join(here, '../src/pages/DevToolsPage/ChatTab')
const ICONS = '@varic/ui/icons'
const ICON_STUB = './__icons.mjs'

/** Every module specifier in the emitted JS, with the span of its string literal and the
 *  names imported through it. Import AND export declarations: `export { x } from './y'`
 *  is a runtime edge too. */
function specifiers(js, file) {
  const sf = ts.createSourceFile(file, js, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS)
  const out = []
  for (const st of sf.statements) {
    if (!(ts.isImportDeclaration(st) || ts.isExportDeclaration(st)) || !st.moduleSpecifier) continue
    const bindings = st.importClause?.namedBindings
    out.push({
      text: st.moduleSpecifier.text,
      start: st.moduleSpecifier.getStart(sf),
      end: st.moduleSpecifier.getEnd(),
      names: bindings && ts.isNamedImports(bindings) ? bindings.elements.map(e => e.name.text) : [],
    })
  }
  return out
}

const files = readdirSync(DIR).filter(f => f.endsWith('.ts') && !f.endsWith('.d.ts')).sort()
const compiled = new Map()
for (const f of files) {
  const js = transformSync(readFileSync(join(DIR, f), 'utf8'), { loader: 'ts', format: 'esm' }).code
  compiled.set(f.slice(0, -3), { js, refs: specifiers(js, f) })
}

// Fixed point: drop a member whose imports reach outside the family, then re-check the
// members that imported IT. Terminates because the loadable set only ever shrinks.
const loadable = new Set(compiled.keys())
for (let changed = true; changed;) {
  changed = false
  for (const name of [...loadable]) {
    const ok = compiled.get(name).refs.every(r => (
      r.text === ICONS || (r.text.startsWith('./') && loadable.has(r.text.slice(2)))
    ))
    if (!ok) { loadable.delete(name); changed = true }
  }
}

export const FAMILY = [...loadable].sort()

const out = mkdtempSync(join(tmpdir(), 'chat-family-'))
const iconNames = new Set()
for (const name of FAMILY) {
  for (const r of compiled.get(name).refs) if (r.text === ICONS) r.names.forEach(n => iconNames.add(n))
}
// The icon components are never CALLED by anything in this layer — they are only ever placed
// in an element — so a null per name is a faithful stand-in, and generating the list from
// the family's own imports means a new icon never has to be added here by hand.
writeFileSync(join(out, '__icons.mjs'), [...iconNames].map(n => `export const ${n} = null\n`).join(''))

for (const name of FAMILY) {
  const { js, refs } = compiled.get(name)
  let text = js
  // Descending, so an earlier splice never invalidates a later offset.
  for (const r of [...refs].sort((a, b) => b.start - a.start)) {
    const to = r.text === ICONS ? ICON_STUB : `${r.text}.mjs`
    text = `${text.slice(0, r.start)}'${to}'${text.slice(r.end)}`
  }
  writeFileSync(join(out, `${name}.mjs`), text)
}

// ONE namespace over the whole family, so a test asking for `transcriptBody` or discovering
// `*_TAG` exports finds them wherever in the directory they now live. A collision is a hard
// error: two members exporting one name is a real defect (the DUPLICATED verdict), not
// something to resolve by import order.
const family = {}
for (const name of FAMILY) {
  const mod = await import(pathToFileURL(join(out, `${name}.mjs`)).href)
  for (const [k, v] of Object.entries(mod)) {
    if (k in family) throw new Error(`ChatTab/: two members both export ${k} (second: ${name}.ts)`)
    family[k] = v
  }
}

export default family
