import { spawnSync } from 'node:child_process'
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { extractFiles, safeSpecName, specProblems } from './aiGuard.ts'
import type { CaseRow } from './cases.ts'
import { csvLine } from './cases.ts'
import type { LLM, Msg } from './llm.ts'
import { failureText, type Runner, runSpecs } from './runSpecs.ts'

/** The AI writer: for a change no test covers, write specs, run each one for real, repair it from
 * what the run showed, and keep only the ones that pass. Nothing it writes is trusted until a
 * run says so, and a spec that cheats (skips, sleeps, catches, CSS selectors) is never run. */

const DIFF_LIMIT = 60_000
const CONTEXT_LIMIT = 40_000

export interface WriteInput {
  /** The repo root (where git runs). */
  root: string
  configPath: string
  specsDir: string
  /** The cases pattern's folder; a new case lands in `ai.csv` there. */
  casesDir?: string
  catalog: Map<string, CaseRow>
  llm: LLM
  base: string
  head: string
  /** Only a change touching one of these path prefixes gets new tests; empty = any change. */
  paths?: string[]
  /** Files (relative to the config) the model reads first: helpers, conventions. */
  context?: string[]
  maxTries?: number
  maxTests?: number
  out: string
  run?: Runner
}

export interface WrittenSpec {
  file: string
  status: 'kept' | 'dropped'
  tries: number
  reason: string
}

export interface WriteReport {
  skipped?: string
  specs: WrittenSpec[]
  newCases: string[]
}

function git(root: string, ...args: string[]): string {
  const p = spawnSync('git', args, { cwd: root, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 })
  if (p.status !== 0) throw new Error(`git ${args.join(' ')}: ${p.stderr.trim()}`)
  return p.stdout
}

/** The PR's change: `base...head`, or `base` against the working tree when head is `WORKTREE`
 * (writing tests for a change not committed yet). With `paths`, only the diff under them. */
export function prDiff(root: string, base: string, head: string, paths: string[] = []): { files: string[]; diff: string } {
  const range = head === 'WORKTREE' ? [base] : [`${base}...${head}`]
  const only = paths.length ? ['--', ...paths] : []
  const files = git(root, 'diff', '--name-only', ...range, ...only).split('\n').filter(Boolean)
  let diff = git(root, 'diff', ...range, ...only)
  if (diff.length > DIFF_LIMIT) diff = diff.slice(0, DIFF_LIMIT) + `\n… (cut, ${diff.length - DIFF_LIMIT} more chars)`
  return { files, diff }
}

export const SYSTEM = [
  'You write end-to-end tests for a web app with Playwright Test (TypeScript) on the `e2e-engine` package.',
  "Rules for every spec: `import { test, expect } from 'e2e-engine'`; each test has `annotation: { type: 'case', description: '<CASE-ID>' }`",
  "(an existing case id when one fits, otherwise a new UPPER-KEBAB id ending in -001) and tags like ['@regression'];",
  'select elements ONLY by role + accessible name, label or text (getByRole/getByLabel/getByText) — never CSS, XPath, .locator or $;',
  'never waitForTimeout, never .skip/.only/.fixme/.fail, never try/catch; wait with expect(...).toBeVisible() etc.;',
  'use the fixtures the examples use (goto, page, api, unique). Each test checks what a user would see happen.',
  'Write each file as one ```ts block whose info line is `ts file=<short-name>.spec.ts`.',
].join('\n')

function readContext(root: string, files: string[] = []): string {
  let total = ''
  for (const f of files) {
    const p = resolve(root, f)
    if (!existsSync(p) || total.length > CONTEXT_LIMIT) continue
    total += `\n### ${f}\n\`\`\`\n${readFileSync(p, 'utf8').slice(0, 12_000)}\n\`\`\`\n`
  }
  return total
}

export function writerPrompt(diff: string, catalog: Map<string, CaseRow>, examples: string, context: string, maxTests: number): string {
  const cases = [...catalog.entries()].slice(0, 400).map(([id, r]) => `- ${id}: ${r.title}`)
  return [
    `Below is a pull request's diff. If it adds or changes something a user can see or do that the existing tests do not cover, write at most ${maxTests} new spec file(s) that test it. If nothing needs a new end-to-end test, answer exactly NONE.`,
    '',
    '## Project helpers and conventions',
    context || '(none)',
    '## Existing specs (style to copy)',
    examples,
    '## Written cases (id: title)',
    cases.join('\n') || '(none)',
    '## Diff',
    '```diff\n' + diff + '\n```',
  ].join('\n')
}

function examples(specsDir: string): string {
  const specs = existsSync(specsDir) ? readdirSync(specsDir).filter((f) => f.endsWith('.spec.ts')).sort() : []
  return specs
    .slice(0, 2)
    .map((f) => `### ${f}\n\`\`\`ts\n${readFileSync(join(specsDir, f), 'utf8').slice(0, 8000)}\n\`\`\``)
    .join('\n')
}

/** `[case id, test title]` for each test in a spec. */
export function specCases(body: string): [string, string][] {
  const out: [string, string][] = []
  for (const m of body.matchAll(/test\(\s*(['"`])([^'"`]+)\1[\s\S]*?type:\s*['"]case['"],\s*description:\s*['"]([^'"]+)['"]/g)) {
    out.push([m[3], m[2]])
  }
  return out
}

function addCases(dir: string | undefined, catalog: Map<string, CaseRow>, body: string): string[] {
  if (!dir) return []
  const fresh = specCases(body).filter(([id]) => !catalog.has(id))
  if (!fresh.length) return []
  const file = join(dir, 'ai.csv')
  if (!existsSync(file)) writeFileSync(file, 'id,title,priority\n')
  for (const [id, title] of fresh) {
    appendFileSync(file, csvLine([id, title, 'P2']) + '\n')
    catalog.set(id, { id, title, priority: 'P2' })
  }
  return fresh.map(([id]) => id)
}

/** Write one spec, run it, repair it from the run, up to `maxTries`; a spec that never passes is
 * deleted. `convo` is the conversation that proposed it. */
async function settle(i: WriteInput, convo: Msg[], name: string, body: string, n: number): Promise<WrittenSpec> {
  const path = join(i.specsDir, name)
  const tries = i.maxTries ?? 3
  const run = i.run ?? runSpecs
  let why = ''
  for (let t = 1; t <= tries; t++) {
    const problems = specProblems(body)
    if (problems.length) {
      why = `breaks the rules: ${problems.join('; ')}`
    } else {
      writeFileSync(path, body)
      const r = run(i.configPath, [path], join(i.out, `write-${n}-${t}`))
      if (r.ok) return { file: path, status: 'kept', tries: t, reason: `passed on try ${t}` }
      why = 'it failed when run:\n\n' + failureText(r)
    }
    if (t === tries) break
    convo.push({ role: 'user', content: `\`${name}\` ${why}\n\nReturn the whole corrected file as one \`\`\`ts file=${name} block. Fix the test, never the checks: do not drop or loosen an expect to make it pass.` })
    const answer = await i.llm.chat(SYSTEM, convo)
    convo.push({ role: 'assistant', content: answer })
    body = extractFiles(answer)[0]?.body ?? body
  }
  rmSync(path, { force: true })
  return { file: path, status: 'dropped', tries, reason: why.split('\n')[0] }
}

export async function writeSpecs(i: WriteInput): Promise<WriteReport> {
  const paths = i.paths ?? []
  const { files, diff } = prDiff(i.root, i.base, i.head, paths)
  if (!files.length) {
    return { skipped: paths.length ? `no change under ${paths.join(', ')}` : 'no change', specs: [], newCases: [] }
  }
  const maxTests = i.maxTests ?? 3
  const prompt = writerPrompt(diff, i.catalog, examples(i.specsDir), readContext(dirname(i.configPath), i.context), maxTests)
  const convo: Msg[] = [{ role: 'user', content: prompt }]
  const answer = await i.llm.chat(SYSTEM, convo)
  convo.push({ role: 'assistant', content: answer })
  mkdirSync(i.out, { recursive: true })
  writeFileSync(join(i.out, 'writer-answer.md'), answer) // what the model said, for a human reading a miss
  const proposed = extractFiles(answer).slice(0, maxTests)
  if (!proposed.length) return { skipped: /^\s*NONE\b/.test(answer) ? 'the model found nothing new to test' : 'the model wrote no spec file', specs: [], newCases: [] }
  const specs: WrittenSpec[] = []
  const newCases: string[] = []
  for (const [n, f] of proposed.entries()) {
    const name = safeSpecName(f.name)
    if (!name || existsSync(join(i.specsDir, name))) {
      specs.push({ file: join(i.specsDir, f.name), status: 'dropped', tries: 0, reason: 'name is not a new spec file' })
      continue
    }
    const done = await settle(i, [...convo], name, f.body, n)
    specs.push(done)
    if (done.status === 'kept') newCases.push(...addCases(i.casesDir, i.catalog, readFileSync(done.file, 'utf8')))
  }
  return { specs, newCases }
}
