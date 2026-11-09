import { join } from 'node:path'
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import { FakeModel } from '../fakeModel.ts'

const FIX = join(__dirname, 'fixtures')
let fm: FakeModel

beforeAll(async () => {
  fm = await new FakeModel({
    scripts: join(FIX, 'scripts'),
    rules: join(FIX, 'rules.json'),
    responder: ['node', join(FIX, 'responder.mjs')],
  }).start()
})
afterAll(() => fm.stop())

const user = (content: string) => ({ role: 'user', content })

async function post(path: string, body: unknown) {
  return fetch(fm.url + path, { method: 'POST', body: JSON.stringify(body) })
}

async function sse(res: Response): Promise<any[]> {
  const text = await res.text()
  return text
    .split('\n\n')
    .map((e) => e.split('\n').find((l) => l.startsWith('data: '))?.slice(6))
    .filter((d): d is string => !!d && d !== '[DONE]')
    .map((d) => JSON.parse(d))
}

describe('fake model', () => {
  it('lists its model', async () => {
    const res = await fetch(fm.url + '/models')
    expect((await res.json()).data[0].id).toBe('fake-model')
  })

  it('answers ok on both wires by default', async () => {
    const o = await (await post('/chat/completions', { messages: [user('hello')] })).json()
    expect(o.choices[0].message.content).toBe('ok')
    expect(o.choices[0].finish_reason).toBe('stop')
    const a = await (await post('/messages', { model: 'm1', messages: [user('hello')] })).json()
    expect(a.content).toEqual([{ type: 'text', text: 'ok' }])
    expect(a.model).toBe('m1')
    expect(a.stop_reason).toBe('end_turn')
  })

  it('plays a stub script, streamed in its chunks on the OpenAI wire', async () => {
    const events = await sse(await post('/chat/completions', { stream: true, messages: [user('[[stub:pong]]')] }))
    const text = events.map((e) => e.choices[0].delta.content ?? '').join('')
    expect(text).toBe('pong')
    expect(events.filter((e) => e.choices[0].delta.content).length).toBe(2)
    expect(events.at(-1).choices[0].finish_reason).toBe('stop')
    expect(events.at(-1).usage.total_tokens).toBeGreaterThan(0)
  })

  it('streams the Anthropic wire with event names', async () => {
    const res = await post('/messages', { stream: true, messages: [user('[[stub:pong]]')] })
    const raw = await res.clone().text()
    expect(raw).toContain('event: message_start')
    const events = await sse(res)
    const text = events.filter((e) => e.type === 'content_block_delta').map((e) => e.delta.text).join('')
    expect(text).toBe('pong')
    expect(events.at(-1).type).toBe('message_stop')
  })

  it('plays turns: a tool call, then the text after one assistant reply', async () => {
    const first = await (await post('/messages', { messages: [user('[[stub:two]]')] })).json()
    expect(first.stop_reason).toBe('tool_use')
    expect(first.content).toEqual([{ type: 'tool_use', id: expect.any(String), name: 'read_file', input: { path: 'a.txt' } }])
    const after = [
      user('[[stub:two]]'),
      { role: 'assistant', content: first.content },
      { role: 'user', content: [{ type: 'tool_result', tool_use_id: 'x', content: 'hi' }] },
    ]
    const second = await (await post('/messages', { messages: after })).json()
    expect(second.content[0].text).toBe('done')
  })

  it('streams tool calls on the OpenAI wire with split arguments', async () => {
    const events = await sse(await post('/chat/completions', { stream: true, messages: [user('[[stub:two]]')] }))
    const calls = events.flatMap((e) => e.choices[0].delta.tool_calls ?? [])
    expect(calls[0].function.name).toBe('read_file')
    expect(JSON.parse(calls.map((c: any) => c.function.arguments).join(''))).toEqual({ path: 'a.txt' })
    expect(events.at(-1).choices[0].finish_reason).toBe('tool_calls')
  })

  it('names a missing script in a 500', async () => {
    const res = await post('/chat/completions', { messages: [user('[[stub:nope]]')] })
    expect(res.status).toBe(500)
    expect((await res.json()).error.message).toContain("no script 'nope'")
  })

  it('applies rules: Python-style groups, tool calls, errors', async () => {
    const said = await (await post('/chat/completions', { messages: [user('please SAY banana')] })).json()
    expect(said.choices[0].message.content).toBe('banana!')
    const tool = await (await post('/chat/completions', { messages: [user('call it')] })).json()
    expect(tool.choices[0].message.tool_calls[0].function).toEqual({ name: 'lookup', arguments: '{"q":1}' })
    const down = await post('/messages', { messages: [user('boom')] })
    expect(down.status).toBe(503)
    expect((await down.json()).error.message).toBe('down')
  })

  it('asks the responder process, in order, and falls back to ok on null', async () => {
    const asks = ['echo one', 'echo two', 'echo three'].map((p) => post('/messages', { messages: [user(p)] }))
    const texts = await Promise.all(asks.map(async (r) => (await (await r).json()).content[0].text))
    expect(texts.map((t: string) => t.replace(/#\d+/, '#'))).toEqual(['anthropic #: echo one', 'anthropic #: echo two', 'anthropic #: echo three'])
    const w = await (await post('/chat/completions', { messages: [user('weather?')] })).json()
    expect(w.choices[0].message.tool_calls[0].function.name).toBe('get_weather')
    const none = await (await post('/chat/completions', { messages: [user('nothing')] })).json()
    expect(none.choices[0].message.content).toBe('ok')
  })

  it('records every request with a timestamp', async () => {
    const since = Date.now()
    await post('/chat/completions', { messages: [user('rec')] })
    const calls = fm.calls(since)
    expect(calls).toHaveLength(1)
    expect(calls[0].path).toBe('/v1/chat/completions')
    expect(calls[0].body.messages[0].content).toBe('rec')
    expect(calls[0].at).toBeGreaterThanOrEqual(since)
  })
})
