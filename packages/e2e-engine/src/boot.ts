import { spawn, type ChildProcess } from 'node:child_process'
import { createWriteStream, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { compile } from './fakeAnswer.ts'

/** The app's boot command, detached in its own process group. Two ways it ends:
 * - stop(): SIGTERM the group, a grace period, SIGKILL;
 * - the tether: its stdin is a pipe this process holds open and never writes. When this process
 *   dies in any way (even SIGKILL) the pipe closes, and a boot must exit on stdin EOF. That is
 *   the guarantee; the group signals are the polite path. */

export class BootError extends Error {}

export const TAIL_LINES = 30

const live = new Set<Boot>()
process.on('exit', () => {
  for (const b of live) b.kill('SIGKILL')
})

export class Boot {
  proc: ChildProcess
  private lines: string[] = []
  private recent: string[] = []
  private waiters: ((line: string | null) => void)[] = []
  private exited = false

  constructor(command: string[], env: NodeJS.ProcessEnv, out: string, cwd: string) {
    mkdirSync(out, { recursive: true })
    const log = createWriteStream(join(out, 'boot.log'))
    this.proc = spawn(command[0], command.slice(1), { cwd, env, detached: true, stdio: ['pipe', 'pipe', 'pipe'] })
    this.proc.stdin!.on('error', () => {})
    live.add(this)
    const keep = (line: string) => {
      log.write(line + '\n')
      this.recent.push(line)
      if (this.recent.length > TAIL_LINES) this.recent.shift()
    }
    createInterface({ input: this.proc.stderr! }).on('line', keep)
    createInterface({ input: this.proc.stdout! }).on('line', (line) => {
      keep(line)
      this.lines.push(line)
      for (const w of this.waiters) w(line)
    })
    this.proc.on('error', (e) => keep(`boot: ${e.message}`))
    this.proc.on('exit', () => {
      this.exited = true
      live.delete(this)
      for (const w of this.waiters.splice(0)) w(null)
    })
  }

  /** The last lines the boot printed (stdout and stderr). */
  tail(): string {
    return this.recent.join('\n')
  }

  private fail(message: string): BootError {
    return new BootError(`${message}\n--- last ${TAIL_LINES} lines of boot.log\n${this.tail()}`)
  }

  /** The `ready` match's named groups, once a stdout line matches. */
  ready(pattern: string, timeoutS: number): Promise<Record<string, string>> {
    const re = compile(pattern)
    const hit = (line: string) => re.exec(line)?.groups ?? (re.test(line) ? {} : null)
    for (const line of this.lines) {
      const g = hit(line)
      if (g) return Promise.resolve(g)
    }
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        drop()
        reject(this.fail(`boot not ready after ${timeoutS}s (no line matched ${pattern})`))
      }, timeoutS * 1000)
      const drop = () => {
        clearTimeout(timer)
        this.waiters = this.waiters.filter((w) => w !== waiter)
      }
      const waiter = (line: string | null) => {
        if (line === null) {
          drop()
          return reject(this.fail(`boot exited (${this.proc.exitCode ?? this.proc.signalCode}) before ready`))
        }
        const g = hit(line)
        if (g) {
          drop()
          resolve(g)
        }
      }
      this.waiters.push(waiter)
      if (this.exited) waiter(null)
    })
  }

  /** Throws "app exited" with the log tail when the boot has died. */
  assertAlive(): void {
    if (this.exited) throw this.fail(`app exited (${this.proc.exitCode ?? this.proc.signalCode}) during the run`)
  }

  kill(signal: NodeJS.Signals): void {
    if (this.exited || !this.proc.pid) return
    try {
      process.kill(-this.proc.pid, signal)
    } catch {
      // the group is already gone
    }
  }

  /** SIGTERM the group, wait up to `graceS`, then SIGKILL it. */
  async stop(graceS: number): Promise<void> {
    if (this.exited) return
    const gone = new Promise((r) => this.proc.once('exit', r))
    this.kill('SIGTERM')
    await Promise.race([gone, new Promise((r) => setTimeout(r, graceS * 1000))])
    this.kill('SIGKILL')
    this.proc.stdin!.destroy()
    live.delete(this)
  }

  get dead(): boolean {
    return this.exited
  }

  async waitUrl(url: string, timeoutS: number): Promise<void> {
    try {
      await waitUrl(url, timeoutS, this)
    } catch (e) {
      throw this.fail((e as Error).message)
    }
  }
}

/** Poll `url` until it answers any HTTP status. */
export async function waitUrl(url: string, timeoutS: number, boot?: Boot): Promise<void> {
  const deadline = Date.now() + timeoutS * 1000
  while (Date.now() < deadline) {
    if (boot?.dead) throw new BootError(`boot exited before ${url} answered`)
    try {
      await fetch(url, { signal: AbortSignal.timeout(2000) })
      return
    } catch {
      await new Promise((r) => setTimeout(r, 250))
    }
  }
  throw new BootError(`${url} did not answer within ${timeoutS}s`)
}
