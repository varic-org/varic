import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPanelAuth } from '../panelAuth'
import type { PanelView } from '../panelView'

/**
 * The auth pair, driven directly — which is the point of it living outside `panel.ts`.
 *
 * Both defects below shipped because this logic sat in a module that registers chrome and
 * window listeners at import time, so the only guard available was a regex over its source.
 */
let send: ReturnType<typeof vi.fn>
let status: [string, string | undefined][]
let painted: unknown[]
let modes: ReturnType<typeof vi.fn>
let list: ReturnType<typeof vi.fn>

function harness() {
  status = []
  painted = []
  modes = vi.fn()
  list = vi.fn().mockResolvedValue(undefined)
  const view = {
    status: (line: string, tone?: 'bad') => status.push([line, tone]),
    auth: (state: unknown) => painted.push(state),
  } as unknown as PanelView
  return createPanelAuth({ view, modes, list: () => list() })
}

beforeEach(() => {
  send = vi.fn().mockResolvedValue({ signed_in: true, account: 'user@example.com' })
  ;(globalThis as unknown as { chrome: unknown }).chrome = { runtime: { sendMessage: send } }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

describe('reading who we are', () => {
  it('reports the account the worker gave it', async () => {
    const auth = harness()
    await auth.refresh()

    expect(auth.signedIn()).toBe(true)
    expect(auth.account()).toBe('user@example.com')
  })

  it('repaints the mode row and re-reads the list', async () => {
    const auth = harness()
    await auth.refresh()

    // Arming is NOT gated on sign-in — the draft lives in the worker and survives the round
    // trip, so the old "gate everything together" rule was dropped deliberately.
    expect(modes).toHaveBeenCalled()
    expect(list).toHaveBeenCalled()
  })

  it('says nothing on a quiet refresh, which is what a re-read is', async () => {
    const auth = harness()
    await auth.refresh(true)

    expect(status).toEqual([])
    expect(painted.length).toBe(1)
  })
})

/**
 * A REJECTED SEND MUST NOT LEAVE A DEAD PANEL.
 *
 * `chrome.runtime.sendMessage` rejects on "Extension context invalidated" (an extension
 * reload under a docked panel) and on "Could not establish connection". Bare on the boot
 * path, `modes()` never ran, so every mode button kept the `disabled` it ships with and the
 * status line stayed on "Checking sign-in…" — with no way back, because a docked panel
 * cannot be closed and reopened.
 */
describe('when the worker cannot be reached', () => {
  it('resolves as signed out rather than rejecting', async () => {
    send.mockRejectedValue(new Error('Extension context invalidated.'))
    const auth = harness()

    await expect(auth.refresh()).resolves.toBeUndefined()
    expect(auth.signedIn()).toBe(false)
  })

  it('still repaints the modes, so the panel is not left disabled', async () => {
    send.mockRejectedValue(new Error('Could not establish connection.'))
    const auth = harness()
    await auth.refresh()

    expect(modes).toHaveBeenCalled()
    expect(list).toHaveBeenCalled()
  })

  it('re-enables the sign-in button when the sign-in hop rejects', async () => {
    send.mockResolvedValueOnce({ signed_in: false })
    const auth = harness()
    await auth.refresh()
    painted.length = 0
    send.mockRejectedValue(new Error('Could not establish connection.'))

    await expect(auth.toggle()).resolves.toBeUndefined()
    // `busy: true` is painted first and only the refresh clears it; a thrown promise skipped
    // that, leaving the one control that works when signed out dead.
    expect(painted[0]).toEqual({ signedIn: false, busy: true })
    expect(painted[painted.length - 1]).toEqual({ signedIn: false, account: undefined })
    expect(status[status.length - 1][1]).toBe('bad')
  })

  it('does not strand the panel when signing out fails', async () => {
    const auth = harness()
    await auth.refresh()
    send.mockRejectedValue(new Error('Extension context invalidated.'))

    await expect(auth.toggle()).resolves.toBeUndefined()
    // The refresh that follows reads what the worker actually holds, so the panel describes
    // the real state rather than the one it hoped for.
    expect(auth.signedIn()).toBe(false)
  })
})

describe('signing in', () => {
  it('reports the new account on the status line', async () => {
    send.mockResolvedValueOnce({ signed_in: false })
    const auth = harness()
    await auth.refresh()
    send.mockResolvedValueOnce({ signed_in: true })
    send.mockResolvedValueOnce({ signed_in: true, account: 'user@example.com' })

    await auth.toggle()
    expect(status[status.length - 1][0]).toContain('user@example.com')
  })

  it('keeps the marks when signing in does not finish', async () => {
    send.mockResolvedValueOnce({ signed_in: false })
    const auth = harness()
    await auth.refresh()
    send.mockResolvedValueOnce({ signed_in: false, reason: 'You closed the tab.' })
    send.mockResolvedValueOnce({ signed_in: false })

    await auth.toggle()
    expect(status[status.length - 1]).toEqual(['You closed the tab.', 'bad'])
  })
})
