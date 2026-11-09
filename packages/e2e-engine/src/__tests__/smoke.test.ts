import { spawnSync } from 'node:child_process'
import { existsSync, mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const SITE = join(__dirname, 'site')
const alive = (pid: number) => {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}

function run(extraEnv: Record<string, string> = {}, args: string[] = []) {
  const out = mkdtempSync(join(tmpdir(), 'e2e-smoke-'))
  const env = { ...process.env, E2E_OUT: out, E2E_RUN_ID: '', E2E_LANE: '', CI: '', ...extraEnv }
  const p = spawnSync('npx', ['playwright', 'test', '-c', join(SITE, 'playwright.config.ts'), ...args], { cwd: SITE, env, encoding: 'utf8' })
  const doc = existsSync(join(out, 'results.json')) ? JSON.parse(readFileSync(join(out, 'results.json'), 'utf8')) : null
  const events = readFileSync(join(out, 'events.jsonl'), 'utf8').trim().split('\n').map((l) => JSON.parse(l))
  return { out, p, doc, events, log: p.stdout + p.stderr }
}

describe('a real run through npx playwright test', () => {
  it('boots the site per worker, runs the specs and writes the v1 documents', () => {
    const { out, p, doc, events, log } = run()
    expect(p.status, log).toBe(0)
    expect(doc.run).toMatchObject({ status: 'passed', errors: [], counts: { passed: 2, failed: 0, flaky: 0, skipped: 0, not_run: 0 } })
    expect(doc.tests.map((t: any) => t.case_id).sort()).toEqual(['SITE-001', 'SITE-002'])
    expect(doc.coverage).toMatchObject({ written: 3, covered: 2, missing: { P1: ['SITE-003'] } })
    expect(events[0]).toMatchObject({ type: 'run.started', project: 'site', lane: 'fake', total: 2, playwright_version: '1.64.0', trigger: 'manual' })
    expect(events[0].git.sha).toMatch(/^[0-9a-f]{40}$/)
    expect(events.at(-1)).toMatchObject({ type: 'run.finished', status: 'passed' })
    const state = JSON.parse(readFileSync(join(out, 'worker-0', 'state.json'), 'utf8'))
    expect(alive(state.pid)).toBe(false)
  }, 120_000)

  it('the real lane is its own project: refused without its variables, @real only with them', () => {
    const refused = spawnSync('npx', ['playwright', 'test', '-c', join(SITE, 'playwright.config.ts'), '--project=real'], {
      cwd: SITE,
      env: { ...process.env, E2E_LANE: '', E2E_REAL_BASE_URL: '' },
      encoding: 'utf8',
    })
    expect(refused.status).not.toBe(0)
    expect(refused.stdout + refused.stderr).toContain('real lane needs E2E_REAL_BASE_URL')
    const real = { E2E_REAL_BASE_URL: 'http://127.0.0.1:9/v1', E2E_REAL_API_KEY: 'sk-real-0000', E2E_REAL_MODEL: 'm' }
    const { p, doc, log } = run(real, ['--project=real', '--grep', 'greets|model'])
    expect(p.status, log).toBe(0)
    expect(doc.run.lane).toBe('real')
    expect(doc.tests.map((t: any) => t.case_id)).toEqual(['SITE-001'])
  }, 120_000)

  it('a boot that cannot start fails the next worker at once with the first error', () => {
    const { out, p, doc, log } = run({ SITE_BOOT_FAIL: '1' })
    expect(p.status).toBe(1)
    expect(readFileSync(join(out, 'boot-error.txt'), 'utf8')).toContain('cannot boot: port taken')
    expect(existsSync(join(out, 'worker-1', 'boot.log'))).toBe(false)
    expect(log).toContain('an earlier worker could not boot the app')
    expect(doc.run.status).toBe('failed')
  }, 120_000)

  it('an app that exits after ready fails the next test with "app exited"', () => {
    const { doc, log } = run({ SITE_DIE_AFTER_FIRST: '1' })
    expect(doc.tests[0].status, log).toBe('passed')
    expect(doc.tests[1].status).toBe('failed')
    expect(doc.tests[1].error).toMatch(/app exited \(5\)/)
  }, 120_000)
})
