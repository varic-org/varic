import { describe, expect, it } from 'vitest'
import { httpError, LLM, LLMError, llmConfig, plainText, stripThinking } from '../llm.ts'

type Call = { url: string; init: any }

function fakeFetch(replies: { status: number; body: unknown }[]) {
  const calls: Call[] = []
  const fn = (async (url: string, init: any) => {
    calls.push({ url, init })
    const r = replies[Math.min(calls.length - 1, replies.length - 1)]
    return { ok: r.status < 300, status: r.status, text: async () => JSON.stringify(r.body) }
  }) as unknown as typeof fetch
  return { fn, calls }
}

const ENV = { E2E_AI_BASE_URL: 'https://model.example/v1/', E2E_AI_API_KEY: 'sk-test-secret', E2E_AI_MODEL: 'qwen' }

describe('the AI helpers model client', () => {
  it('needs a base URL and a model; the wire is openai unless set', () => {
    expect(() => llmConfig({})).toThrow(/E2E_AI_BASE_URL, E2E_AI_MODEL/)
    expect(llmConfig(ENV)).toMatchObject({ baseURL: 'https://model.example/v1', wire: 'openai', model: 'qwen' })
    expect(() => llmConfig({ ...ENV, E2E_AI_WIRE: 'gemini' })).toThrow(/openai or anthropic/)
  })

  it('speaks chat completions, drops a thinking block and counts the call', async () => {
    const { fn, calls } = fakeFetch([{ status: 200, body: { choices: [{ message: { content: '<think>hmm</think>\nVERDICT: bug' } }] } }])
    const llm = new LLM(llmConfig(ENV), fn)
    expect(await llm.chat('sys', [{ role: 'user', content: 'q' }])).toBe('VERDICT: bug')
    expect(calls[0].url).toBe('https://model.example/v1/chat/completions')
    expect(calls[0].init.headers.authorization).toBe('Bearer sk-test-secret')
    expect(JSON.parse(calls[0].init.body)).toMatchObject({ model: 'qwen', max_tokens: 16_000, stream: true, messages: [{ role: 'system', content: 'sys' }, { role: 'user', content: 'q' }] })
    expect(llm.calls).toBe(1)
  })

  it('speaks messages on the anthropic wire', async () => {
    const { fn, calls } = fakeFetch([{ status: 200, body: { content: [{ type: 'text', text: 'NONE' }] } }])
    const llm = new LLM(llmConfig({ ...ENV, E2E_AI_WIRE: 'anthropic' }), fn)
    expect(await llm.chat('sys', [{ role: 'user', content: 'q' }])).toBe('NONE')
    expect(calls[0].url).toBe('https://model.example/v1/messages')
    expect(calls[0].init.headers['x-api-key']).toBe('sk-test-secret')
    expect(JSON.parse(calls[0].init.body)).toMatchObject({ system: 'sys', messages: [{ role: 'user', content: 'q' }] })
  })

  it('retries a 5xx, gives up on a 4xx, and never puts a secret in a prompt', async () => {
    process.env.E2E_TEST_TOKEN = 'tok-1234567'
    const retry = fakeFetch([{ status: 503, body: {} }, { status: 200, body: { choices: [{ message: { content: 'ok' } }] } }])
    expect(await new LLM(llmConfig(ENV), retry.fn).chat('s', [{ role: 'user', content: 'see tok-1234567' }])).toBe('ok')
    expect(retry.calls).toHaveLength(2)
    expect(retry.calls[0].init.body).not.toContain('tok-1234567')
    const refused = fakeFetch([{ status: 401, body: { error: 'no' } }])
    await expect(new LLM(llmConfig(ENV), refused.fn).chat('s', [])).rejects.toBeInstanceOf(LLMError)
    expect(refused.calls).toHaveLength(1)
    delete process.env.E2E_TEST_TOKEN
  })

  it('an answer that is all reasoning says why it is empty', async () => {
    const { fn } = fakeFetch([{ status: 200, body: { choices: [{ finish_reason: 'length', message: { content: '<think>long' } }] } }])
    await expect(new LLM(llmConfig(ENV), fn).chat('s', [])).rejects.toThrow('no answer text (stopped: length)')
  })

  it('reads a streamed answer on both wires, reasoning deltas ignored', async () => {
    const sse = (events: unknown[]) => events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('') + 'data: [DONE]\n\n'
    const oa = sse([{ choices: [{ delta: { reasoning: 'thinking…' } }] }, { choices: [{ delta: { content: 'VERDICT: ' } }] }, { choices: [{ delta: { content: 'stale' }, finish_reason: 'stop' }] }])
    const raw = (body: string) => (async () => ({ ok: true, status: 200, text: async () => body })) as unknown as typeof fetch
    expect(await new LLM(llmConfig(ENV), raw(oa)).chat('s', [])).toBe('VERDICT: stale')
    const an = sse([{ type: 'content_block_delta', delta: { type: 'text_delta', text: 'NO' } }, { type: 'content_block_delta', delta: { type: 'text_delta', text: 'NE' } }])
    expect(await new LLM(llmConfig({ ...ENV, E2E_AI_WIRE: 'anthropic' }), raw(an)).chat('s', [])).toBe('NONE')
  })

  it('a thinking model with no opening tag still loses its reasoning', () => {
    expect(stripThinking('reasoning…</think>\n\nanswer')).toBe('answer')
  })
})

describe('a model server error in the report', () => {
  const CF_524 = `<!DOCTYPE html>\n<!--[if lt IE 7]> <html class="no-js ie6 oldie" lang="en-US"> <![endif]-->\n<html><head>\n<title>varic.ai | 524: A timeout occurred</title>\n<style>body{}</style></head><body><h1>A timeout occurred</h1></body></html>`
  const failing = (status: number, body: string) =>
    (async () => ({ ok: false, status, text: async () => body })) as unknown as typeof fetch

  it('an HTML 524 page is one plain line, never HTML', async () => {
    expect(httpError(524, CF_524)).toBe('524 — the model server timed out (Cloudflare)')
    const err = await new LLM(llmConfig(ENV), failing(524, CF_524)).chat('s', []).catch((e) => e)
    expect(err.message).toBe('the model server did not answer (524 — the model server timed out (Cloudflare))')
    expect(err.message).not.toMatch(/[<>]/)
  })

  it('an HTML page with an unknown status gives its title', () => {
    expect(httpError(418, '<html><head><title>  Teapot\n  here </title></head><body><p>x</p></body></html>')).toBe('418 — Teapot here')
  })

  it('a JSON error gives its message field', () => {
    expect(httpError(400, JSON.stringify({ error: { message: 'model "qwen" not found', type: 'invalid_request' } }))).toBe('400 — model "qwen" not found')
    expect(httpError(401, JSON.stringify({ error: 'bad key' }))).toBe('401 — bad key')
    expect(httpError(503, JSON.stringify({ detail: 'loading' }))).toBe('503 — the model server is unavailable: loading')
  })

  it('plain text is kept, on one line', () => {
    expect(httpError(500, 'boom\n  at line 3\n')).toBe('500 — boom at line 3')
  })

  it('a long body is capped near 160 characters', () => {
    const line = httpError(500, 'x'.repeat(5000))
    expect(line.length).toBeLessThanOrEqual(160)
    expect(line.endsWith('…')).toBe(true)
    expect(plainText('<b>a</b>   b', 160)).toBe('a b')
  })

  it('a timeout with no body says it timed out', async () => {
    expect(httpError(504, '')).toBe('504 — the gateway timed out')
    const timeout = (async () => {
      throw new DOMException('The operation was aborted due to timeout', 'TimeoutError')
    }) as unknown as typeof fetch
    const err = await new LLM(llmConfig({ ...ENV, E2E_AI_TIMEOUT_S: '30' }), timeout).chat('s', []).catch((e) => e)
    expect(err.message).toBe('the model server did not answer (no answer within 30 s)')
  })

  it('a refused connection names its cause', async () => {
    const refused = (async () => {
      throw Object.assign(new TypeError('fetch failed'), { cause: { code: 'ECONNREFUSED' } })
    }) as unknown as typeof fetch
    const err = await new LLM(llmConfig(ENV), refused).chat('s', []).catch((e) => e)
    expect(err.message).toBe('the model server did not answer (fetch failed: ECONNREFUSED)')
  })
})
