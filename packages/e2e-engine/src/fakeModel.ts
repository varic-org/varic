import { appendFileSync } from 'node:fs'
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http'
import type { AddressInfo } from 'node:net'
import { answer, AnswerError, type Wire } from './fakeAnswer.ts'
import { Responder } from './responder.ts'
import * as w from './fakeWire.ts'

/** A fake model on both wires: OpenAI `/chat/completions` + `/models`, Anthropic `/messages`.
 * Routes match on the path suffix, so a client that appends its own `/v1` still lands.
 * Every request is recorded (`calls()`), and appended to `log` as one JSON line when given. */

export const MODEL = 'fake-model'
const PACE_S = 0.01
const PACE_MAX_S = 0.4

export interface FakeModelOptions {
  scripts?: string
  rules?: string
  responder?: string[]
  /** Working directory of the responder process. */
  cwd?: string
  log?: string
  port?: number
}

export interface Call {
  at: number
  method: string
  path: string
  body: any
}

const tokens = (body: any) => Math.max(1, Math.floor(JSON.stringify(body.messages ?? '').length / 4))

function readBody(req: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    let data = ''
    req.setEncoding('utf8')
    req.on('data', (c) => (data += c))
    req.on('end', () => resolve(data))
    req.on('error', reject)
  })
}

export class FakeModel {
  url = ''
  private server: Server
  private log: Call[] = []
  private responder?: Responder

  constructor(private opts: FakeModelOptions = {}) {
    if (opts.responder?.length) this.responder = new Responder(opts.responder, opts.cwd)
    this.server = createServer((req, res) => {
      this.handle(req, res).catch((e) => {
        if (!res.headersSent) w.json(res, 500, { error: { message: String(e) } })
        else res.end()
      })
    })
  }

  async start(): Promise<this> {
    await new Promise<void>((r) => this.server.listen(this.opts.port ?? 0, '127.0.0.1', r))
    this.url = `http://127.0.0.1:${(this.server.address() as AddressInfo).port}/v1`
    return this
  }

  async stop(): Promise<void> {
    this.responder?.stop()
    this.server.closeAllConnections()
    await new Promise((r) => this.server.close(r))
  }

  /** Requests seen, oldest first; `sinceMs` (epoch ms) keeps the ones at or after it. */
  calls(sinceMs = 0): Call[] {
    return this.log.filter((c) => c.at >= sinceMs)
  }

  private record(method: string, path: string, body: unknown): void {
    const call = { at: Date.now(), method, path, body }
    this.log.push(call)
    if (this.opts.log) appendFileSync(this.opts.log, JSON.stringify(call) + '\n')
  }

  private async handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const url = req.url ?? '/'
    const path = url.split('?')[0].replace(/\/+$/, '')
    if (req.method === 'GET') {
      this.record('GET', url, null)
      if (path.endsWith('/models')) {
        const item = { id: MODEL, object: 'model', type: 'model', owned_by: 'e2e' }
        return w.json(res, 200, { object: 'list', data: [item] })
      }
      return w.json(res, 404, { error: { message: `no route ${url}` } })
    }
    let body: any
    try {
      body = JSON.parse((await readBody(req)) || '{}')
    } catch {
      return w.json(res, 400, { error: { message: 'body is not JSON' } })
    }
    this.record(req.method ?? 'POST', url, body)
    let wire: Wire
    if (path.endsWith('/chat/completions')) wire = 'openai'
    else if (path.endsWith('/messages')) wire = 'anthropic'
    else return w.json(res, 404, { error: { message: `no route ${url}` } })
    let script
    try {
      script = await answer(body, wire, path, { ...this.opts, responder: this.responder })
    } catch (e) {
      if (e instanceof AnswerError) return w.error(res, wire, 500, e.message)
      throw e
    }
    const status = Number(script.status ?? 200)
    if (script.error || status !== 200) return w.error(res, wire, status !== 200 ? status : 500, script.error)
    const text = script.text ?? 'ok'
    const delay =
      script.delay_s ?? (script.chunks == null ? Math.min(PACE_MAX_S, PACE_S * w.pieces(text, null).length) : 0)
    const reply: w.Reply = {
      text,
      tools: script.tool_calls ?? [],
      delay: Number(delay),
      chunks: script.chunks,
      model: body.model || MODEL,
      in: tokens(body),
      out: Math.max(1, Math.floor(text.length / 4)),
    }
    res.on('error', () => {})
    const stream = Boolean(body.stream)
    if (wire === 'openai') await (stream ? w.openaiStream : w.openaiOnce)(res, reply)
    else await (stream ? w.anthropicStream : w.anthropicOnce)(res, reply)
  }
}
