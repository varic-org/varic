import { describe, expect, it } from 'vitest'
import { handleConnectMessage } from '../connectBridge'
import type { ConnectDeps } from '../connectBridge'

/**
 * The connect page hands over a token and waits for the page to say "the extension has it".
 * Every gate here is a reason a stranger's page must NOT be able to set the credential, and
 * the ack is the one thing that lets the app say "connected" honestly — so it goes out ONLY
 * after the worker has replied ok. A page that never hears it shows "didn't answer", which is
 * the truth when the extension is missing or its store failed.
 */

const APP = 'https://app.example'
const PAGE_WINDOW = { tag: 'this window' }

interface Harness {
  deps: ConnectDeps
  sent: Array<{ kind: 'token-granted'; token: string; account: string }>
  posted: Array<{ message: { source: 'varic-extension-connected'; account: string }; target: string }>
}

function harness(reply: unknown | (() => Promise<unknown>) = { ok: true }, over: Partial<ConnectDeps> = {}): Harness {
  const sent: Harness['sent'] = []
  const posted: Harness['posted'] = []
  const deps: ConnectDeps = {
    here: APP,
    window: PAGE_WINDOW,
    send: async (message) => {
      sent.push(message)
      return typeof reply === 'function' ? (reply as () => Promise<unknown>)() : reply
    },
    post: (message, target) => {
      posted.push({ message, target })
    },
    ...over,
  }
  return { deps, sent, posted }
}

function grant(over: Partial<{ source: unknown; origin: string; data: unknown }> = {}) {
  return {
    source: PAGE_WINDOW,
    origin: APP,
    data: { source: 'varic-extension-connect', token: 'tok-1', account: 'ada@example' },
    ...over,
  }
}

describe('handleConnectMessage', () => {
  it('forwards the token and acks on the app origin once the worker says ok', async () => {
    const h = harness()
    await handleConnectMessage(grant(), h.deps)
    expect(h.sent).toEqual([{ kind: 'token-granted', token: 'tok-1', account: 'ada@example' }])
    expect(h.posted).toEqual([
      { message: { source: 'varic-extension-connected', account: 'ada@example' }, target: APP },
    ])
  })

  it('posts nothing when the worker replies not-ok', async () => {
    const h = harness({ ok: false, error: 'storage' })
    await handleConnectMessage(grant(), h.deps)
    expect(h.sent).toHaveLength(1)
    expect(h.posted).toEqual([])
  })

  it('posts nothing and does not throw when send rejects', async () => {
    const h = harness(() => Promise.reject(new Error('no worker')))
    await expect(handleConnectMessage(grant(), h.deps)).resolves.toBeUndefined()
    expect(h.posted).toEqual([])
  })

  it('ignores a message whose source is not this window', async () => {
    const h = harness()
    await handleConnectMessage(grant({ source: { tag: 'an iframe' } }), h.deps)
    expect(h.sent).toEqual([])
    expect(h.posted).toEqual([])
  })

  it('ignores a message posted from another origin', async () => {
    const h = harness()
    await handleConnectMessage(grant({ origin: 'https://evil.example' }), h.deps)
    expect(h.sent).toEqual([])
    expect(h.posted).toEqual([])
  })

  it('ignores its own ack echoing back', async () => {
    const h = harness()
    await handleConnectMessage(
      grant({ data: { source: 'varic-extension-connected', account: 'ada@example' } }),
      h.deps,
    )
    expect(h.sent).toEqual([])
    expect(h.posted).toEqual([])
  })

  it('ignores a grant with a missing or empty token', async () => {
    const h = harness()
    await handleConnectMessage(grant({ data: { source: 'varic-extension-connect', token: '' } }), h.deps)
    await handleConnectMessage(grant({ data: { source: 'varic-extension-connect' } }), h.deps)
    await handleConnectMessage(grant({ data: null }), h.deps)
    expect(h.sent).toEqual([])
    expect(h.posted).toEqual([])
  })

  it('does nothing on a page with no real origin', async () => {
    const h = harness({ ok: true }, { here: 'null' })
    await handleConnectMessage(grant({ origin: 'null' }), h.deps)
    expect(h.sent).toEqual([])
    expect(h.posted).toEqual([])
  })

  it('leaves the server check to the worker: any page may forward, only the worker decides', async () => {
    const h = harness({ ok: false, error: 'not_allowed' }, { here: 'https://shop.example' })
    await handleConnectMessage(grant({ origin: 'https://shop.example' }), h.deps)
    expect(h.sent).toHaveLength(1)
    expect(h.posted).toEqual([])
  })
})
