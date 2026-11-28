/**
 * Load a react-free TypeScript DIRECTORY and return what its `index.ts` exports.
 *
 * WHY A DIRECTORY AND NOT A FILE. Several node tests transpile one `.ts` and import the
 * result. That works exactly until a split moves the code they assert on into a sibling —
 * the path still resolves, the transpile still succeeds, and the suite goes on passing while
 * testing something else. `test_source_path_refs` cannot see it: it catches a path that stops
 * RESOLVING, not a path that still resolves while the code moves out. Reading the DIRECTORY
 * is what makes the next split invisible to the test, which is the whole point.
 *
 * `test-support/chat_family.mjs` solved the same problem for the ChatTab helpers by merging
 * every member's namespace. This is the other shape and the right one for a family with a
 * BARREL: compile every member, then import only `index.ts` and return exactly the surface
 * `from './thatDirectory'` gives an app file. A merged namespace would double-count every
 * name an `export *` re-exports and report it as a duplicate.
 *
 * NO REGEXES. Specifiers are read out of the EMITTED JS (esbuild has already dropped every
 * type-only import) with the TypeScript compiler API — the same parser `tsc` runs, and the
 * same reason `refactor_guard_ts.mjs` uses it: pattern-matching TypeScript is how
 * `devtoolsService.ts` came to have 69 exported types from an original 66.
 *
 * A member reaching for react, the service layer or anything outside the directory is not
 * part of a pure layer and this will fail loudly on it rather than skip it — a member that
 * should load and does not is an error, not a silent omission.
 */
import { readdirSync, readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, basename, resolve, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { transformSync, buildSync } = require('esbuild')
// The provider registry is a react-free leaf of generated data that every layer may read, so a
// member importing it stays pure: it is bundled beside the family.
const REGISTRY_DIR = resolve(dirname(fileURLToPath(import.meta.url)), '../src/providers')
const ts = require('typescript')

/** Every module specifier in the emitted JS, with the span of its string literal. Import AND
 *  export declarations: `export * from './y'` is a runtime edge too. */
function specifiers(js, file) {
  const sf = ts.createSourceFile(file, js, ts.ScriptTarget.Latest, true, ts.ScriptKind.JS)
  const out = []
  for (const st of sf.statements) {
    if (!(ts.isImportDeclaration(st) || ts.isExportDeclaration(st)) || !st.moduleSpecifier) continue
    out.push({
      text: st.moduleSpecifier.text,
      start: st.moduleSpecifier.getStart(sf),
      end: st.moduleSpecifier.getEnd(),
    })
  }
  return out
}

/**
 * Compile every `.ts` in `dir` into a temp directory and return that directory.
 *
 * Separate from `loadDir` for the one caller that needs the PATH as well as the surface:
 * `github_connect.test.mjs` also loads `githubConnect.ts`, which lives outside the family and
 * imports `./credentialState` at runtime, so its specifier has to be rewritten to point at
 * the barrel emitted here. Compiling that family a second time by hand is what this helper
 * exists to stop.
 */
export function compileDir(dir) {
  const files = readdirSync(dir).filter(f => f.endsWith('.ts') && !f.endsWith('.d.ts')).sort()
  if (!files.includes('index.ts')) {
    throw new Error(`${dir} has no index.ts — loadDir loads a directory through its barrel`)
  }
  const out = mkdtempSync(join(tmpdir(), `${basename(dir)}-dir-`))
  const members = new Set(files.map(f => f.slice(0, -3)))
  for (const f of files) {
    const js = transformSync(readFileSync(join(dir, f), 'utf8'), { loader: 'ts', format: 'esm' }).code
    let text = js
    // Descending, so an earlier splice never invalidates a later offset.
    for (const r of [...specifiers(js, f)].sort((a, b) => b.start - a.start)) {
      const target = resolve(dir, r.text)
      if (dirname(target) === REGISTRY_DIR) {
        const bundled = join(out, `_${basename(target)}.mjs`)
        buildSync({ entryPoints: [`${target}.ts`], bundle: true, format: 'esm', outfile: bundled, logLevel: 'silent' })
        text = `${text.slice(0, r.start)}'${bundled}'${text.slice(r.end)}`
        continue
      }
      if (!(r.text.startsWith('./') && members.has(r.text.slice(2)))) {
        throw new Error(
          `${basename(dir)}/${f} imports ${r.text} at runtime — outside the family, so this `
          + 'directory is not the pure leaf the test assumes it is')
      }
      text = `${text.slice(0, r.start)}'${r.text}.mjs'${text.slice(r.end)}`
    }
    writeFileSync(join(out, `${f.slice(0, -3)}.mjs`), text)
  }
  return out
}

/** The surface `from './thatDirectory'` gives an app file. */
export async function loadDir(dir) {
  return import(pathToFileURL(join(compileDir(dir), 'index.mjs')).href)
}
