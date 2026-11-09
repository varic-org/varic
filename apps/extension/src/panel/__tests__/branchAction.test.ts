import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createBranchPicker } from '../branchAction'
import type { BranchesResult } from '../../types/messages'
import type { SiteState } from '../siteNotice'

/**
 * The picker's state machine, driven from Node with both message hops stubbed.
 *
 * TWO HOPS, and they go to different places on purpose. The LIST is bearer-authenticated, so
 * it is fetched by the service worker (`chrome.runtime`) — the panel never holds the token.
 * The CHOICE goes to the content script (`chrome.tabs`), because the packet is built there and
 * the value the panel draws must be the value the packet will carry.
 */
const CONNECTED: SiteState = {
  kind: 'connected',
  repo: 'acme/web-app',
  project: 'Acme Marketing',
  branch: 'main',
  host: 'acme.com',
}
const ORIGIN = 'https://acme.com'
const LIST: BranchesResult = {
  ok: true,
  branches: ['main', 'develop', 'release/2.0'],
  default_branch: 'main',
  truncated: false,
  query: '',
  match: 'all',
  total: 0,
}
const DEAD: BranchesResult = {
  ok: false,
  error: 'network_unreachable',
  detail: 'Could not reach Varic.',
}

let toWorker: ReturnType<typeof vi.fn>
let toTab: ReturnType<typeof vi.fn>
let query: ReturnType<typeof vi.fn>
let repaint: ReturnType<typeof vi.fn>

beforeEach(() => {
  toWorker = vi.fn().mockResolvedValue(LIST)
  toTab = vi.fn().mockResolvedValue({ ok: true })
  query = vi.fn().mockResolvedValue([{ id: 7 }])
  repaint = vi.fn()
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    runtime: { sendMessage: toWorker },
    tabs: { query, sendMessage: toTab },
    scripting: { executeScript: vi.fn() },
  }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

const flush = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0))

describe('opening the picker', () => {
  it('starts shut, and shows whatever the draft says is chosen', () => {
    const picker = createBranchPicker(repaint)
    // toMatchObject, not toEqual: the pick also carries the filter text and the callback the
    // sheet forwards keystrokes to, neither of which this test is about.
    expect(picker.at(CONNECTED, ORIGIN, 'develop')).toMatchObject({
      chosen: 'develop',
      list: { kind: 'closed' },
    })
  })

  it('asks the WORKER for the list, with the origin the site lookup uses', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(toWorker).toHaveBeenCalledWith({ kind: 'branches', origin: ORIGIN, q: '' })
  })

  it('draws "reading" first and the real list when it lands', async () => {
    let settle: (value: BranchesResult) => void = () => undefined
    toWorker.mockReturnValue(new Promise<BranchesResult>((resolve) => (settle = resolve)))
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    expect(picker.at(CONNECTED, ORIGIN, '').list).toEqual({ kind: 'loading' })
    settle(LIST)
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list).toEqual({
      kind: 'ready',
      branches: ['main', 'develop', 'release/2.0'],
      truncated: false,
    })
    // The reply arrives long after the press; nothing repaints the panel but this.
    expect(repaint).toHaveBeenCalled()
  })

  /**
   * THE REGRESSION THIS TEST WAS ADDED FOR, found by driving a real Chrome. Opening the picker
   * a SECOND time flipped a boolean and drew nothing: `panel.ts` writes only the status line
   * after an act, and the only other repaint in this module is a list ARRIVING — which does
   * not happen when the list is already cached. Every unit test here passed, because they all
   * asked the module for its state instead of asking whether anything was painted.
   */
  it('repaints on the press itself, not only when a list arrives', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    repaint.mockClear()
    await picker.act('branch')
    expect(repaint).toHaveBeenCalled()
    repaint.mockClear()
    // The second open re-asks (see below) and still repaints on the press itself, rather
    // than leaving the sheet blank until the answer lands.
    await picker.act('branch')
    expect(repaint).toHaveBeenCalled()
  })

  it('pressing change again shuts it', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    await picker.act('branch')
    expect(picker.at(CONNECTED, ORIGIN, '').list).toEqual({ kind: 'closed' })
  })

  /**
   * A NON-200 IS NOT AN EMPTY REPO. `siteAction.settle` draws the same line for the same
   * reason: an empty list is a claim about the repository, and a failure is a claim about us.
   */
  it('a refusal becomes "could not read", carrying the server’s own sentence', async () => {
    toWorker.mockResolvedValue(DEAD)
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list).toEqual({
      kind: 'failed',
      detail: 'Could not reach Varic.',
    })
  })

  it('a rejected message hop is a failure too, never a silent empty list', async () => {
    toWorker.mockRejectedValue(new Error('worker asleep'))
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('failed')
  })

  /**
   * THE LIST IS RE-ASKED ON EVERY OPEN, and this test used to assert the opposite.
   *
   * It was written as "read once and reused while the panel stays on the tab", which is what
   * the code did — and it defeated the route's whole design. `extension_branches` passes
   * `refresh=True` and says why in its own source: "A picker that cannot see a branch made a
   * minute ago is the reason people stop trusting pickers." Serving the first answer for the
   * life of the panel document meant cutting a branch and reopening the sheet still could not
   * see it; only navigating to a different origin ever re-asked.
   */
  it('re-asks on every open, because the route is built to be asked live', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    await picker.act('branch') // shuts
    await picker.act('branch') // opens again — and asks again
    await flush()
    expect(toWorker).toHaveBeenCalledTimes(2)
  })

  it('shows "reading" rather than the previous answer while it re-asks', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('ready')

    // HELD IN FLIGHT, because that is the state under test. With the default instant-resolving
    // mock the re-ask completes inside `act`'s own await and the answer is already back, which
    // says nothing about what the designer sees while the network is out.
    let release = (_: BranchesResult) => {}
    toWorker.mockImplementation(() => new Promise<BranchesResult>((r) => (release = r)))
    await picker.act('branch') // shuts
    await picker.act('branch') // opens; the stale rows must not be pressable

    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('loading')
    release(LIST)
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('ready')
  })

  it('does not stack a second request while one is already out', async () => {
    toWorker.mockImplementation(() => new Promise<BranchesResult>(() => {}))
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch') // opens, asks — and the answer never comes
    await picker.act('branch') // shuts
    await picker.act('branch') // opens again while the first is still out
    await flush()
    expect(toWorker).toHaveBeenCalledTimes(1)
  })

  /**
   * A SUPERSEDED REPLY MUST NOT CLEAR THE FLAG THE LIVE LOAD IS HOLDING.
   *
   * `asking` was a bare boolean, so the first origin's answer landing after a switch cleared
   * it while the second origin's request was still out. The `!asking` guard in `act` then let
   * a SECOND request through to `/extension/branches/` — a route that deliberately bypasses
   * its 5-minute cache and hits GitHub live, up to 3 pages — and whichever of the two landed
   * last won, regardless of which was asked for last.
   */
  it('a stale reply does not open the door to a duplicate live request', async () => {
    const releases: ((r: BranchesResult) => void)[] = []
    toWorker.mockImplementation(() => new Promise<BranchesResult>((r) => releases.push(r)))
    const picker = createBranchPicker(repaint)

    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch') // first origin's request goes out
    const OTHER = 'https://beta.acme.com'
    picker.at(CONNECTED, OTHER, '')
    await picker.act('branch') // second origin's request goes out
    expect(toWorker).toHaveBeenCalledTimes(2)

    releases[0](LIST) // the FIRST, now superseded, finally answers
    await flush()

    // It must neither fill the second origin's picker nor free the flag it does not hold.
    expect(picker.at(CONNECTED, OTHER, '').list.kind).toBe('loading')
    await picker.act('branch') // shut
    await picker.act('branch') // open again — the live load is still out
    await flush()
    expect(toWorker).toHaveBeenCalledTimes(2)
  })

  /**
   * THE IN-FLIGHT FLAG IS CLEARED WHEN THE IDENTITY CHANGES, and without this the picker
   * hangs. `asking` was left set across the switch, so the guard above skipped the second
   * origin's load and the first origin's reply then returned early without filling or
   * repainting: "Reading the branches…" forever, no request pending, recoverable only by
   * closing the panel. The window is wide because the route bypasses its cache and hits
   * GitHub live.
   */
  it('a switch made mid-flight still asks for the new origin', async () => {
    toWorker.mockImplementation(() => new Promise<BranchesResult>(() => {}))
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch') // out, and never answered
    expect(toWorker).toHaveBeenCalledTimes(1)

    const OTHER = 'https://beta.acme.com'
    picker.at(CONNECTED, OTHER, '')
    toWorker.mockResolvedValue(LIST)
    await picker.act('branch')
    await flush()

    expect(toWorker).toHaveBeenCalledTimes(2)
    expect(toWorker.mock.calls[1][0]).toMatchObject({ kind: 'branches', origin: OTHER })
    expect(picker.at(CONNECTED, OTHER, '').list.kind).toBe('ready')
  })

  /**
   * The extension's identity can change with NO sign-out — the connect page mints a token on
   * every visit and the worker overwrites the stored one. Side panels are per window, so a
   * panel left open in another window keeps running across the swap. Keyed on origin alone,
   * it went on listing the previous account's repository, and every row is a control that
   * stamps `user_selected` on the branch it names.
   */
  it('drops the list when the account behind the same origin changes', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('ready')

    const OTHER_ACCOUNT: SiteState = { ...CONNECTED, repo: 'other/web-app', project: 'Other Co' }
    expect(picker.at(OTHER_ACCOUNT, ORIGIN, '').list.kind).toBe('closed')
  })

  it('but a FAILED one is asked again on the next open — the retry is the whole fix', async () => {
    toWorker.mockResolvedValue(DEAD)
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    await picker.act('branch')
    toWorker.mockResolvedValue(LIST)
    await picker.act('branch')
    await flush()
    expect(toWorker).toHaveBeenCalledTimes(2)
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('ready')
  })
})

describe('choosing a branch', () => {
  it('sends the name to the CONTENT SCRIPT, which is what builds the packet', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch:release/2.0')
    expect(toTab).toHaveBeenCalledWith(7, { kind: 'branch-choose', branch: 'release/2.0' })
  })

  it('says what will happen, naming both the choice and what it is not', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    const line = await picker.act('branch:release/2.0')
    expect(line).toContain('release/2.0')
    expect(line).toContain('main')
  })

  it('shuts the picker, because the question has been answered', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    repaint.mockClear()
    await picker.act('branch:develop')
    expect(picker.at(CONNECTED, ORIGIN, 'develop').list).toEqual({ kind: 'closed' })
    // Shut on screen, not only in this module — same defect as the open above.
    expect(repaint).toHaveBeenCalled()
  })

  /**
   * THE PANEL DOES NOT REMEMBER THE ANSWER. It asks the page on the next repaint, like it does
   * for the mark list and the origin — one source of truth, and it is the one that will build
   * the packet. A panel holding its own copy is a panel that can disagree with the packet.
   */
  it('keeps no copy of the choice — the next draft read is what it draws', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch:release/2.0')
    expect(picker.at(CONNECTED, ORIGIN, '').chosen).toBe('')
    expect(picker.at(CONNECTED, ORIGIN, 'release/2.0').chosen).toBe('release/2.0')
  })

  it('a tab that cannot receive it reports the problem instead of claiming success', async () => {
    toTab.mockRejectedValue(new Error('Could not establish connection.'))
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    const line = await picker.act('branch:develop')
    expect(line).toContain('Varic cannot run on this tab')
  })
})

describe('what the picker refuses to claim', () => {
  it('leaves every other card control alone', async () => {
    const picker = createBranchPicker(repaint)
    expect(await picker.act('connect')).toBeNull()
    expect(await picker.act('back')).toBeNull()
    expect(await picker.act('clear')).toBeNull()
    expect(toWorker).not.toHaveBeenCalled()
    expect(toTab).not.toHaveBeenCalled()
  })

  /**
   * A BRANCH PICKED FOR STAGING MUST NEVER RIDE A BUILD MADE ON PROD. The choice itself lives
   * in the page and dies with the document, so the origin cannot carry it; what CAN leak is
   * this module's cached list, and an open picker listing the previous site's branches is an
   * invitation to press one of them.
   */
  it('drops the list and shuts when the tab moves to another origin', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').list.kind).toBe('ready')
    const moved = picker.at({ ...CONNECTED, host: 'staging.acme.com' }, 'https://staging.acme.com', '')
    expect(moved.list).toEqual({ kind: 'closed' })
    await picker.act('branch')
    await flush()
    expect(toWorker).toHaveBeenLastCalledWith({
      kind: 'branches',
      origin: 'https://staging.acme.com',
      q: '',
    })
  })

  it('shuts when the site stops being one we can build to', async () => {
    const picker = createBranchPicker(repaint)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch')
    await flush()
    const gone = picker.at({ kind: 'unconnected', host: 'acme.com', origin: ORIGIN }, ORIGIN, '')
    expect(gone.list).toEqual({ kind: 'closed' })
  })

  it('will not open on a site it cannot name a repo for', async () => {
    const picker = createBranchPicker(repaint)
    picker.at({ kind: 'checking' }, ORIGIN, '')
    expect(await picker.act('branch')).toBe('')
    expect(toWorker).not.toHaveBeenCalled()
  })
})
