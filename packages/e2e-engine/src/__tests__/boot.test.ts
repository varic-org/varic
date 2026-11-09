import { spawn } from 'node:child_process'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { describe, expect, it } from 'vitest'
import { Boot, BootError } from '../boot.ts'
import { bootEnv } from '../fixtures.ts'

const alive = (pid: number) => {
  try {
    process.kill(pid, 0)
    return true
  } catch {
    return false
  }
}
const fresh = () => mkdtempSync(join(tmpdir(), 'e2e-boot-'))

describe('boot', () => {
  it('a boot dies with its worker, even a SIGKILLed one (the stdin tether)', async () => {
    const worker = spawn(process.execPath, ['--require', require.resolve('tsx/cjs'), join(__dirname, 'fixtures/tether.ts')], {
      stdio: ['ignore', 'pipe', 'inherit'],
    })
    const pid = await new Promise<number>((resolve) =>
      createInterface({ input: worker.stdout! }).on('line', (l) => l.startsWith('CHILD ') && resolve(Number(l.slice(6)))),
    )
    expect(alive(pid)).toBe(true)
    worker.kill('SIGKILL')
    const deadline = Date.now() + 5000
    while (alive(pid) && Date.now() < deadline) await new Promise((r) => setTimeout(r, 50))
    expect(alive(pid)).toBe(false)
  })

  it('a boot that dies before ready fails with the tail of its log', async () => {
    const out = fresh()
    const lines = Array.from({ length: 40 }, (_, i) => `console.error('line ${i}')`).join(';')
    const boot = new Boot(['node', '-e', `${lines}; process.exit(4)`], process.env, out, out)
    const err = await boot.ready('^READY', 10).catch((e) => e)
    expect(err).toBeInstanceOf(BootError)
    expect(err.message).toMatch(/exited \(4\) before ready/)
    expect(err.message).toContain('line 39')
    expect(err.message).not.toContain('line 9\n')
    expect(readFileSync(join(out, 'boot.log'), 'utf8')).toContain('line 0')
  })

  it('assertAlive says the app exited after ready, with the tail', async () => {
    const out = fresh()
    const boot = new Boot(['node', '-e', `console.log('READY'); setTimeout(() => { console.error('boom'); process.exit(2) }, 100)`], process.env, out, out)
    await boot.ready('^READY', 10)
    boot.assertAlive()
    await new Promise((r) => boot.proc.once('exit', r))
    expect(() => boot.assertAlive()).toThrow(/app exited \(2\)[\s\S]*boom/)
  })

  it('stop() ends the whole group', async () => {
    const out = fresh()
    const child = `require('child_process').spawn('node', ['-e', 'setInterval(() => {}, 1e6); console.log(process.pid)'], { stdio: ['ignore', 'inherit', 'inherit'] }); process.on('SIGTERM', () => {}); setInterval(() => {}, 1e6)`
    const boot = new Boot(['node', '-e', child], process.env, out, out)
    const g = await boot.ready('^(?<pid>\\d+)$', 10)
    await boot.stop(0.2)
    await new Promise((r) => setTimeout(r, 100))
    expect(alive(Number(g.pid))).toBe(false)
    expect(boot.dead).toBe(true)
  })

  it("the boot's env carries the lane, never the event sink's settings", () => {
    const env = bootEnv('fake', { url: 'http://m/v1', key: 'fake-key', name: 'fake-model' }, 3, '/o/worker-3', {
      PATH: '/bin',
      E2E_EVENTS_URL: 'https://x',
      E2E_EVENTS_TOKEN: 't',
    })
    expect(env).toEqual({
      PATH: '/bin', E2E_LANE: 'fake', E2E_MODEL_URL: 'http://m/v1', E2E_MODEL_KEY: 'fake-key', E2E_MODEL_NAME: 'fake-model',
      E2E_WORKER: '3', E2E_OUT: '/o/worker-3',
    })
  })
})
