// `?tab=settings&section=credentials` is REDIRECTED, never 404'd (R294).
//
// This gate exists because Step 6a made the redirect load-bearing and nothing was
// holding it. `credentials` left the `Section` union in the same change, so
// `resolveSection` now falls through to its default — meaning a deleted redirect does
// not error, does not 404, and does not warn: every bookmark, support reply and shipped
// desktop build that names the old address silently lands the user on **Harness**, a
// pane with no credential on it, with nothing anywhere saying why. That is the failure
// mode this repo pays for most often (a stale path that resolves to something plausible),
// and it was one line away from being unguarded.
//
// EVALUATED, NOT MATCHED. The real function is lifted out of navigation.ts and RUN, so
// this fails if the redirect is deleted (it cannot be found), if it stops firing, or if
// it starts pointing somewhere that cannot fix a credential. A regex over the file would
// pass on a function that had been commented out of the effect.
//
// Lifted rather than imported because navigation.ts pulls react + react-router-dom, and
// the temp module these tests evaluate cannot resolve bare specifiers. Same technique as
// credential_save_stage.test.mjs.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')

const SRC = readFileSync(join(here, '../src/pages/DevToolsPage/navigation.ts'), 'utf8')

/** The whole declaration of `function <name>`, type-stripped. */
const functionNamed = (src, name) => {
  const at = src.indexOf(`function ${name}`)
  assert.notEqual(at, -1, `navigation.ts no longer declares ${name} — the legacy `
    + '?section=credentials deep link now falls through to the default pane in silence')
  let i = src.indexOf('{', at)
  const start = i
  let depth = 0
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++
    else if (src[i] === '}' && --depth === 0) break
  }
  return transformSync(src.slice(at, i + 1), { loader: 'ts' }).code
}

const legacyCredentialsRedirect = new Function(
  `${functionNamed(SRC, 'legacyCredentialsRedirect')}; return legacyCredentialsRedirect`,
)()

const redirect = (qs) => {
  const out = legacyCredentialsRedirect(new URLSearchParams(qs))
  return out === null ? null : Object.fromEntries(out)
}

test('the retired Settings section lands on Integrations, focused on GitHub', () => {
  const next = redirect('tab=settings&section=credentials')
  assert.ok(next, 'the legacy deep link was not redirected — it lands on Harness in silence')
  assert.equal(next.tab, 'integrations')
  // Not merely "somewhere in Integrations": R294 says the user sees the credential they
  // were sent to fix, without hunting. `focusedSlot` maps this to the GitHub slot.
  assert.equal(next.section, 'github')
})

test('the rest of the address survives the redirect', () => {
  // Losing project_id would send the user to Integrations for NO project — a redirect
  // that technically fires and still strands them.
  const next = redirect('tab=settings&section=credentials&project_id=42&stream=general')
  assert.equal(next.project_id, '42')
  assert.equal(next.stream, 'general')
})

test('it fires ONLY for the retired pair, so every other navigation is untouched', () => {
  // The effect that calls this runs on every navigation in the app. A redirect that
  // answered too eagerly would rewrite unrelated addresses on every route change.
  assert.equal(redirect('tab=settings&section=environment'), null)
  assert.equal(redirect('tab=settings'), null)
  assert.equal(redirect('tab=integrations&section=credentials'), null)
  assert.equal(redirect(''), null)
})

// ── R294's other half: no string still NAMES the deleted screen ──────────────────
// A redirect that works and copy that still says "in Credentials" leaves the user hunting
// for a section this epic removed. The redirect is lifted and run above; this is a scan,
// because the property is "nowhere in the app", which nothing can be lifted to prove.

const SRC_ROOT = join(here, '../src')

const tsFiles = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap(e => (
  e.isDirectory()
    ? tsFiles(join(dir, e.name))
    : (/\.tsx?$/.test(e.name) ? [join(dir, e.name)] : [])
))

/** The file with its comments blanked and its line numbering intact. COMMENTS ARE THE
 *  POINT of the exclusion: the two places that still spell the old address are records of
 *  WHY the pointer was removed, and a scan that forbade writing that down would be asking
 *  the codebase to forget its own reason. Only shipped prose is in scope. */
const withoutComments = (src) => src
  .replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
  .replace(/(^|[^:])\/\/.*$/gm, '$1')

test('no frontend string sends a user to "Credentials" for a token', () => {
  // Deliberately narrow: `putCredentials`, `CredentialStatus` and friends are wire and
  // type names, not prose. What R294 bans is the SENTENCE — a token living "in
  // Credentials", or a path through "Settings › Credentials".
  const banned = /\b(?:in|under|to|from) Credentials\b|Settings\s*(?:›|>|\/)\s*Credentials/
  const hits = tsFiles(SRC_ROOT)
    .map(f => [f, withoutComments(readFileSync(f, 'utf8'))])
    .flatMap(([f, src]) => src.split('\n')
      .map((line, i) => (banned.test(line) ? `${f.slice(SRC_ROOT.length + 1)}:${i + 1}: ${line.trim()}` : null))
      .filter(Boolean))
  assert.deepEqual(hits, [],
    `these point at the screen this epic deleted:\n${hits.join('\n')}`)
})

test('the effect still consumes it — the function is not orphaned', () => {
  // The lift above proves the FUNCTION is correct; it cannot see whether anything calls
  // it. A redirect nobody invokes is identical, from the user's side, to a deleted one.
  assert.match(
    SRC,
    /const redirect = legacyCredentialsRedirect\(searchParams\)[\s\S]{0,300}?setSearchParams\(redirect/,
    'legacyCredentialsRedirect is no longer applied by the navigation effect',
  )
})
