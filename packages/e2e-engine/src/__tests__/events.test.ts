import { mkdtempSync, readFileSync } from 'node:fs'
import { createServer, type IncomingHttpHeaders } from 'node:http'
import type { AddressInfo } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { EventSink } from '../events.ts'

async function sinkServer(failFirst: number) {
  const got: { body: any; headers: IncomingHttpHeaders }[] = []
  let seen = 0
  const server = createServer((req, res) => {
    let b = ''
    req.on('data', (c) => (b += c))
    req.on('end', () => {
      if (seen++ < failFirst) {
        res.statusCode = 503
        return res.end()
      }
      got.push({ body: JSON.parse(b), headers: req.headers })
      res.end()
    })
  })
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r))
  return { got, server, url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/events` }
}

const fresh = () => mkdtempSync(join(tmpdir(), 'e2e-ev-'))

describe('event delivery', () => {
  it('POSTs in order with a bearer token, retrying a failing endpoint', async () => {
    const s = await sinkServer(2)
    const sink = new EventSink(fresh(), { E2E_EVENTS_URL: s.url, E2E_EVENTS_TOKEN: 'tok-123' }, 5)
    for (const type of ['a', 'b', 'c']) sink.emit({ type })
    await sink.drain(5000)
    s.server.close()
    expect(s.got.map((g) => g.body.type)).toEqual(['a', 'b', 'c'])
    expect(s.got.map((g) => g.body.seq)).toEqual([1, 2, 3])
    expect(s.got[0].headers.authorization).toBe('Bearer tok-123')
  })

  it('gives up after three tries and still writes the file', async () => {
    const s = await sinkServer(99)
    const out = fresh()
    const sink = new EventSink(out, { E2E_EVENTS_URL: s.url }, 5)
    sink.emit({ type: 'a' })
    sink.emit({ type: 'b' })
    await sink.drain(5000)
    s.server.close()
    expect(s.got).toHaveLength(0)
    expect(readFileSync(join(out, 'events.jsonl'), 'utf8').trim().split('\n')).toHaveLength(2)
  })

  it('never blocks the run past the drain limit on a dead endpoint', async () => {
    const sink = new EventSink(fresh(), { E2E_EVENTS_URL: 'http://127.0.0.1:9/nowhere' }, 5)
    sink.emit({ type: 'a' })
    const t = Date.now()
    await sink.drain(2000)
    expect(Date.now() - t).toBeLessThan(2500)
  })
})
