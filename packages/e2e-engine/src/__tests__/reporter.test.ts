import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import E2EReporter from '../reporter.ts'

type Outcome = 'expected' | 'unexpected' | 'flaky' | 'skipped'

function fakeTest(id: string, caseId: string, outcome: Outcome, statuses: string[], retries = 1) {
  const results = statuses.map((status, retry) => ({
    status,
    retry,
    duration: 100,
    workerIndex: 0,
    errors: status === 'passed' || status === 'skipped' ? [] : [{ message: '\x1b[31mexpected visible\x1b[39m\n  at spec.ts:3' }],
    attachments: status === 'failed' ? [{ name: 'trace', path: '/OUT/artifacts/t/trace.zip' }] : [],
  }))
  return {
    id,
    tags: ['@p0'],
    retries,
    expectedStatus: 'passed',
    annotations: caseId ? [{ type: 'case', description: caseId }] : [],
    titlePath: () => ['', '', 'a.spec.ts', `title ${id}`],
    outcome: () => outcome,
    results,
  }
}

type T = ReturnType<typeof fakeTest>
const CASES = 'id,title,priority,status\nC-1,one,P0,\nC-2,two,P0,\nC-3,three,P1,\nC-4,old,P0,retired\n'

async function run(out: string, tests: T[], opts: { env?: NodeJS.ProcessEnv; status?: string; errors?: string[] } = {}) {
  writeFileSync(join(out, 'cases.csv'), CASES)
  const rep = new E2EReporter({ name: 'demo', lane: 'fake', runId: 'r1', out, cases: './cases.csv' }, opts.env ?? {})
  const suite = { allTests: () => tests }
  rep.onBegin({ configFile: join(out, 'playwright.config.ts'), version: '1.64.0', workers: 2, shard: null } as any, suite as any)
  for (const message of opts.errors ?? []) rep.onError({ message } as any)
  for (const t of tests) {
    for (const r of t.results) {
      rep.onTestBegin(t as any, r as any)
      rep.onTestEnd(t as any, r as any)
    }
  }
  await rep.onEnd({ status: opts.status ?? 'failed' } as any)
}

const fresh = () => mkdtempSync(join(tmpdir(), 'e2e-rep-'))
const events = (out: string) => readFileSync(join(out, 'events.jsonl'), 'utf8').trim().split('\n').map((l) => JSON.parse(l))
const results = (out: string) => JSON.parse(readFileSync(join(out, 'results.json'), 'utf8'))

describe('reporter events', () => {
  it('writes the v1 stream in order with seq, event_id and run facts', async () => {
    const out = fresh()
    await run(out, [fakeTest('t1', 'C-1', 'expected', ['passed']), fakeTest('t2', 'C-2', 'flaky', ['timedOut', 'passed'])], {
      env: { E2E_TRIGGER: 'schedule' },
      status: 'passed',
    })
    const ev = events(out)
    expect(ev.map((e) => e.type)).toEqual([
      'run.started', 'test.started', 'test.finished', 'test.started', 'test.finished', 'test.started', 'test.finished', 'run.finished',
    ])
    expect(ev.map((e) => e.seq)).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
    expect(new Set(ev.map((e) => e.event_id)).size).toBe(8)
    expect(ev.every((e) => e.v === 1 && e.at && e.run_id === 'r1')).toBe(true)
    expect(ev[0]).toMatchObject({
      project: 'demo', lane: 'fake', total: 2, engine_version: '0.0.0', playwright_version: '1.64.0', workers: 2, shard: null, trigger: 'schedule',
    })
    expect(ev[0].git).toEqual({ sha: null, branch: null }) // not a git repo
    expect(ev[1]).toMatchObject({ test_id: 't1', case_id: 'C-1', title: 'title t1', tags: ['@p0'], retry: 0, worker: 0 })
    expect(ev[4]).toMatchObject({ test_id: 't2', status: 'timedOut', retry: 0, final: false, title: 'title t2', error: 'expected visible\n  at spec.ts:3' })
    expect(ev[6]).toMatchObject({ status: 'passed', retry: 1, final: true })
    expect(ev[7]).toMatchObject({ status: 'passed', errors: [], counts: { passed: 1, failed: 0, flaky: 1, skipped: 0, not_run: 0 } })
  })

  it('writes results.json before the last event', async () => {
    const out = fresh()
    const rep = new E2EReporter({ name: 'demo', lane: 'fake', runId: 'r1', out }, {})
    rep.onBegin({ configFile: join(out, 'x.ts'), version: '1', workers: 1, shard: null } as any, { allTests: () => [] } as any)
    const sink = (rep as any).sink
    const emit = sink.emit.bind(sink)
    let sawResults = false
    sink.emit = (e: any) => {
      if (e.type === 'run.finished') sawResults = existsSync(join(out, 'results.json'))
      return emit(e)
    }
    await rep.onEnd({ status: 'passed' } as any)
    expect(sawResults).toBe(true)
    expect(existsSync(join(out, 'results.json.tmp'))).toBe(false)
  })

  it('does nothing in onEnd when onBegin never ran', async () => {
    const out = fresh()
    await new E2EReporter({ name: 'demo', lane: 'fake', runId: 'r1', out }, {}).onEnd({ status: 'failed' } as any)
    expect(existsSync(join(out, 'results.json'))).toBe(false)
  })
})

describe('reporter results', () => {
  it('writes results.json, results.csv and summary.md with coverage', async () => {
    const out = fresh()
    await run(out, [
      fakeTest('t1', 'C-1', 'unexpected', ['failed', 'failed']),
      fakeTest('t2', '', 'skipped', ['skipped']),
      fakeTest('t3', 'NOPE-9', 'expected', ['passed']),
    ])
    const doc = results(out)
    expect(doc.v).toBe(1)
    expect(doc.run).toMatchObject({ run_id: 'r1', status: 'failed', errors: [], counts: { passed: 1, failed: 1, flaky: 0, skipped: 1, not_run: 0 } })
    expect(doc.tests[0]).toMatchObject({ test_id: 't1', case_id: 'C-1', status: 'failed', retries: 1, duration_ms: 200 })
    expect(doc.tests[0].error).toContain('expected visible')
    expect(doc.tests[0].artifacts).toHaveLength(2)
    expect(doc.coverage).toEqual({
      written: 3, covered: 1, missing: { P0: ['C-2'], P1: ['C-3'] }, unknown_cases: ['NOPE-9'], untagged_tests: ['title t2'],
    })
    const csv = readFileSync(join(out, 'results.csv'), 'utf8').trim().split('\n')
    expect(csv).toHaveLength(4)
    expect(csv[1]).toContain('t1,C-1,title t1,P0,@p0,failed,1,200,expected visible')
    const md = readFileSync(join(out, 'summary.md'), 'utf8')
    expect(md).toContain('(fake lane): failed')
    expect(md).toContain('- **C-1** failed: expected visible')
    expect(md).toContain('- P0: 1 with no test — C-2')
    expect(md).toContain('not in the written cases: NOPE-9')
    expect(md).toContain('1 test(s) name no case: title t2')
    expect(md).not.toContain('C-4')
  })

  it('marks tests an interrupted run never reached not_run, and keeps errors outside tests', async () => {
    const out = fresh()
    await run(out, [fakeTest('t1', 'C-1', 'expected', ['passed']), fakeTest('t2', 'C-2', 'skipped', [])], {
      status: 'interrupted',
      errors: ['Error: worker teardown: app exited'],
    })
    const doc = results(out)
    expect(doc.run.status).toBe('interrupted')
    expect(doc.run.errors).toEqual(['Error: worker teardown: app exited'])
    expect(doc.tests[1].status).toBe('not_run')
    expect(doc.run.counts).toMatchObject({ passed: 1, skipped: 0, not_run: 1 })
    expect(events(out).at(-1)).toMatchObject({ type: 'run.finished', status: 'interrupted', errors: ['Error: worker teardown: app exited'] })
    expect(readFileSync(join(out, 'summary.md'), 'utf8')).toContain('## Errors outside tests')
  })

  it('redacts credential values everywhere and caps error text at 4 kB', async () => {
    const out = fresh()
    const secret = 'sk-live-abcdef123456'
    const t = fakeTest('t1', 'C-1', 'unexpected', ['failed'], 0)
    t.results[0].errors = [{ message: `401 with key ${secret}\n` + 'x'.repeat(10_000) }]
    await run(out, [t], { env: { MY_API_KEY: secret, HOME: '/home/u' }, errors: [`boot said ${secret}`] })
    for (const f of ['events.jsonl', 'results.json', 'results.csv', 'summary.md']) {
      const text = readFileSync(join(out, f), 'utf8')
      expect(text, f).not.toContain(secret)
    }
    const doc = results(out)
    expect(doc.tests[0].error).toContain('401 with key «redacted»')
    expect(doc.tests[0].error.length).toBeLessThan(4200)
    expect(doc.run.errors[0]).toBe('boot said «redacted»')
  })
})
