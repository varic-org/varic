import { spawn, type ChildProcess } from 'node:child_process'
import { createInterface } from 'node:readline'
import type { Answer } from './fakeAnswer.ts'

/** A long-lived child speaking JSON lines: one request per line on stdin, one answer
 * (`{"reply":…}` | `{"tool_calls":…}` | an Answer | `null`) per line on stdout. Requests are
 * asked one at a time, so answers come back in order. */
export class Responder {
  private proc: ChildProcess
  private waiting: ((line: string | null) => void)[] = []
  private chain: Promise<unknown> = Promise.resolve()
  private stderr = ''

  constructor(command: string[], cwd?: string) {
    this.proc = spawn(command[0], command.slice(1), { cwd, stdio: ['pipe', 'pipe', 'pipe'] })
    this.proc.stderr!.on('data', (d) => (this.stderr = (this.stderr + d).slice(-4000)))
    this.proc.stdin!.on('error', () => {})
    createInterface({ input: this.proc.stdout! }).on('line', (l) => this.waiting.shift()?.(l))
    this.proc.on('exit', () => {
      for (const w of this.waiting.splice(0)) w(null)
    })
  }

  ask(request: unknown): Promise<Answer | null> {
    const next = this.chain.then(() => this.once(request))
    this.chain = next.catch(() => {})
    return next
  }

  private once(request: unknown): Promise<Answer | null> {
    if (this.proc.exitCode !== null || this.proc.signalCode !== null) {
      return Promise.reject(new Error(`responder exited: ${this.stderr.trim().slice(-500)}`))
    }
    return new Promise((resolve, reject) => {
      this.waiting.push((line) => {
        if (line === null) return reject(new Error(`responder exited: ${this.stderr.trim().slice(-500)}`))
        let got: any
        try {
          got = JSON.parse(line)
        } catch {
          return reject(new Error(`responder wrote a non-JSON line: ${line.slice(0, 200)}`))
        }
        if (got && typeof got === 'object' && 'reply' in got) {
          const { reply, ...rest } = got
          got = { ...rest, text: reply }
        }
        resolve(got)
      })
      this.proc.stdin!.write(JSON.stringify(request) + '\n')
    })
  }

  stop(): void {
    this.proc.kill()
  }
}
