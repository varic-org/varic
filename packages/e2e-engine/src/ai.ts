import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { CaseRow } from './cases.ts'
import type { ResultsDoc, TestDoc } from './reporter.ts'
import { redact, SECRET_NAME } from './secrets.ts'

/** The two AI helpers. Both pipe a prompt to any CLI that reads stdin and write notes for a
 * human; neither touches a spec. The command is `ai.command` in the config, or $E2E_AI_COMMAND. */

export class AIError extends Error {}

const DIFF_LIMIT = 60_000
const BOOT_TAIL = 40

export function aiCommand(configured: string[] | undefined, env = process.env): string[] {
  const cmd = env.E2E_AI_COMMAND ? env.E2E_AI_COMMAND.split(/\s+/).filter(Boolean) : (configured ?? [])
  if (!cmd.length) throw new AIError('no AI command: set ai.command in the config or E2E_AI_COMMAND')
  return cmd
}

/** No variable whose name looks like a credential, except the ones $E2E_AI_KEEP_ENV names. */
export function scrubbedEnv(env: NodeJS.ProcessEnv = process.env): NodeJS.ProcessEnv {
  const keep = new Set((env.E2E_AI_KEEP_ENV ?? '').split(',').map((s) => s.trim()).filter(Boolean))
  return Object.fromEntries(Object.entries(env).filter(([k]) => keep.has(k) || !SECRET_NAME.test(k)))
}

/** Run the AI CLI in an empty temp dir with a scrubbed env; the prompt goes on stdin. */
export function ask(cmd: string[], prompt: string, timeoutS = 1800): string {
  const cwd = mkdtempSync(join(tmpdir(), 'e2e-ai-'))
  try {
    const p = spawnSync(cmd[0], cmd.slice(1), {
      input: redact(prompt),
      cwd,
      env: scrubbedEnv(),
      encoding: 'utf8',
      timeout: timeoutS * 1000,
      maxBuffer: 64 * 1024 * 1024,
    })
    if (p.error) throw new AIError(`${cmd.join(' ')}: ${p.error.message}`)
    if (p.status !== 0) throw new AIError(`${cmd.join(' ')} exited ${p.status}: ${p.stderr.trim().slice(-2000)}`)
    return p.stdout
  } finally {
    rmSync(cwd, { recursive: true, force: true })
  }
}

function git(root: string, ...args: string[]): string {
  const p = spawnSync('git', args, { cwd: root, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 })
  if (p.status !== 0) throw new AIError(`git ${args.join(' ')}: ${p.stderr.trim()}`)
  return p.stdout
}

/** Catalog rows whose id or title shares a word (4+ letters) with a changed file's path. */
export function touchedCases(files: string[], catalog: Map<string, CaseRow>): [string, string][] {
  const words = new Set(files.flatMap((f) => f.toLowerCase().split(/[^a-z0-9]+/)).filter((w) => w.length >= 4))
  const hits: [string, string][] = []
  for (const [id, row] of catalog) {
    const text = `${id} ${row.title ?? ''}`.toLowerCase().split(/[^a-z0-9]+/)
    if (text.some((w) => words.has(w))) hits.push([id, row.title ?? ''])
  }
  return hits
}

export function writeCasesPrompt(diff: string, cases: [string, string][], example: string): string {
  return [
    'You write end-to-end tests for a web app with Playwright Test (TypeScript) on the `e2e-engine` ' +
      'package. Below: a code diff, the written test cases that look related, and one existing spec ' +
      'as the style to copy.',
    '',
    "Propose new or updated specs for the behaviour this diff changes. Rules: `import { test, expect } from 'e2e-engine'`, " +
      "give each test `annotation: { type: 'case', description: <case id> }` and tags like '@p0' ('@real' " +
      'if it also runs on the real-model lane), select elements by role + accessible name / label / text only ' +
      '(never CSS, coordinates or waitForTimeout), use the goto, api, unique and fakeModel fixtures. A real-lane ' +
      'test asserts structure, never model text. Output Markdown: for each spec a short why, then one ```ts block.',
    '',
    '## Related written cases',
    ...(cases.length ? cases.map(([id, t]) => `- ${id}: ${t}`) : ['(none matched)']),
    '',
    '## Style example',
    example ? '```ts\n' + example + '\n```' : '(no spec yet)',
    '',
    '## Diff',
    '```diff\n' + diff + '\n```',
  ].join('\n')
}

export interface WriteCasesInput {
  root: string
  specs: string
  drafts: string
  catalog: Map<string, CaseRow>
  command: string[]
  base?: string
  head?: string
}

export function writeCases(i: WriteCasesInput): string {
  const range = `${i.base ?? 'origin/main'}...${i.head ?? 'HEAD'}`
  let diff = git(i.root, 'diff', range)
  if (diff.length > DIFF_LIMIT) diff = diff.slice(0, DIFF_LIMIT) + `\n... (truncated, ${diff.length - DIFF_LIMIT} more chars)`
  const files = git(i.root, 'diff', '--name-only', range).split('\n').filter(Boolean)
  const specs = existsSync(i.specs) ? readdirSync(i.specs).filter((f) => f.endsWith('.spec.ts')).sort() : []
  const example = specs.length ? readFileSync(join(i.specs, specs[0]), 'utf8') : ''
  const answer = ask(i.command, writeCasesPrompt(diff, touchedCases(files, i.catalog), example))
  mkdirSync(i.drafts, { recursive: true })
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace('T', '-').slice(0, 15)
  const out = join(i.drafts, `proposed_${stamp}.md`)
  writeFileSync(out, answer)
  return out
}

export function failures(out: string): TestDoc[] {
  const path = join(out, 'results.json')
  if (!existsSync(path)) throw new AIError(`no results.json in ${out}: run the specs first`)
  const doc = JSON.parse(readFileSync(path, 'utf8')) as ResultsDoc
  return doc.tests.filter((t) => t.status === 'failed' || t.status === 'flaky')
}

export function triagePrompt(fails: TestDoc[], bootTail: string): string {
  const parts = [
    'These end-to-end tests failed. Classify each one as exactly one of: product-bug, test-bug, flake, ' +
      'environment. Output a Markdown table with columns: case | class | reason (one line) | suggested fix ' +
      '(one line). Then nothing else.',
    '',
  ]
  for (const t of fails) {
    parts.push(`### ${t.case_id || t.title} (${t.status})`, '```', t.error.trim().slice(-3000), '```', '')
  }
  parts.push('### Last lines of the app logs (boot.log)', '```', bootTail, '```')
  return parts.join('\n')
}

function bootTails(out: string): string {
  const workers = existsSync(out) ? readdirSync(out).filter((d) => d.startsWith('worker-')).sort() : []
  const tails = workers
    .filter((w) => existsSync(join(out, w, 'boot.log')))
    .map((w) => `--- ${w}\n` + readFileSync(join(out, w, 'boot.log'), 'utf8').split('\n').slice(-BOOT_TAIL).join('\n'))
  return tails.join('\n') || '(none)'
}

export function triage(out: string, command: () => string[]): string {
  const fails = failures(out)
  const target = join(out, 'triage.md')
  if (!fails.length) {
    writeFileSync(target, '# Triage\n\nNo failures.\n')
    return target
  }
  writeFileSync(target, '# Triage\n\n' + ask(command(), triagePrompt(fails, bootTails(out))))
  return target
}
