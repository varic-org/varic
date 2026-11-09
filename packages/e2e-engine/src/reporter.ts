import { spawnSync } from 'node:child_process'
import { mkdirSync, renameSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, relative, resolve } from 'node:path'
import type { FullConfig, FullResult, Reporter, Suite, TestCase, TestError, TestResult } from '@playwright/test/reporter'
import { csvLine, loadCatalog, type CaseRow } from './cases.ts'
import type { E2EUse } from './config.ts'
import { EventSink } from './events.ts'
import { capError, redactDeep } from './secrets.ts'
import { summary } from './summary.ts'

/** The product contract, schema v1: events while the run goes (events.ts), then results.json
 * (written atomically, before the last event), results.csv and summary.md. */

export type Status = 'passed' | 'failed' | 'flaky' | 'skipped' | 'not_run'
export type AttemptStatus = 'passed' | 'failed' | 'timedOut' | 'interrupted' | 'skipped'

export interface TestDoc {
  test_id: string
  case_id: string
  title: string
  /** The spec file, relative to the config file's folder. */
  file: string
  tags: string[]
  status: Status
  retries: number
  duration_ms: number
  error: string
  artifacts: string[]
}

export interface Coverage {
  written: number
  covered: number
  missing: Record<string, string[]>
  /** Case ids a test names that no written case has. */
  unknown_cases: string[]
  /** Titles of tests with no `case` annotation. */
  untagged_tests: string[]
}

export interface ResultsDoc {
  v: 1
  run: {
    run_id: string
    project: string
    lane: string
    status: string
    started_at: string
    finished_at: string
    duration_ms: number
    counts: Record<Status, number>
    errors: string[]
  }
  tests: TestDoc[]
  coverage: Coverage
}

const ANSI = /\x1b\[[0-9;]*m/g
export const STATUSES: Status[] = ['passed', 'failed', 'flaky', 'skipped', 'not_run']
const ENGINE_VERSION: string = require('../package.json').version

export const caseId = (t: TestCase) => t.annotations.find((a) => a.type === 'case')?.description ?? ''
const title = (t: TestCase) => t.titlePath().filter(Boolean).slice(1).join(' › ')
const errorText = (errors: TestError[]) =>
  capError(errors.map((e) => (e.message ?? e.value ?? '').replace(ANSI, '')).join('\n'))

function finalStatus(t: TestCase): Status {
  if (!t.results.length) return 'not_run'
  const o = t.outcome()
  return o === 'expected' ? 'passed' : o === 'unexpected' ? 'failed' : o
}

/** No more attempts will follow this one. */
function isFinal(t: TestCase, r: TestResult): boolean {
  return r.status === t.expectedStatus || r.status === 'skipped' || r.status === 'interrupted' || r.retry >= t.retries
}

function git(root: string, ...args: string[]): string | null {
  const p = spawnSync('git', args, { cwd: root, encoding: 'utf8' })
  return p.status === 0 ? p.stdout.trim() : null
}

export function coverage(catalog: Map<string, CaseRow>, tests: TestDoc[]): Coverage {
  const have = new Set(tests.map((t) => t.case_id).filter(Boolean))
  const missing: Record<string, string[]> = {}
  let covered = 0
  for (const [id, row] of catalog) {
    if (have.has(id)) covered++
    else (missing[row.priority || '?'] ??= []).push(id)
  }
  for (const k of Object.keys(missing)) missing[k].sort()
  return {
    written: catalog.size,
    covered,
    missing,
    unknown_cases: [...have].filter((id) => !catalog.has(id)).sort(),
    untagged_tests: tests.filter((t) => !t.case_id).map((t) => t.title),
  }
}

function writeAtomic(path: string, text: string): void {
  writeFileSync(path + '.tmp', text)
  renameSync(path + '.tmp', path)
}

export default class E2EReporter implements Reporter {
  private out = ''
  private root = ''
  private suite?: Suite
  private sink?: EventSink
  private started = 0
  private errors: string[] = []

  constructor(
    private opts: E2EUse,
    private env: NodeJS.ProcessEnv = process.env,
  ) {}

  printsToStdio(): boolean {
    return false
  }

  private emit(event: Record<string, unknown>): void {
    this.sink!.emit({ ...event, run_id: this.opts.runId })
  }

  onBegin(config: FullConfig, suite: Suite): void {
    this.root = config.configFile ? dirname(config.configFile) : process.cwd()
    this.out = isAbsolute(this.opts.out) ? this.opts.out : resolve(this.root, this.opts.out)
    mkdirSync(this.out, { recursive: true })
    this.suite = suite
    this.sink = new EventSink(this.out, this.env)
    this.started = Date.now()
    this.emit({
      type: 'run.started',
      project: this.opts.name,
      lane: this.opts.lane,
      total: suite.allTests().length,
      git: { sha: git(this.root, 'rev-parse', 'HEAD'), branch: git(this.root, 'rev-parse', '--abbrev-ref', 'HEAD') },
      engine_version: ENGINE_VERSION,
      playwright_version: config.version,
      workers: config.workers,
      shard: config.shard,
      trigger: this.env.E2E_TRIGGER || 'manual',
    })
  }

  onError(error: TestError): void {
    this.errors.push(errorText([error]))
  }

  onTestBegin(test: TestCase, result: TestResult): void {
    this.emit({
      type: 'test.started',
      test_id: test.id,
      case_id: caseId(test),
      title: title(test),
      tags: test.tags,
      retry: result.retry,
      worker: result.workerIndex,
    })
  }

  onTestEnd(test: TestCase, result: TestResult): void {
    this.emit({
      type: 'test.finished',
      test_id: test.id,
      case_id: caseId(test),
      title: title(test),
      tags: test.tags,
      status: result.status as AttemptStatus,
      retry: result.retry,
      final: isFinal(test, result),
      duration_ms: result.duration,
      error: errorText(result.errors),
      artifacts: this.artifacts([result]),
    })
  }

  private artifacts(results: readonly TestResult[]): string[] {
    return results.flatMap((r) => r.attachments.flatMap((a) => (a.path ? [relative(this.out, a.path)] : [])))
  }

  private testDoc(t: TestCase): TestDoc {
    const status = finalStatus(t)
    const failed = [...t.results].reverse().find((r) => r.status !== 'passed' && r.status !== 'skipped')
    return {
      test_id: t.id,
      case_id: caseId(t),
      title: title(t),
      file: t.location?.file ? relative(this.root, t.location.file) : '',
      tags: t.tags,
      status,
      retries: Math.max(0, t.results.length - 1),
      duration_ms: t.results.reduce((s, r) => s + r.duration, 0),
      error: failed && (status === 'failed' || status === 'flaky') ? errorText(failed.errors) : '',
      artifacts: this.artifacts(t.results),
    }
  }

  async onEnd(result: FullResult): Promise<void> {
    if (!this.sink) return
    const tests = (this.suite?.allTests() ?? []).map((t) => this.testDoc(t))
    const counts = Object.fromEntries(STATUSES.map((s) => [s, tests.filter((t) => t.status === s).length])) as Record<Status, number>
    const duration_ms = Date.now() - this.started
    let catalog = new Map<string, CaseRow>()
    try {
      catalog = loadCatalog(this.opts.cases, this.root)
    } catch (e) {
      this.errors.push((e as Error).message)
    }
    const doc: ResultsDoc = redactDeep(
      {
        v: 1,
        run: {
          run_id: this.opts.runId,
          project: this.opts.name,
          lane: this.opts.lane,
          status: result.status,
          started_at: new Date(this.started).toISOString(),
          finished_at: new Date().toISOString(),
          duration_ms,
          counts,
          errors: this.errors,
        },
        tests,
        coverage: coverage(catalog, tests),
      },
      this.env,
    )
    writeAtomic(join(this.out, 'results.json'), JSON.stringify(doc, null, 1))
    const cols = ['test_id', 'case_id', 'title', 'priority', 'tags', 'status', 'retries', 'duration_ms', 'error']
    const rows = doc.tests.map((t) =>
      csvLine([t.test_id, t.case_id, t.title, catalog.get(t.case_id)?.priority ?? '', t.tags.join(' '), t.status,
        t.retries, t.duration_ms, t.error.split('\n')[0].slice(0, 300)]),
    )
    writeAtomic(join(this.out, 'results.csv'), [cols.join(','), ...rows].join('\n') + '\n')
    writeAtomic(join(this.out, 'summary.md'), summary(doc))
    this.emit({ type: 'run.finished', status: result.status, counts, errors: doc.run.errors, duration_ms })
    await this.sink.drain(30_000)
    const line = STATUSES.map((s) => `${counts[s]} ${s}`).join(', ')
    process.stdout.write(`e2e: ${result.status}: ${line} -> ${join(this.out, 'summary.md')}\n`)
  }
}
