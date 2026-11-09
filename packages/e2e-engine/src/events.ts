import { randomUUID } from 'node:crypto'
import { appendFileSync } from 'node:fs'
import { join } from 'node:path'
import { redactDeep } from './secrets.ts'

/** The run's event stream: every event gets `v`, `seq` (1, 2, … per run), `event_id` (uuid) and
 * `at`, is redacted, appended to `<out>/events.jsonl`, and POSTed in order to $E2E_EVENTS_URL
 * (Bearer $E2E_EVENTS_TOKEN) with retries. Delivery is best effort: it never fails the run. */

export const POST_TRIES = 3
export const POST_TIMEOUT_MS = 5000

export class EventSink {
  private seq = 0
  private queue: Promise<unknown> = Promise.resolve()
  private warned = false

  constructor(
    private out: string,
    private env: NodeJS.ProcessEnv = process.env,
    private backoffMs = 500,
  ) {}

  emit(event: Record<string, unknown>): Record<string, unknown> {
    const line = redactDeep({ v: 1, ...event, seq: ++this.seq, event_id: randomUUID(), at: new Date().toISOString() }, this.env)
    appendFileSync(join(this.out, 'events.jsonl'), JSON.stringify(line) + '\n')
    const url = this.env.E2E_EVENTS_URL
    if (url) this.queue = this.queue.then(() => this.post(url, line))
    return line
  }

  private async post(url: string, line: unknown): Promise<void> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' }
    if (this.env.E2E_EVENTS_TOKEN) headers.Authorization = `Bearer ${this.env.E2E_EVENTS_TOKEN}`
    let last = ''
    for (let i = 0; i < POST_TRIES; i++) {
      if (i) await new Promise((r) => setTimeout(r, this.backoffMs * 2 ** (i - 1)))
      try {
        const res = await fetch(url, { method: 'POST', headers, body: JSON.stringify(line), signal: AbortSignal.timeout(POST_TIMEOUT_MS) })
        if (res.ok) return
        last = `HTTP ${res.status}`
        if (res.status < 500 && res.status !== 429) break
      } catch (e) {
        last = (e as Error).message
      }
    }
    if (!this.warned) process.stderr.write(`e2e: events POST to ${url} failed: ${last}\n`)
    this.warned = true
  }

  /** Waits for queued POSTs, at most `ms`. */
  drain(ms: number): Promise<unknown> {
    let timer: NodeJS.Timeout | undefined
    const limit = new Promise((r) => (timer = setTimeout(r, ms)))
    return Promise.race([this.queue, limit]).finally(() => clearTimeout(timer))
  }
}
