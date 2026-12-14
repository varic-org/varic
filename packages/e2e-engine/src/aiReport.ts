import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import type { FixedTest } from './fixer.ts'
import { plainText } from './llm.ts'
import type { ResultsDoc } from './reporter.ts'
import type { WriteReport } from './writer.ts'

/** One AI-testing report per PR: what the writer added, how the run went, how the fixer sorted
 * each failure, and what it cost. `ai-report.md` is the PR comment; `ai-report.json` the numbers
 * the owner judges the trial by. A run stays red while any failure is not a fixed stale test. */

export const MARKER = '<!-- e2e-ai-report -->'

export interface ModelUse {
  model: string
  calls: number
  ms: number
}

export interface StepFile<T> {
  ok: boolean
  error?: string
  model?: ModelUse
  result?: T
}

export interface AIReport {
  v: 1
  red: boolean
  written: { kept: number; dropped: number; skipped?: string; newCases: string[] }
  run?: { status: string; passed: number; failed: number; flaky: number }
  fixed: { stale: number; bug: number; unsure: number; flaky: number }
  model: ModelUse[]
  errors: string[]
}

const read = <T>(path: string): T | undefined => (existsSync(path) ? (JSON.parse(readFileSync(path, 'utf8')) as T) : undefined)

export function writeStep<T>(path: string, step: StepFile<T>): void {
  writeFileSync(path, JSON.stringify(step, null, 2) + '\n')
}

export function buildReport(dir: string, runOut?: string): { report: AIReport; md: string } {
  const w = read<StepFile<WriteReport>>(join(dir, 'write.json'))
  const f = read<StepFile<FixedTest[]>>(join(dir, 'fix.json'))
  const results = runOut ? read<ResultsDoc>(join(runOut, 'results.json')) : undefined
  const specs = w?.result?.specs ?? []
  const fixes = f?.result ?? []
  const count = (o: string) => fixes.filter((x) => x.outcome === o).length
  const runFailed = results ? results.run.counts.failed + (results.run.errors.length ? 1 : 0) : 0
  const unresolved = fixes.length ? fixes.some((x) => !(x.outcome === 'stale' && x.fixed) && x.outcome !== 'flaky') : runFailed > 0
  const report: AIReport = {
    v: 1,
    red: unresolved || (!results && !!runOut),
    written: {
      kept: specs.filter((s) => s.status === 'kept').length,
      dropped: specs.filter((s) => s.status === 'dropped').length,
      skipped: w?.result?.skipped,
      newCases: w?.result?.newCases ?? [],
    },
    run: results && {
      status: results.run.status,
      passed: results.run.counts.passed,
      failed: results.run.counts.failed,
      flaky: results.run.counts.flaky,
    },
    fixed: { stale: fixes.filter((x) => x.outcome === 'stale' && x.fixed).length, bug: count('bug'), unsure: count('unsure'), flaky: count('flaky') },
    model: [w?.model, f?.model].filter((m): m is ModelUse => !!m),
    errors: [w?.error, f?.error].filter((e): e is string => !!e).map((e) => plainText(e, 300)),
  }
  const lines = [MARKER, `## ${report.red ? '❌' : '✅'} AI testing`, '']
  if (report.written.skipped) lines.push(`**Writer:** skipped — ${report.written.skipped}.`)
  else if (w) lines.push(`**Writer:** ${report.written.kept} new test file(s) kept, ${report.written.dropped} dropped.`)
  for (const s of specs) lines.push(`- ${s.status === 'kept' ? '✅' : '➖'} \`${basename(s.file)}\` — ${s.reason}`)
  if (report.written.newCases.length) lines.push(`- New written cases: ${report.written.newCases.join(', ')}`)
  if (report.run) {
    lines.push('', `**e2e run:** ${report.run.passed} passed, ${report.run.failed} failed, ${report.run.flaky} flaky.`)
  } else if (runOut) lines.push('', '**e2e run:** no results — the run did not finish.')
  if (fixes.length) {
    lines.push('', '**Fixer:**')
    const icon = { stale: '🔧', bug: '🐞', unsure: '❓', flaky: '〰️' } as const
    for (const x of fixes) {
      const what = x.outcome === 'stale' ? (x.fixed ? 'out-of-date test, fixed' : 'out-of-date test, not fixed') : x.outcome === 'bug' ? 'product bug' : x.outcome
      lines.push(`- ${icon[x.outcome]} **${x.title}** (${x.case_id || x.file}) — ${what}: ${x.reason}`)
    }
  }
  if (report.errors.length) lines.push('', `**AI unavailable:** ${report.errors.join('; ')}`)
  const use = report.model.map((m) => `${m.model} · ${m.calls} call(s) · ${Math.round(m.ms / 1000)} s`).join('; ')
  if (use) lines.push('', `<sub>Model: ${use}</sub>`)
  return { report, md: lines.join('\n') + '\n' }
}
