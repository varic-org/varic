import { spawnSync } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import type { ResultsDoc, TestDoc } from './reporter.ts'

/** Run some spec files once (no retries) through the project's own config and read back what
 * happened: the AI writer and fixer judge a spec only by a real run of it. */

export interface SpecRun {
  ok: boolean
  tests: TestDoc[]
  /** Errors outside any test (a spec that does not compile, a boot that failed). */
  errors: string[]
  out: string
}

const SNAPSHOT_CAP = 6000

export type Runner = (configPath: string, files: string[], out: string) => SpecRun

export const runSpecs: Runner = (configPath, files, out) => {
  const cwd = dirname(configPath)
  const env: NodeJS.ProcessEnv = { ...process.env, E2E_OUT: out, E2E_RUN_ID: `ai-${Date.now()}`, E2E_TRIGGER: 'ai' }
  delete env.E2E_EVENTS_URL
  const args = ['playwright', 'test', '-c', configPath, '--retries', '0', ...files.map((f) => relative(cwd, f))]
  const p = spawnSync('npx', args, { cwd, env, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024, timeout: 30 * 60_000 })
  const path = join(out, 'results.json')
  if (!existsSync(path)) {
    const tail = `${p.stdout ?? ''}\n${p.stderr ?? ''}`.trim().split('\n').slice(-40).join('\n')
    return { ok: false, tests: [], errors: [tail || `playwright exited ${p.status}`], out }
  }
  const doc = JSON.parse(readFileSync(path, 'utf8')) as ResultsDoc
  const tests = doc.tests
  const ok = tests.length > 0 && tests.every((t) => t.status === 'passed') && !doc.run.errors.length
  return { ok, tests, errors: doc.run.errors, out }
}

/** The page as Playwright saw it when a test failed (its accessibility snapshot), capped: what
 * lets a model repair a selector against the real screen. */
export function failureSnapshot(out: string, t: TestDoc): string {
  for (const a of t.artifacts) {
    const dir = join(out, dirname(a))
    if (!existsSync(dir)) continue
    const ctx = readdirSync(dir).find((f) => f === 'error-context.md')
    if (ctx) {
      const text = readFileSync(join(dir, ctx), 'utf8')
      const snap = text.indexOf('# Page snapshot')
      const body = snap >= 0 ? text.slice(snap) : text
      return body.length > SNAPSHOT_CAP ? body.slice(0, SNAPSHOT_CAP) + '\n… (cut)' : body
    }
  }
  return '(no page snapshot)'
}

/** A Playwright error without its "Browser logs" block (the browser's launch line and flags),
 * which can fill the whole budget and push out the line that says why: "element is not enabled". */
export function cleanError(text: string): string {
  let out = text
  for (let at = out.indexOf('Browser logs:'); at >= 0; at = out.indexOf('Browser logs:')) {
    const rest = out.slice(at)
    const next = [rest.indexOf('\nCall log:'), rest.indexOf('\nError:')].filter((i) => i > 0)
    out = out.slice(0, at) + (next.length ? rest.slice(Math.min(...next) + 1) : '')
  }
  return out.trim()
}

/** What went wrong in a run, for the model: each failed test's error and page snapshot. */
export function failureText(run: SpecRun): string {
  const parts = run.errors.map((e) => '### Error outside the tests\n```\n' + e.slice(-3000) + '\n```')
  for (const t of run.tests.filter((x) => x.status !== 'passed')) {
    parts.push(`### ${t.title} (${t.status})`, '```\n' + cleanError(t.error).slice(0, 4000) + '\n```', failureSnapshot(run.out, t))
  }
  return parts.join('\n\n') || 'No test ran: the file may not define any test.'
}
