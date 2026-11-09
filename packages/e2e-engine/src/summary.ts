import type { ResultsDoc } from './reporter.ts'

const gist = (error: string) => error.split('\n').find((l) => l.trim())?.trim() ?? ''

/** summary.md: counts, one line per failure, written cases with no test by priority. */
export function summary(doc: ResultsDoc): string {
  const { run, tests, coverage } = doc
  const counts = Object.entries(run.counts)
    .filter(([, n]) => n)
    .map(([s, n]) => `${n} ${s}`)
    .join(', ')
  const lines = [
    `# e2e: ${run.project} (${run.lane} lane): ${run.status}`,
    '',
    `Run ${run.run_id}, started ${run.started_at}, ${Math.round(run.duration_ms / 1000)}s. ${tests.length} test(s): ${counts || 'none'}.`,
    '',
  ]
  const bad = tests.filter((t) => t.status === 'failed' || t.status === 'flaky')
  if (bad.length) {
    lines.push('## Failures', '')
    for (const t of bad) lines.push(`- **${t.case_id || t.title}** ${t.status}: ${gist(t.error).slice(0, 200)}`)
    lines.push('')
  }
  if (run.errors.length) {
    lines.push('## Errors outside tests', '')
    for (const e of run.errors) lines.push(`- ${gist(e).slice(0, 300)}`)
    lines.push('')
  }
  lines.push('## Coverage', '', `${coverage.covered} of ${coverage.written} written cases have a test in this run.`, '')
  for (const prio of Object.keys(coverage.missing).sort()) {
    const ids = coverage.missing[prio]
    const more = ids.length > 20 ? `, … (+${ids.length - 20})` : ''
    lines.push(`- ${prio}: ${ids.length} with no test — ${ids.slice(0, 20).join(', ')}${more}`)
  }
  if (coverage.unknown_cases.length) lines.push(`- not in the written cases: ${coverage.unknown_cases.join(', ')}`)
  if (coverage.untagged_tests.length) lines.push(`- ${coverage.untagged_tests.length} test(s) name no case: ${coverage.untagged_tests.slice(0, 10).join('; ')}`)
  return lines.join('\n').trimEnd() + '\n'
}
