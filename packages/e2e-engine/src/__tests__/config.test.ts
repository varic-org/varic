import { mkdtempSync, readFileSync, existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { argvLane, defineE2EConfig, laneModel, LaneError, resolveLane } from '../config.ts'
import { runPrepare } from '../prepare.ts'

const REAL = { E2E_REAL_BASE_URL: 'https://m.example/v1', E2E_REAL_API_KEY: 'k', E2E_REAL_MODEL: 'big' }

describe('config', () => {
  it('defaults to the fake lane with the fake model', () => {
    expect(resolveLane({ name: 'x' }, {})).toBe('fake')
    expect(laneModel('fake', 'http://127.0.0.1:1/v1', {})).toEqual({ url: 'http://127.0.0.1:1/v1', key: 'fake-key', name: 'fake-model' })
  })

  it('refuses the real lane while a required variable is unset', () => {
    expect(() => resolveLane({ name: 'x' }, { E2E_LANE: 'real', E2E_REAL_BASE_URL: 'u' })).toThrow(LaneError)
    expect(() => resolveLane({ name: 'x' }, { E2E_LANE: 'real' })).toThrow(/E2E_REAL_BASE_URL, E2E_REAL_API_KEY, E2E_REAL_MODEL/)
    expect(() => resolveLane({ name: 'x', lanes: { real: { requires: ['ONLY_THIS'] } } }, { E2E_LANE: 'real' })).toThrow(/ONLY_THIS/)
    expect(() => resolveLane({ name: 'x' }, { E2E_LANE: 'other' })).toThrow(LaneError)
  })

  it('picks the lane from --project, E2E_LANE being an alias', () => {
    expect(argvLane(['node', 'pw', 'test', '--project', 'real'])).toBe('real')
    expect(argvLane(['node', 'pw', 'test', '--project=fake'])).toBe('fake')
    expect(argvLane(['node', 'pw', 'test'])).toBeUndefined()
    expect(() => defineE2EConfig({ name: 'x' }, {}, ['test', '--project=real'])).toThrow(/real lane needs/)
    const env: NodeJS.ProcessEnv = { ...REAL }
    const cfg = defineE2EConfig({ name: 'x' }, env, ['test', '--project=real'])
    expect(env.E2E_LANE).toBe('real') // the workers, which see no --project, agree
    expect(cfg.projects).toEqual([{ name: 'real', grep: /@real/ }])
    expect(defineE2EConfig({ name: 'x' }, { ...REAL, E2E_LANE: 'real' }, []).projects![0].name).toBe('real')
  })

  it('has only the chosen lane as a project, so a bare run never reaches the real lane', () => {
    const cfg = defineE2EConfig({ name: 'x' }, { ...REAL }, ['test', '--grep', '@smoke'])
    expect(cfg.projects).toEqual([{ name: 'fake', grep: undefined }])
    expect(laneModel('real', 'unused', REAL)).toEqual({ url: 'https://m.example/v1', key: 'k', name: 'big' })
  })

  it('builds the Playwright config: one run id, out folder, reporters, defaults', () => {
    const env: NodeJS.ProcessEnv = {}
    const cfg = defineE2EConfig({ name: 'x', retries: 1 }, env, [])
    expect(env.E2E_RUN_ID).toMatch(/^\d{8}-\d{6}-[0-9a-f]{4}$/)
    expect(defineE2EConfig({ name: 'x' }, env, []).outputDir).toBe(cfg.outputDir)
    expect(cfg).toMatchObject({ testDir: './specs', retries: 1, workers: 2, timeout: 120_000, forbidOnly: false, globalSetup: undefined })
    expect(cfg.outputDir).toBe(`.out/${env.E2E_RUN_ID}/artifacts`)
    const reporters = cfg.reporter as any[]
    expect(reporters[1]).toEqual(['html', { open: 'never', outputFolder: `.out/${env.E2E_RUN_ID}/html` }])
    expect(reporters[2][1]).toMatchObject({ name: 'x', lane: 'fake', runId: env.E2E_RUN_ID })
    expect((cfg.use as any).trace).toBe('retain-on-failure')
    expect(defineE2EConfig({ name: 'x' }, { CI: '1', E2E_WORKERS: '4', E2E_OUT: '/tmp/o' }, [])).toMatchObject({
      retries: 2,
      workers: 4,
      forbidOnly: true,
      outputDir: '/tmp/o/artifacts',
    })
  })

  it('runs prepare once into the out folder and exports its env, unless already set', () => {
    const root = mkdtempSync(join(tmpdir(), 'e2e-prep-'))
    const prepare = { command: ['node', '-e', 'require("fs").writeFileSync(process.argv[1], "built")', '{out}/dist.txt'], env: { E2E_DIST: '{out}/dist.txt' } }
    const cfg = defineE2EConfig({ name: 'x', prepare }, { E2E_OUT: join(root, 'o') }, [])
    expect(cfg.globalSetup).toMatch(/prepare\.ts$/)
    require('node:fs').mkdirSync(join(root, 'o'))
    const env: NodeJS.ProcessEnv = { PATH: process.env.PATH }
    const e2e = { name: 'x', prepare, lane: 'fake' as const, runId: 'r', out: 'o' }
    expect(runPrepare(e2e, root, env)).toBe(true)
    expect(env.E2E_DIST).toBe(join(root, 'o', 'dist.txt'))
    expect(readFileSync(env.E2E_DIST!, 'utf8')).toBe('built')
    expect(runPrepare({ ...e2e, out: 'other' }, root, env)).toBe(false)
    expect(existsSync(join(root, 'other'))).toBe(false)
    expect(() => runPrepare({ ...e2e, prepare: { command: ['node', '-e', 'process.exit(3)'] } }, root, { PATH: process.env.PATH })).toThrow(/exit 3/)
  })
})
