import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { buildReport, writeStep } from '../aiReport.ts'
import { fixFailures } from '../fixer.ts'
import type { LLM, Msg } from '../llm.ts'
import type { Runner, SpecRun } from '../runSpecs.ts'
import { writeSpecs } from '../writer.ts'

const git = (cwd: string, ...a: string[]) => spawnSync('git', a, { cwd, encoding: 'utf8' })

/** A repo whose PR (base..HEAD) renames a nav label and adds a Refund button under app/. */
function repo() {
  const root = mkdtempSync(join(tmpdir(), 'e2e-ai-'))
  for (const d of ['app', 'e2e/specs', 'e2e/cases']) mkdirSync(join(root, d), { recursive: true })
  writeFileSync(join(root, 'app/nav.ts'), "export const label = 'Boxes'\n")
  writeFileSync(join(root, 'e2e/playwright.config.ts'), '')
  writeFileSync(join(root, 'e2e/cases/cases.csv'), 'id,title,priority\nNAV-001,The nav names Boxes,P1\n')
  writeFileSync(
    join(root, 'e2e/specs/nav.spec.ts'),
    "import { test, expect } from 'e2e-engine'\ntest('nav', { annotation: { type: 'case', description: 'NAV-001' } }, async ({ page }) => {\n  await expect(page.getByRole('button', { name: 'Boxes' })).toBeVisible()\n})\n",
  )
  git(root, 'init', '-q', '-b', 'main')
  git(root, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qam', 'base', '--allow-empty')
  git(root, 'add', '-A')
  git(root, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', 'base')
  git(root, 'tag', 'base')
  writeFileSync(join(root, 'app/nav.ts'), "export const label = 'Workers'\nexport const refund = 'Refund'\n")
  git(root, '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qam', 'pr')
  return root
}

/** Answers in order; records every conversation it was given. */
function fakeLLM(answers: string[]) {
  const seen: Msg[][] = []
  const llm = { calls: 0, ms: 0, model: 'fake', chat: async (_s: string, m: Msg[]) => (seen.push([...m]), answers.shift() ?? 'NONE') }
  return { llm: llm as unknown as LLM, seen }
}

const run = (results: boolean[]): { runner: Runner; files: string[][] } => {
  const files: string[][] = []
  const runner: Runner = (_c, f, out): SpecRun => {
    files.push(f)
    const ok = results.shift() ?? false
    return { ok, out, errors: [], tests: ok ? [] : [{ title: 'refund', status: 'failed', error: 'button Refund not found', artifacts: [] } as any] }
  }
  return { runner, files }
}

const SPEC = (body: string) =>
  "```ts file=refund.spec.ts\nimport { test, expect } from 'e2e-engine'\ntest('the order page offers Refund', { annotation: { type: 'case', description: 'REFUND-001' } }, async ({ page, goto }) => {\n  await goto('/orders/1')\n" +
  body +
  '\n})\n```'
const GOOD = SPEC("  await expect(page.getByRole('button', { name: 'Refund' })).toBeVisible()")
const SLEEPY = SPEC("  await page.waitForTimeout(1000)\n  await expect(page.getByRole('button', { name: 'Refund' })).toBeVisible()")

function writeInput(root: string, llm: LLM, runner: Runner, paths = ['app/']) {
  return {
    root,
    configPath: join(root, 'e2e/playwright.config.ts'),
    specsDir: join(root, 'e2e/specs'),
    casesDir: join(root, 'e2e/cases'),
    catalog: new Map([['NAV-001', { id: 'NAV-001', title: 'The nav names Boxes', priority: 'P1' }]]),
    llm,
    base: 'base',
    head: 'HEAD',
    paths,
    out: join(root, 'ai'),
    run: runner,
  }
}

describe('the AI writer', () => {
  it('a spec that breaks a rule is sent back unrun; one that fails is repaired from the run; the passing one is kept with its case', async () => {
    const root = repo()
    const { llm, seen } = fakeLLM([SLEEPY, GOOD, GOOD])
    const { runner, files } = run([false, true])
    const r = await writeSpecs(writeInput(root, llm, runner))
    expect(r.specs).toEqual([expect.objectContaining({ status: 'kept', tries: 3, reason: 'passed on try 3' })])
    expect(files).toHaveLength(2) // the sleepy draft was never run
    expect(seen[1].at(-1)!.content).toContain('sleeps (waitForTimeout)')
    expect(seen[2].at(-1)!.content).toContain('button Refund not found')
    expect(existsSync(join(root, 'e2e/specs/ai-refund.spec.ts'))).toBe(true)
    expect(r.newCases).toEqual(['REFUND-001'])
    expect(readFileSync(join(root, 'e2e/cases/ai.csv'), 'utf8')).toBe('id,title,priority\nREFUND-001,the order page offers Refund,P2\n')
    expect(seen[0][0].content).toContain("+export const refund = 'Refund'")
  })

  it('a spec that never passes is deleted and reported', async () => {
    const root = repo()
    const { llm } = fakeLLM([GOOD, GOOD, GOOD])
    const r = await writeSpecs(writeInput(root, llm, run([false, false, false]).runner))
    expect(r.specs[0]).toMatchObject({ status: 'dropped', tries: 3 })
    expect(existsSync(join(root, 'e2e/specs/ai-refund.spec.ts'))).toBe(false)
  })

  it('skips a PR outside its paths, and a NONE answer', async () => {
    const root = repo()
    expect(await writeSpecs(writeInput(root, fakeLLM([]).llm, run([]).runner, ['web/']))).toMatchObject({ skipped: 'no change under web/' })
    expect(await writeSpecs(writeInput(root, fakeLLM(['NONE']).llm, run([]).runner))).toMatchObject({ skipped: 'the model found nothing new to test' })
  })
})

function failedRun(root: string) {
  const out = join(root, 'run')
  mkdirSync(out, { recursive: true })
  const t = (title: string, status: string) => ({ title, case_id: 'NAV-001', file: 'specs/nav.spec.ts', status, error: `${title} failed`, artifacts: [], tags: [] })
  writeFileSync(join(out, 'results.json'), JSON.stringify({ v: 1, run: { counts: { failed: 1, passed: 3, flaky: 1 }, errors: [], status: 'failed' }, tests: [t('nav', 'failed'), t('slow', 'flaky')] }))
  return out
}

const fixInput = (root: string, llm: LLM, runner: Runner) => ({
  root,
  configPath: join(root, 'e2e/playwright.config.ts'),
  failedOut: failedRun(root),
  llm,
  base: 'base',
  head: 'HEAD',
  out: join(root, 'ai'),
  run: runner,
})

const REPAIR = (label: string) =>
  `VERDICT: stale\nREASON: the PR renamed Boxes to ${label}\n` +
  "```ts file=nav.spec.ts\nimport { test, expect } from 'e2e-engine'\ntest('nav', { annotation: { type: 'case', description: 'NAV-001' } }, async ({ page }) => {\n" +
  `  await expect(page.getByRole('button', { name: '${label}' })).toBeVisible()\n})\n\`\`\``

describe('the AI fixer', () => {
  it('repairs an out-of-date test the PR explains, re-runs it, and reports flaky without asking', async () => {
    const root = repo()
    const { llm, seen } = fakeLLM([REPAIR('Workers')])
    const r = await fixFailures(fixInput(root, llm, run([true]).runner))
    expect(r).toEqual([
      expect.objectContaining({ title: 'nav', outcome: 'stale', fixed: true }),
      expect.objectContaining({ title: 'slow', outcome: 'flaky', fixed: false }),
    ])
    expect(seen).toHaveLength(1)
    expect(readFileSync(join(root, 'e2e/specs/nav.spec.ts'), 'utf8')).toContain("name: 'Workers'")
  })

  it('never applies a repair that expects text the PR did not add', async () => {
    const root = repo()
    const r = await fixFailures(fixInput(root, fakeLLM([REPAIR('Machines')]).llm, run([true]).runner))
    expect(r[0]).toMatchObject({ outcome: 'unsure', fixed: false })
    expect(r[0].reason).toContain('"Machines"')
    expect(readFileSync(join(root, 'e2e/specs/nav.spec.ts'), 'utf8')).toContain("name: 'Boxes'")
  })

  it('puts the test back when the repair still fails, and keeps a bug a bug', async () => {
    const root = repo()
    const r = await fixFailures(fixInput(root, fakeLLM([REPAIR('Workers')]).llm, run([false]).runner))
    expect(r[0]).toMatchObject({ outcome: 'unsure', fixed: false })
    expect(readFileSync(join(root, 'e2e/specs/nav.spec.ts'), 'utf8')).toContain("name: 'Boxes'")
    const bug = await fixFailures(fixInput(repo(), fakeLLM(['VERDICT: bug\nREASON: the nav lost its button']).llm, run([]).runner))
    expect(bug[0]).toMatchObject({ outcome: 'bug', reason: 'the nav lost its button' })
  })
})

describe('the AI fixer and tests that share a file', () => {
  it('a test judged unsure before its file was repaired is re-run, not asked again', async () => {
    const root = repo()
    const { llm, seen } = fakeLLM(['VERDICT: stale\nREASON: renamed', REPAIR('Workers')])
    const { runner, files } = run([true, true, true])
    const input = fixInput(root, llm, runner) // writes run/results.json: replaced below
    const out = input.failedOut
    const t = (title: string) => ({ title, case_id: 'NAV-001', file: 'specs/nav.spec.ts', status: 'failed', error: 'x', artifacts: [], tags: [] })
    writeFileSync(join(out, 'results.json'), JSON.stringify({ v: 1, run: { counts: { failed: 3 }, errors: [] }, tests: [t('a'), t('b'), t('c')] }))
    const r = await fixFailures(input)
    expect(r.map((x) => [x.title, x.outcome, x.fixed])).toEqual([['a', 'stale', true], ['b', 'stale', true], ['c', 'stale', true]])
    expect(seen).toHaveLength(2) // c was only re-run
    expect(files).toHaveLength(3) // b's repair, c's re-run, a's recheck
  })
})

describe('the AI report', () => {
  it('is red while a failure is not a fixed stale test, green once all are, and says when the AI was down', () => {
    const dir = mkdtempSync(join(tmpdir(), 'e2e-ai-report-'))
    const root = repo()
    const runOut = failedRun(root)
    const fix = (outcome: string, fixed: boolean) => ({ title: 'nav', case_id: 'NAV-001', file: 'x', outcome, fixed, reason: 'r' })
    writeStep(join(dir, 'write.json'), { ok: false, error: 'the model server did not answer (fetch failed)' })
    writeStep(join(dir, 'fix.json'), { ok: true, result: [fix('bug', false)], model: { model: 'qwen', calls: 1, ms: 4000 } })
    const red = buildReport(dir, runOut)
    expect(red.report).toMatchObject({ red: true, fixed: { bug: 1 }, run: { failed: 1, passed: 3 } })
    expect(red.md).toContain('🐞 **nav** (NAV-001) — product bug: r')
    expect(red.md).toContain('AI unavailable')
    expect(red.md).toContain('qwen · 1 call(s) · 4 s')
    writeStep(join(dir, 'fix.json'), { ok: true, result: [fix('stale', true), fix('flaky', false)] })
    expect(buildReport(dir, runOut).report.red).toBe(false)
  })

  it('never carries raw HTML or a multi-line error into the comment', () => {
    const dir = mkdtempSync(join(tmpdir(), 'e2e-ai-report-'))
    writeStep(join(dir, 'write.json'), { ok: false, error: 'the model server did not answer (524: <!DOCTYPE html>\n<html><head><title>x</title></head></html>)' })
    writeStep(join(dir, 'fix.json'), { ok: false, error: `boom\n${'y'.repeat(2000)}` })
    const { md, report } = buildReport(dir)
    const line = md.split('\n').find((l) => l.startsWith('**AI unavailable:**'))!
    expect(line).not.toMatch(/<(!DOCTYPE|html|head|title)/i)
    expect(report.errors[1].length).toBeLessThanOrEqual(300)
    expect(report.errors[1]).toMatch(/^boom y+…$/)
  })

  it('with no fixer it is red exactly when the run failed', () => {
    const dir = mkdtempSync(join(tmpdir(), 'e2e-ai-report-'))
    expect(buildReport(dir, failedRun(repo())).report.red).toBe(true)
    expect(buildReport(dir).report.red).toBe(false)
  })
})
