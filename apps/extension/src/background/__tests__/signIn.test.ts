import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authStatus } from '../auth'
import { begin, cancel, signInState } from '../signIn'

vi.mock('../auth', () => ({ authStatus: vi.fn() }))

/**
 * The login tab STAYS OPEN once the token arrives. The page it shows is now the designer's
 * way to open or download the desktop app (docs/private/EXTENSION_HANDOFF_PLAN.md), so a worker
 * that closed it on success would be taking away the screen that tells them what to do next.
 */

const APP = 'https://app.test'
const POLL_MS = 2000

type Tabs = { create: ReturnType<typeof vi.fn>; remove: ReturnType<typeof vi.fn> }

function stubTabs(): Tabs {
  const tabs: Tabs = {
    create: vi.fn(async () => ({ id: 7 })),
    remove: vi.fn(async () => undefined),
  }
  ;(globalThis as unknown as { chrome: unknown }).chrome = { tabs }
  return tabs
}

const signedOut = { signed_in: false }
const signedIn = { signed_in: true, account: 'd@x.com' }

beforeEach(() => {
  vi.useFakeTimers()
  cancel()
})

afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

describe('begin', () => {
  it('with no server chosen, opens nothing and says to choose one (R730)', async () => {
    const tabs = stubTabs()
    expect(await begin('')).toEqual({ phase: 'failed', reason: 'Choose your Varic server first.' })
    expect(tabs.create).not.toHaveBeenCalled()
  })

  it('opens the connect page once, resolves when a token arrives, and leaves the tab open', async () => {
    const tabs = stubTabs()
    vi.mocked(authStatus)
      .mockResolvedValueOnce(signedOut)
      .mockResolvedValueOnce(signedOut)
      .mockResolvedValue(signedIn)

    const settled = begin(APP)
    await vi.advanceTimersByTimeAsync(POLL_MS * 2)

    expect(await settled).toEqual({ phase: 'signed_in', account: 'd@x.com' })
    expect(signInState()).toEqual({ phase: 'signed_in', account: 'd@x.com' })
    expect(tabs.create).toHaveBeenCalledTimes(1)
    expect(tabs.create).toHaveBeenCalledWith({ url: `${APP}/extension/connect`, active: true })
    expect(tabs.remove).not.toHaveBeenCalled()
  })

  it('an attempt cancelled mid-wait resolves without touching state', async () => {
    stubTabs()
    vi.mocked(authStatus).mockResolvedValueOnce(signedOut).mockResolvedValue(signedIn)

    const older = begin(APP)
    await vi.advanceTimersByTimeAsync(0)
    cancel()
    await vi.advanceTimersByTimeAsync(POLL_MS)

    expect(await older).toEqual({ phase: 'idle' })
    expect(signInState()).toEqual({ phase: 'idle' })
    // The signed-in answer was never even asked for: the poll stopped the moment it saw a
    // newer attempt, rather than overwriting that attempt's state with a stale result.
    expect(authStatus).toHaveBeenCalledTimes(1)
  })
})
