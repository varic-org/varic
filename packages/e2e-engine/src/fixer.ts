import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { expectCount, extractFiles, extractVerdict, inventedText, specProblems, type Verdict } from './aiGuard.ts'
import type { LLM } from './llm.ts'
import type { ResultsDoc, TestDoc } from './reporter.ts'
import { failureSnapshot, failureText, type Runner, runSpecs } from './runSpecs.ts'
import { prDiff } from './writer.ts'

/** The AI fixer: after a red run, sort each failure. A test the PR made out of date (it changed
 * that screen on purpose) is repaired and re-run; anything else stays red as a product bug. A
 * repair is kept only if it keeps every check, expects no text the PR did not add, breaks no
 * rule and passes a real run; when in doubt the answer is "bug". */

export interface FixInput {
  root: string
  configPath: string
  /** The red run's out folder (its results.json). */
  failedOut: string
  llm: LLM
  base: string
  head: string
  /** Only the diff under these path prefixes is shown (the project's ai.paths). */
  paths?: string[]
  out: string
  run?: Runner
}

export type Outcome = Verdict | 'flaky'

export interface FixedTest {
  title: string
  case_id: string
  file: string
  outcome: Outcome
  fixed: boolean
  reason: string
}

export const FIX_SYSTEM = [
  'You judge why an end-to-end test failed on a pull request.',
  'Answer with `VERDICT: stale` when the PR changed this behaviour or wording ON PURPOSE (the diff shows it) and only the test is out of date;',
  '`VERDICT: bug` when the app no longer does what the test checks and the diff does not show that as intended;',
  '`VERDICT: unsure` otherwise. Then `REASON: <one plain sentence a product person understands>`.',
  'For stale only, also return the whole corrected spec as one ```ts file=<name> block: change what the PR changed,',
  'keep every expect, select by role/label/text only, no waitForTimeout, no try/catch, no .skip.',
].join('\n')

export function fixPrompt(t: TestDoc, spec: string, diff: string, snapshot: string): string {
  return [
    `## Failed test: ${t.title}  (file ${t.file})`,
    '```\n' + t.error.slice(-3000) + '\n```',
    '## The page when it failed',
    snapshot,
    '## The spec',
    '```ts\n' + spec + '\n```',
    '## The pull request diff',
    '```diff\n' + diff + '\n```',
  ].join('\n')
}

function results(out: string): TestDoc[] {
  const path = join(out, 'results.json')
  if (!existsSync(path)) throw new Error(`no results.json in ${out}: run the specs first`)
  return (JSON.parse(readFileSync(path, 'utf8')) as ResultsDoc).tests
}

/** Why a repair may not be kept, or '' when it may. */
export function repairProblem(oldBody: string, newBody: string, diff: string): string {
  const fresh = specProblems(newBody).filter((p) => !specProblems(oldBody).includes(p))
  if (fresh.length) return `the repair breaks the rules: ${fresh.join('; ')}`
  if (expectCount(newBody) < expectCount(oldBody)) return 'the repair drops checks'
  const invented = inventedText(oldBody, newBody, diff)
  if (invented.length) return `the repair expects text the PR does not add: ${invented.slice(0, 3).map((s) => JSON.stringify(s)).join(', ')}`
  return ''
}

export async function fixFailures(i: FixInput): Promise<FixedTest[]> {
  const cfgDir = dirname(i.configPath)
  const failed = results(i.failedOut).filter((t) => t.status === 'failed' || t.status === 'flaky')
  if (!failed.length) return []
  const { diff } = prDiff(i.root, i.base, i.head, i.paths)
  const run = i.run ?? runSpecs
  const out: FixedTest[] = []
  const repairedFiles = new Set<string>()
  for (const [n, t] of failed.entries()) {
    const base = { title: t.title, case_id: t.case_id, file: t.file }
    if (t.status === 'flaky') {
      out.push({ ...base, outcome: 'flaky', fixed: false, reason: `failed, then passed on retry: ${t.error.split('\n')[0]}` })
      continue
    }
    const path = resolve(cfgDir, t.file)
    if (!t.file || !existsSync(path)) {
      out.push({ ...base, outcome: 'unsure', fixed: false, reason: 'the spec file was not found' })
      continue
    }
    // An earlier repair rewrote this file (tests in one spec often share the changed line):
    // a re-run, not a new question, says whether this test is fixed too.
    if (repairedFiles.has(path) && run(i.configPath, [path], join(i.out, `fix-${n}`)).ok) {
      out.push({ ...base, outcome: 'stale', fixed: true, reason: 'fixed by the repair of another test in the same file' })
      continue
    }
    const spec = readFileSync(path, 'utf8')
    const answer = await i.llm.chat(FIX_SYSTEM, [{ role: 'user', content: fixPrompt(t, spec, diff, failureSnapshot(i.failedOut, t)) }])
    const { verdict, reason } = extractVerdict(answer)
    if (verdict !== 'stale') {
      out.push({ ...base, outcome: verdict, fixed: false, reason })
      continue
    }
    const repaired = extractFiles(answer)[0]?.body
    const problem = repaired ? repairProblem(spec, repaired, diff) : 'the model sent no corrected spec'
    if (problem) {
      out.push({ ...base, outcome: 'unsure', fixed: false, reason: `${reason} — not applied: ${problem}` })
      continue
    }
    writeFileSync(path, repaired!)
    const r = run(i.configPath, [path], join(i.out, `fix-${n}`))
    if (r.ok) {
      repairedFiles.add(path)
      out.push({ ...base, outcome: 'stale', fixed: true, reason })
    } else {
      writeFileSync(path, spec)
      out.push({ ...base, outcome: 'unsure', fixed: false, reason: `${reason} — the repaired test still failed: ${failureText(r).split('\n').find((l) => l.trim() && !l.startsWith('#')) ?? ''}` })
    }
  }
  // An unsure test judged before its file was repaired gets the same re-run.
  for (const [n, x] of out.entries()) {
    const path = resolve(cfgDir, x.file)
    if (x.outcome === 'unsure' && repairedFiles.has(path) && run(i.configPath, [path], join(i.out, `fix-recheck-${n}`)).ok) {
      out[n] = { ...x, outcome: 'stale', fixed: true, reason: `${x.reason.split(' — ')[0]} — fixed by the repair of another test in the same file` }
    }
  }
  return out
}
