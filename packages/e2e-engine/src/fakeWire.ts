import { randomBytes } from 'node:crypto'
import type { ServerResponse } from 'node:http'
import type { ToolCall } from './fakeAnswer.ts'

/** One reply, written on either wire, streamed (SSE) or not. */
export interface Reply {
  text: string
  tools: ToolCall[]
  delay: number
  chunks: number | null | undefined
  model: string
  in: number
  out: number
}

const hex = () => randomBytes(6).toString('hex')
const sleep = (s: number) => new Promise((r) => setTimeout(r, s * 1000))

/** `text` in `n` near-equal pieces, or word by word when `n` is null/undefined. */
export function pieces(text: string, n: number | null | undefined): string[] {
  if (n == null) return text.match(/\s*\S+/g) ?? ['']
  if (!text) return ['']
  const k = Math.max(1, Math.min(Math.trunc(n), text.length))
  const size = Math.ceil(text.length / k)
  const out: string[] = []
  for (let i = 0; i < text.length; i += size) out.push(text.slice(i, i + size))
  return out
}

const halves = (s: string) => [s.slice(0, Math.floor(s.length / 2)), s.slice(Math.floor(s.length / 2))]
const args = (t: ToolCall) => JSON.stringify(t.arguments ?? {})

export function json(res: ServerResponse, status: number, obj: unknown): void {
  const data = JSON.stringify(obj)
  res.writeHead(status, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(data) })
  res.end(data)
}

export function error(res: ServerResponse, wire: string, status: number, message?: string): void {
  const msg = message || `fake model error ${status}`
  if (wire === 'openai') return json(res, status, { error: { message: msg, type: 'fake', code: status } })
  json(res, status, { type: 'error', error: { type: 'fake_error', message: msg } })
}

function sse(res: ServerResponse, data: unknown, event?: string): void {
  const head = event ? `event: ${event}\n` : ''
  res.write(`${head}data: ${typeof data === 'string' ? data : JSON.stringify(data)}\n\n`)
}

function sseStart(res: ServerResponse): void {
  res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' })
}

const usage = (r: Reply) => ({ prompt_tokens: r.in, completion_tokens: r.out, total_tokens: r.in + r.out })

export async function openaiOnce(res: ServerResponse, r: Reply): Promise<void> {
  await sleep(r.delay)
  const msg: Record<string, unknown> = { role: 'assistant', content: r.text }
  if (r.tools.length) {
    msg.tool_calls = r.tools.map((t) => ({
      id: `call_${hex()}`,
      type: 'function',
      function: { name: t.name, arguments: args(t) },
    }))
  }
  json(res, 200, {
    id: `chatcmpl-${hex()}`,
    object: 'chat.completion',
    created: Math.floor(Date.now() / 1000),
    model: r.model,
    choices: [{ index: 0, message: msg, finish_reason: r.tools.length ? 'tool_calls' : 'stop' }],
    usage: usage(r),
  })
}

export async function openaiStream(res: ServerResponse, r: Reply): Promise<void> {
  const id = `chatcmpl-${hex()}`
  const created = Math.floor(Date.now() / 1000)
  const chunk = (delta: unknown, finish: string | null = null, extra = {}) => ({
    id,
    object: 'chat.completion.chunk',
    created,
    model: r.model,
    choices: [{ index: 0, delta, finish_reason: finish }],
    ...extra,
  })
  sseStart(res)
  sse(res, chunk({ role: 'assistant', content: '' }))
  const ps = pieces(r.text, r.chunks)
  for (const p of ps) {
    await sleep(r.delay / ps.length)
    if (p) sse(res, chunk({ content: p }))
  }
  r.tools.forEach((t, i) => {
    const [head, tail] = halves(args(t))
    const call = { index: i, id: `call_${hex()}`, type: 'function', function: { name: t.name, arguments: head } }
    sse(res, chunk({ tool_calls: [call] }))
    sse(res, chunk({ tool_calls: [{ index: i, function: { arguments: tail } }] }))
  })
  sse(res, chunk({}, r.tools.length ? 'tool_calls' : 'stop', { usage: usage(r) }))
  sse(res, '[DONE]')
  res.end()
}

function blocks(r: Reply): Record<string, any>[] {
  const out: Record<string, any>[] = r.text || !r.tools.length ? [{ type: 'text', text: r.text }] : []
  for (const t of r.tools) out.push({ type: 'tool_use', id: `toolu_${hex()}`, name: t.name, input: t.arguments ?? {} })
  return out
}

function message(r: Reply, content: unknown[], stop: string | null) {
  return {
    id: `msg_${hex()}`,
    type: 'message',
    role: 'assistant',
    model: r.model,
    content,
    stop_reason: stop,
    stop_sequence: null,
    usage: { input_tokens: r.in, output_tokens: stop ? r.out : 0 },
  }
}

export async function anthropicOnce(res: ServerResponse, r: Reply): Promise<void> {
  await sleep(r.delay)
  json(res, 200, message(r, blocks(r), r.tools.length ? 'tool_use' : 'end_turn'))
}

export async function anthropicStream(res: ServerResponse, r: Reply): Promise<void> {
  sseStart(res)
  sse(res, { type: 'message_start', message: message(r, [], null) }, 'message_start')
  const ps = pieces(r.text, r.chunks)
  const all = blocks(r)
  for (let i = 0; i < all.length; i++) {
    const b = all[i]
    const start = b.type === 'text' ? { ...b, text: '' } : { ...b, input: {} }
    sse(res, { type: 'content_block_start', index: i, content_block: start }, 'content_block_start')
    if (b.type === 'text') {
      for (const p of ps) {
        await sleep(r.delay / ps.length)
        sse(res, { type: 'content_block_delta', index: i, delta: { type: 'text_delta', text: p } }, 'content_block_delta')
      }
    } else {
      for (const part of halves(JSON.stringify(b.input))) {
        const delta = { type: 'input_json_delta', partial_json: part }
        sse(res, { type: 'content_block_delta', index: i, delta }, 'content_block_delta')
      }
    }
    sse(res, { type: 'content_block_stop', index: i }, 'content_block_stop')
  }
  const stop = r.tools.length ? 'tool_use' : 'end_turn'
  sse(res, { type: 'message_delta', delta: { stop_reason: stop, stop_sequence: null }, usage: { output_tokens: r.out } }, 'message_delta')
  sse(res, { type: 'message_stop' }, 'message_stop')
  res.end()
}
