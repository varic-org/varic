import { afterEach, describe, expect, it } from 'vitest'
import { switchServer, tokenSenderAllowed } from '../serverSwitch'
import { NO_SERVER, SERVER_KEY, choiceFor } from '../../server'

/**
 * R730, the worker's half. Two things here are the authorization boundary: only the CHOSEN
 * server's own page may hand the extension a token, and changing server must sign out and
 * drop every tab's unsent work before the new server is stored.
 */

type Bag = Record<string, unknown>

interface Stub {
  local: Bag
  session: Bag
  granted: Set<string>
  tabMessages: Array<{ tabId: number; message: unknown }>
}

function stubChrome({ local = {} as Bag, session = {} as Bag, granted = [] as string[], managed = null as Bag | null } = {}): Stub {
  const stub: Stub = { local: { ...local }, session: { ...session }, granted: new Set(granted), tabMessages: [] }
  const area = (bag: Bag) => ({
    get: async (keys: string | string[] | null) => {
      if (keys === null) return { ...bag }
      const out: Bag = {}
      for (const k of typeof keys === 'string' ? [keys] : keys) if (k in bag) out[k] = bag[k]
      return out
    },
    set: async (values: Bag) => {
      Object.assign(bag, values)
    },
    remove: async (keys: string | string[]) => {
      for (const k of typeof keys === 'string' ? [keys] : keys) delete bag[k]
    },
  })
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    storage: {
      local: area(stub.local),
      session: area(stub.session),
      managed: {
        get: async (k: string) => {
          if (managed === null) throw new Error('no managed storage')
          return k in managed ? { [k]: managed[k] } : {}
        },
      },
    },
    permissions: {
      contains: async ({ origins }: { origins: string[] }) => origins.every((o) => stub.granted.has(o)),
    },
    tabs: {
      sendMessage: async (tabId: number, message: unknown) => {
        stub.tabMessages.push({ tabId, message })
      },
    },
  }
  return stub
}

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

const ACME = 'https://varic.acme.example'

describe('tokenSenderAllowed', () => {
  const acme = choiceFor(ACME)

  it('accepts a page on the chosen server’s origin', () => {
    expect(tokenSenderAllowed({ origin: ACME, tab: { id: 3 } }, acme)).toBe(true)
  })

  it('refuses any other site, even another Varic server', () => {
    expect(tokenSenderAllowed({ origin: 'https://shop.example', tab: { id: 3 } }, acme)).toBe(false)
    expect(tokenSenderAllowed({ origin: 'https://varic.other.example', tab: { id: 3 } }, acme)).toBe(false)
  })

  it('refuses every page while no server is chosen', () => {
    expect(tokenSenderAllowed({ origin: ACME, tab: { id: 3 } }, NO_SERVER)).toBe(false)
  })

  it('refuses a sender that is not a page, and a server locked to nothing', () => {
    expect(tokenSenderAllowed({ origin: ACME }, acme)).toBe(false)
    const nothing = { ...acme, appOrigin: '' }
    expect(tokenSenderAllowed({ origin: '', tab: { id: 3 } }, nothing)).toBe(false)
  })

  it('falls back to the sender URL when Chrome gives no origin', () => {
    expect(tokenSenderAllowed({ url: `${ACME}/extension/connect`, tab: { id: 3 } }, acme)).toBe(true)
    expect(tokenSenderAllowed({ url: 'https://evil.example/x', tab: { id: 3 } }, acme)).toBe(false)
  })
})

describe('switchServer', () => {
  const OPEN_TABS = 'varic_open_tabs'

  it('signs out, clears every open tab’s work, keeps the panel open, and stores the server', async () => {
    const stub = stubChrome({
      granted: [`${ACME}/*`],
      session: {
        varic_extension_token: 'tok',
        varic_account: 'ada@example',
        [OPEN_TABS]: [7, 9],
        'varic_draft_7': { site: { origin: 'https://shop.example' } },
      },
    })
    const got = await switchServer(ACME)
    expect(got.ok).toBe(true)
    expect(stub.session.varic_extension_token).toBeUndefined()
    expect(stub.session.varic_account).toBeUndefined()
    expect(stub.tabMessages).toEqual([
      { tabId: 7, message: { kind: 'draft-clear' } },
      { tabId: 9, message: { kind: 'draft-clear' } },
    ])
    expect(Object.keys(stub.session).filter((k) => k.includes('_7') || k.includes('_9'))).toEqual([])
    expect(stub.session[OPEN_TABS]).toEqual([7, 9])
    expect(stub.local[SERVER_KEY]).toEqual({ origin: ACME })
  })

  it('refuses a server Chrome has not given access to, changing nothing', async () => {
    const stub = stubChrome({ session: { varic_extension_token: 'tok' } })
    const got = await switchServer(ACME)
    expect(got.ok).toBe(false)
    expect(stub.session.varic_extension_token).toBe('tok')
    expect(stub.local[SERVER_KEY]).toBeUndefined()
  })

  it('refuses an address that is not a server', async () => {
    stubChrome()
    expect((await switchServer('http://varic.acme.example')).ok).toBe(false)
  })

  it('refuses while an organisation has set the server', async () => {
    const stub = stubChrome({ granted: [`${ACME}/*`], managed: { server: 'https://varic.corp.example' } })
    expect((await switchServer(ACME)).ok).toBe(false)
    expect(stub.local[SERVER_KEY]).toBeUndefined()
  })

  it('disconnects: forgets the server and signs out — no default to fall back to', async () => {
    const stub = stubChrome({
      local: { [SERVER_KEY]: { origin: ACME } },
      session: { varic_extension_token: 'tok', [OPEN_TABS]: [7] },
    })
    const got = await switchServer(null)
    expect(got).toEqual({ ok: true, server: NO_SERVER })
    expect(stub.local[SERVER_KEY]).toBeUndefined()
    expect(stub.session.varic_extension_token).toBeUndefined()
    expect(stub.tabMessages).toEqual([{ tabId: 7, message: { kind: 'draft-clear' } }])
  })

  it('refuses to disconnect from a server an organisation set', async () => {
    const stub = stubChrome({ managed: { server: 'https://varic.corp.example' }, session: { varic_extension_token: 'tok' } })
    expect((await switchServer(null)).ok).toBe(false)
    expect(stub.session.varic_extension_token).toBe('tok')
  })
})
