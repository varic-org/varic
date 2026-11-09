import { afterEach, describe, expect, it, vi } from 'vitest'
import { NO_RECEIVER, NO_TAB, buildOnActiveTab } from '../buildAction'

type ChromeStub = {
  tabs: {
    query: () => Promise<Array<{ id?: number }>>
    sendMessage: (tabId: number, message: unknown) => Promise<unknown>
  }
}

function stubChrome(stub: ChromeStub) {
  ;(globalThis as unknown as { chrome: ChromeStub }).chrome = stub
}

afterEach(() => {
  delete (globalThis as unknown as { chrome?: ChromeStub }).chrome
})

describe('pressing Build', () => {
  it('reports the accepted build id', async () => {
    stubChrome({
      tabs: {
        query: async () => [{ id: 7 }],
        sendMessage: async () => ({ ok: true, build_id: 'bld_9', warnings: [] }),
      },
    })
    expect((await buildOnActiveTab()).line).toBe('Accepted — bld_9')
  })

  it('shows the backend\'s own sentence, not the status code', async () => {
    // THE REGRESSION. Every 4xx on these routes carries a `detail` written for a human, and
    // this line used to print `Failed: http_400` and discard all of it — so the careful
    // message naming the actual limit and the actual fix reached nobody.
    stubChrome({
      tabs: {
        query: async () => [{ id: 7 }],
        sendMessage: async () => ({
          ok: false,
          error: 'http_400',
          detail: 'This capture covers 11 pages; the limit is 10.',
          retryable: false,
        }),
      },
    })
    expect((await buildOnActiveTab()).line).toBe(
      'This capture covers 11 pages; the limit is 10. (http_400)',
    )
  })

  it('falls back to the code when there is no sentence', async () => {
    // The panel and the worker are separately loaded bundles: a reply may come from a
    // worker built before `detail` existed. Rendering "undefined" at a designer is worse
    // than rendering a code.
    stubChrome({
      tabs: {
        query: async () => [{ id: 7 }],
        sendMessage: async () => ({ ok: false, error: 'http_403', retryable: false }),
      },
    })
    expect((await buildOnActiveTab()).line).toBe('Failed: http_403')
  })

  it('shows what the backend disagreed with on a build it accepted', async () => {
    // Warnings arrive on a 202 and were dropped on arrival — typed as string[], rendered
    // nowhere. An unknown capture mode going unnoticed for weeks is the cost of that.
    stubChrome({
      tabs: {
        query: async () => [{ id: 7 }],
        sendMessage: async () => ({
          ok: true,
          build_id: 'bld_9',
          warnings: [
            { code: 'unknown_mode', detail: 'stored and carried, not interpreted' },
            { code: 'unknown_field' },
          ],
        }),
      },
    })
    expect((await buildOnActiveTab()).line).toBe(
      'Accepted — bld_9 · stored and carried, not interpreted (+1 more)',
    )
  })

  // THE REGRESSION. A tab with no content script — every tab that was already open when the
  // extension was installed or reloaded, plus chrome:// pages and the PDF viewer — makes
  // chrome.tabs.sendMessage REJECT. Unhandled, the panel sat on "Building…" with a disabled
  // button forever; the only way out was closing the popup. It is the most common first-run
  // experience a freshly installed extension has.
  it('ends in something to press when no content script is listening', async () => {
    const sendMessage = vi.fn(async () => {
      throw new Error('Could not establish connection. Receiving end does not exist.')
    })
    stubChrome({ tabs: { query: async () => [{ id: 7 }], sendMessage } })
    const line = (await buildOnActiveTab()).line
    expect(sendMessage).toHaveBeenCalled()
    expect(line).toBe(NO_RECEIVER)
    // It must NOT tell the designer to reload the page: ensureContentScript already injects
    // into a tab that predates the extension, so this line is now only reached on a tab
    // Chrome forbids entirely, where reloading changes nothing.
    expect(line).not.toMatch(/[Rr]eload/)
    expect(line).toMatch(/open the site you want to mark up/)
  })

  it('says so when there is no active tab', async () => {
    stubChrome({
      tabs: {
        query: async () => [],
        sendMessage: async () => {
          throw new Error('unreachable')
        },
      },
    })
    expect((await buildOnActiveTab()).line).toBe(NO_TAB)
  })
})
