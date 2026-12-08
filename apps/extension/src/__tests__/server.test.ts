import { afterEach, describe, expect, it } from 'vitest'
import {
  EXTENSION_CONTRACT,
  SERVER_KEY,
  canonicalOrigin,
  NO_SERVER,
  choiceFor,
  hasServer,
  loadServer,
  probeMessage,
  probeServer,
} from '../server'

/**
 * R730: one extension, any Varic server the designer names — none until they do — and never
 * the wrong one by accident. These pin the three decisions that keep that true: which addresses are
 * servers at all, which server is in use (policy beats choice; a bad policy locks to nothing
 * rather than falling back), and what counts as a Varic server this build can work with.
 */

type Bag = Record<string, unknown>

function stubChrome({ local = {} as Bag, managed = null as Bag | null } = {}): void {
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    storage: {
      local: { get: async (k: string) => (k in local ? { [k]: local[k] } : {}) },
      managed: {
        get: async (k: string) => {
          if (managed === null) throw new Error('no managed storage')
          return k in managed ? { [k]: managed[k] } : {}
        },
      },
    },
  }
}

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

describe('canonicalOrigin', () => {
  it('reads a bare host as https and drops a trailing slash and default port', () => {
    expect(canonicalOrigin('varic.example.com')).toBe('https://varic.example.com')
    expect(canonicalOrigin('https://Varic.Example.com:443/')).toBe('https://varic.example.com')
    expect(canonicalOrigin('  https://varic.example.com:8443 ')).toBe('https://varic.example.com:8443')
  })

  it('refuses http, except loopback when the build allows it', () => {
    expect(canonicalOrigin('http://varic.example.com')).toBeNull()
    expect(canonicalOrigin('http://localhost:8001')).toBeNull()
    expect(canonicalOrigin('http://localhost:8001', { loopback: true })).toBe('http://localhost:8001')
    expect(canonicalOrigin('http://10.0.0.5', { loopback: true })).toBeNull()
  })

  it('refuses anything it cannot honour rather than dropping it', () => {
    for (const bad of ['', ' ', 'https://a.example/path', 'https://a.example/?q=1', 'https://u:p@a.example', 'ftp://a.example', 'a b.example']) {
      expect(canonicalOrigin(bad), bad).toBeNull()
    }
  })
})

describe('loadServer', () => {
  it('is no server at all with nothing chosen — no build has a default', async () => {
    stubChrome()
    const s = await loadServer()
    expect(s).toEqual(NO_SERVER)
    expect(hasServer(s)).toBe(false)
    expect(s.locked).toBe(false)
  })

  it('is the chosen server, one origin for app and API', async () => {
    stubChrome({ local: { [SERVER_KEY]: { origin: 'https://varic.acme.example' } } })
    const s = await loadServer()
    expect(s).toMatchObject({
      apiBase: 'https://varic.acme.example',
      appBase: 'https://varic.acme.example',
      appOrigin: 'https://varic.acme.example',
      locked: false,
      label: 'varic.acme.example',
    })
  })

  it('ignores a stored value that is not a server: no server, not some other one', async () => {
    stubChrome({ local: { [SERVER_KEY]: { origin: 'http://evil.example' } } })
    expect(await loadServer()).toEqual(NO_SERVER)
  })

  it('lets an organisation policy beat the designer’s choice, and locks it', async () => {
    stubChrome({
      local: { [SERVER_KEY]: { origin: 'https://mine.example' } },
      managed: { server: 'https://varic.corp.example' },
    })
    const s = await loadServer()
    expect(s.apiBase).toBe('https://varic.corp.example')
    expect(s.locked).toBe(true)
  })

  it('locks to nothing on a policy value that is not a server — never the designer’s choice', async () => {
    stubChrome({ local: { [SERVER_KEY]: { origin: 'https://mine.example' } }, managed: { server: 'not a server' } })
    expect((await loadServer()).apiBase).toBe('')
  })

  it('names the bad policy value as such', async () => {
    stubChrome({ managed: { server: 'not a server' } })
    const s = await loadServer()
    expect(s.locked).toBe(true)
    expect(s.apiBase).toBe('')
    expect(s.appOrigin).toBe('')
    expect(s.label).toBe('Server not valid')
  })
})

describe('choiceFor', () => {
  it('is one origin for app and API, labelled by its bare host', () => {
    expect(choiceFor('https://varic.acme.example:8443')).toEqual({
      apiBase: 'https://varic.acme.example:8443',
      appBase: 'https://varic.acme.example:8443',
      appOrigin: 'https://varic.acme.example:8443',
      locked: false,
      label: 'varic.acme.example:8443',
    })
    expect(choiceFor('https://varic.corp.example', true).label).toBe('varic.corp.example')
    expect(hasServer(choiceFor('https://varic.corp.example'))).toBe(true)
  })
})

function answer(status: number, body: unknown): typeof fetch {
  return (async () =>
    new Response(typeof body === 'string' ? body : JSON.stringify(body), { status })) as unknown as typeof fetch
}

describe('probeServer', () => {
  const ORIGIN = 'https://varic.acme.example'

  it('accepts a Varic server serving this extension’s contract', async () => {
    expect(await probeServer(ORIGIN, answer(200, { version: '1.0.6', extension_contract: EXTENSION_CONTRACT }))).toEqual({
      ok: true,
      version: '1.0.6',
    })
  })

  it('treats a server from before the field as contract 1', async () => {
    expect((await probeServer(ORIGIN, answer(200, { version: '1.0.5' }))).ok).toBe(EXTENSION_CONTRACT <= 1)
  })

  it('refuses a server serving an older contract, naming its version', async () => {
    const got = await probeServer(ORIGIN, answer(200, { version: '0.9.0', extension_contract: 0 }))
    expect(got).toEqual({ ok: false, reason: 'too_old', version: '0.9.0' })
    if (!got.ok) expect(probeMessage(got, 'varic.acme.example')).toMatch(/0\.9\.0.*too old/)
  })

  it('says not a Varic server when the answer names no version', async () => {
    expect(await probeServer(ORIGIN, answer(200, '<html>hello</html>'))).toEqual({ ok: false, reason: 'not_varic' })
    expect(await probeServer(ORIGIN, answer(404, ''))).toEqual({ ok: false, reason: 'not_varic' })
  })

  it('says unreachable on a network failure or a 5xx', async () => {
    const down = (async () => {
      throw new TypeError('Failed to fetch')
    }) as unknown as typeof fetch
    expect(await probeServer(ORIGIN, down)).toEqual({ ok: false, reason: 'unreachable' })
    expect(await probeServer(ORIGIN, answer(503, ''))).toEqual({ ok: false, reason: 'unreachable' })
  })

  it('asks the version endpoint without cookies and without following redirects', async () => {
    let seen: { url: string; init: RequestInit } | null = null
    const spy = (async (url: string, init: RequestInit) => {
      seen = { url, init }
      return new Response(JSON.stringify({ version: '1.0.6' }), { status: 200 })
    }) as unknown as typeof fetch
    await probeServer(ORIGIN, spy)
    expect(seen!.url).toBe(`${ORIGIN}/api/version/`)
    expect(seen!.init).toMatchObject({ redirect: 'error', credentials: 'omit' })
  })
})
