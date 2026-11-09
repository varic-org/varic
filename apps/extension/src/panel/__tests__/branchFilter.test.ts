import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MAX_FILTER, createBranchPicker } from '../branchAction'
import { sheetRows } from '../branchNotice'
import type { BranchPicker } from '../branchAction'
import type { BranchList, BranchRemote } from '../branchNotice'
import type { BranchesResult } from '../../types/messages'
import type { SiteState } from '../siteNotice'

/**
 * SERVER-SIDE BRANCH FILTERING: the debounced request, and what comes back from it.
 *
 * IN ITS OWN FILE because branchAction.test.ts (394) and branchNotice.test.ts (351) are both
 * near the 500-line wall `check_file_size.py` enforces — and that wall is why the SENTENCES
 * this feature earns live next door in branchMessage.test.ts rather than here.
 *
 * WHAT IT IS ACTUALLY GUARDING. The picker loads the first 300 branches; a real repo has
 * thousands, so the designer's branch is very unlikely to be in there and no client-side
 * filter can reach it. What was typed therefore goes to the server, which searches EVERY
 * branch for it as a substring — the same question the local filter asks of the page it holds.
 * The moment a reply can change the rows without a keystroke, three things that used to be
 * safe stop being: the keyboard cursor (an index into the DOM), the zero-match sentence (which
 * claimed a loaded count was the repo total), and the assumption that a keystroke is free.
 */
const CONNECTED: SiteState = {
  kind: 'connected',
  repo: 'acme/web-app',
  project: 'Acme Marketing',
  branch: 'main',
  host: 'acme.com',
}
const ORIGIN = 'https://acme.com'
/** The unfiltered page. `match: 'all'` is what the route answers when `q` is empty. */
const PAGE_REPLY: BranchesResult = {
  ok: true,
  branches: ['main', 'develop', 'feat/login', 'feat/logout', 'release/2.0'],
  default_branch: 'main',
  truncated: false,
  query: '',
  match: 'all',
  total: 0,
}
/** A search answer. `query` is the server's echo of what produced it, `match` says which
 * question it answered, and `total` is the EXACT match count over the whole repository. */
const hits = (query: string, branches: string[], total = branches.length): BranchesResult => ({
  ok: true,
  branches,
  default_branch: 'main',
  truncated: branches.length < total,
  query,
  match: 'substring',
  total,
})

let toWorker: ReturnType<typeof vi.fn>
let repaint: ReturnType<typeof vi.fn>

beforeEach(() => {
  toWorker = vi.fn().mockResolvedValue(PAGE_REPLY)
  repaint = vi.fn()
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    runtime: { sendMessage: toWorker },
    tabs: { query: vi.fn().mockResolvedValue([{ id: 7 }]), sendMessage: vi.fn() },
  }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

const flush = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0))

/**
 * A HAND CLOCK for the debounce — a timer table, a pump, and an accessor that proves nothing
 * is armed. Copied from devtools/autoCapture.test.ts, which is this package's established
 * seam, and deliberately NOT `vi.useFakeTimers()`: there is none anywhere in apps/extension,
 * and `flush` above needs a real `setTimeout(0)` to drain the promise hops.
 *
 * Only one debounce is ever armed, so this pump does not need to order by time — `pending()`
 * is what a test asserts on when the answer is "nothing was scheduled at all".
 */
function clock() {
  let seq = 0
  const timers = new Map<number, () => void>()
  return {
    deps: {
      filterMs: 200,
      schedule: (fn: () => void) => {
        const id = seq + 1
        seq = id
        timers.set(id, fn)
        return id
      },
      cancel: (id: unknown) => {
        timers.delete(id as number)
      },
    },
    pending: () => timers.size,
    /** Run whatever is armed, as the real clock would when the quiet time is up. */
    fire: () => {
      const armed = [...timers.values()]
      timers.clear()
      for (const fn of armed) fn()
    },
  }
}

/** An open picker over a loaded page, which is the state every filter test starts from. */
async function opened(deps: ReturnType<typeof clock>['deps']): Promise<BranchPicker> {
  const picker = createBranchPicker(repaint, deps)
  picker.at(CONNECTED, ORIGIN, '')
  await picker.act('branch')
  await flush()
  return picker
}

const type = (picker: BranchPicker, text: string): void =>
  picker.at(CONNECTED, ORIGIN, '').onFilter(text)

const listOf = (picker: BranchPicker): BranchList => picker.at(CONNECTED, ORIGIN, '').list

const remoteOf = (picker: BranchPicker): BranchRemote | undefined => {
  const list = listOf(picker)
  return list.kind === 'ready' ? list.remote : undefined
}

describe('the debounce', () => {
  it('a burst of keystrokes buys ONE request, not one per letter', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    expect(toWorker).toHaveBeenCalledTimes(1) // the unfiltered page

    for (const text of ['f', 'fe', 'fea', 'feat']) type(picker, text)
    // ONE armed timer, not four. Each keystroke cancels the last.
    expect(c.pending()).toBe(1)
    expect(toWorker).toHaveBeenCalledTimes(1)

    c.fire()
    await flush()
    expect(toWorker).toHaveBeenCalledTimes(2)
    expect(toWorker).toHaveBeenLastCalledWith({ kind: 'branches', origin: ORIGIN, q: 'feat' })
    expect(c.pending()).toBe(0)
  })

  it('says it is searching while the request is out', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, 'feat')
    expect(remoteOf(picker)).toEqual({ kind: 'searching', query: 'feat' })
  })

  /**
   * EVERY KEYSTROKE PAINTS, and this is not a nicety. The sheet keeps no filter text of its
   * own any more — it renders from `pick.filter` — so a keystroke that does not repaint is a
   * letter that never reaches the screen. Exactly the defect branchAction.test.ts's
   * "repaints on the press itself" regression was written for, one surface further in.
   */
  it('paints on the keystroke itself, not only when the answer lands', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    repaint.mockClear()
    type(picker, 'f')
    expect(repaint).toHaveBeenCalledTimes(1)
    type(picker, 'fe')
    expect(repaint).toHaveBeenCalledTimes(2)
  })

  it('an emptied filter drops the remote answer and asks nothing', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, 'feat')
    type(picker, '')
    expect(c.pending()).toBe(0)
    expect(remoteOf(picker)).toBeUndefined()
    expect(toWorker).toHaveBeenCalledTimes(1)
  })

  it('a filter of nothing but spaces is an empty filter', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, '   ')
    expect(c.pending()).toBe(0)
    expect(toWorker).toHaveBeenCalledTimes(1)
  })

  /**
   * CLOSING CANCELS IT. Nothing used to, so the last keystroke before a close armed a request
   * that fired into a torn-down sheet — and `drawRows` wrote its memo BEFORE bailing on a
   * missing `#bsRows`, so that reply also poisoned the memo and skipped the next legitimate
   * render of the same HTML.
   */
  it('closing the picker cancels the armed search', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, 'feat')
    expect(c.pending()).toBe(1)
    await picker.act('branch') // shuts
    expect(c.pending()).toBe(0)
  })

  it('and a reply that lands after the close paints nothing', async () => {
    const c = clock()
    let release = (_: BranchesResult) => {}
    const picker = await opened(c.deps)
    toWorker.mockImplementation(() => new Promise<BranchesResult>((r) => (release = r)))
    type(picker, 'feat')
    c.fire()
    await picker.act('branch') // shuts while the search is out
    repaint.mockClear()
    release(hits('feat', ['feat/login']))
    await flush()
    expect(repaint).not.toHaveBeenCalled()
  })

  it('reopening starts with an empty filter, not the last one', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, 'feat')
    await picker.act('branch') // shuts
    await picker.act('branch') // opens again
    await flush()
    expect(picker.at(CONNECTED, ORIGIN, '').filter).toBe('')
    expect(remoteOf(picker)).toBeUndefined()
  })

  /**
   * A SUPERSEDED SEARCH CHANGES NOTHING. `remote` names the only query anyone is still
   * waiting for, so an older reply finds its question gone. Asserted on the PAINT as well as
   * the state: a stale reply that repaints is a stale reply on screen.
   */
  it('a superseded search changes nothing when it finally answers', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    const releases: ((r: BranchesResult) => void)[] = []
    toWorker.mockImplementation(() => new Promise<BranchesResult>((r) => releases.push(r)))

    type(picker, 'feat')
    c.fire()
    type(picker, 'release')
    c.fire()
    expect(releases).toHaveLength(2)

    repaint.mockClear()
    releases[0](hits('feat', ['feat/login', 'feat/logout']))
    await flush()
    expect(repaint).not.toHaveBeenCalled()
    expect(remoteOf(picker)).toEqual({ kind: 'searching', query: 'release' })

    releases[1](hits('release', ['release/2.0']))
    await flush()
    expect(remoteOf(picker)).toEqual({
      kind: 'landed',
      query: 'release',
      branches: ['release/2.0'],
      total: 1,
    })
  })

  /**
   * THE COUNTER BELONGS TO THE PAGE LOAD, and a search must not claim it.
   *
   * `gen` is bumped by the list load and by the identity change that invalidates one. Had the
   * search bumped it too, a designer typing while the first 300 were still in flight would
   * orphan that load: its reply dropped at `mine !== gen`, `asking` left set, and the sheet
   * stuck on "Reading the branches…" with nothing pending and no way back but closing the
   * panel. That is the exact hang branchAction.test.ts's "a switch made mid-flight" guards on
   * the other axis, and typing during a load is not an edge case — the route bypasses its
   * cache and calls GitHub live, up to three pages.
   */
  it('a search does not orphan the page load it is racing', async () => {
    const c = clock()
    const releases: ((r: BranchesResult) => void)[] = []
    toWorker.mockImplementation(() => new Promise<BranchesResult>((r) => releases.push(r)))
    const picker = createBranchPicker(repaint, c.deps)
    picker.at(CONNECTED, ORIGIN, '')
    await picker.act('branch') // the page load goes out and stays out
    expect(listOf(picker).kind).toBe('loading')

    type(picker, 'feat')
    c.fire() // the search goes out too
    expect(releases).toHaveLength(2)

    releases[0](PAGE_REPLY) // the page finally lands
    await flush()
    expect(listOf(picker).kind).toBe('ready')

    releases[1](hits('feat', ['feat/login']))
    await flush()
    expect(remoteOf(picker)).toMatchObject({ kind: 'landed', branches: ['feat/login'] })
  })

  it('a refused search is a failed SEARCH, and does not touch the loaded list', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    toWorker.mockResolvedValue({ ok: false, error: 'http_502', detail: 'GitHub did not answer.' })
    type(picker, 'feat')
    c.fire()
    await flush()
    expect(remoteOf(picker)).toEqual({
      kind: 'failed',
      query: 'feat',
      detail: 'GitHub did not answer.',
    })
    expect(listOf(picker)).toMatchObject({ kind: 'ready', branches: PAGE_REPLY.branches })
  })

  /**
   * ASKED FOR A SEARCH AND TOLD `all`. A server that ignores `q` answers the unfiltered page,
   * and drawing that as a search result would list every branch in the repo as a match for
   * whatever was typed. `match` exists to make that case detectable, which is why it is not a
   * bool and not inferred from `query` — and a search that did not happen is a FAILED one, so
   * the local preview stays on screen beside a sentence saying the search is what broke.
   */
  it('will not read an unfiltered page as a search answer', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    toWorker.mockResolvedValue({ ...PAGE_REPLY, query: 'feat' })
    type(picker, 'feat')
    c.fire()
    await flush()
    expect(remoteOf(picker)).toMatchObject({ kind: 'failed', query: 'feat' })
    const html = sheetRows(listOf(picker), 'main', '', 'feat')
    expect(html).toContain("Couldn't search all branches")
    expect(html).toContain('data-site-act="branch:feat/login"')
  })

  /**
   * `total` OFF THE WIRE, ALL THE WAY TO THE SENTENCE. It is the field the whole copy rewrite
   * turns on: the exact match count for the repository, which no page of results could ever
   * imply. Asserted through `sheetRows` rather than on the state alone, because a `total` the
   * picker holds and never renders is a `total` that fixed nothing.
   */
  it('carries the exact match count from the wire into the copy', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    toWorker.mockResolvedValue(hits('feat', ['feat/a', 'feat/b'], 40))
    type(picker, 'feat')
    c.fire()
    await flush()
    expect(remoteOf(picker)).toMatchObject({ kind: 'landed', total: 40 })
    expect(sheetRows(listOf(picker), 'main', '', 'feat')).toContain(
      'Showing 2 of 40 matches — narrow the filter.',
    )
  })

  /** AND ZERO IS A FULL STOP, because it is the whole repository's count and not a page's. */
  it('draws an exact zero as one sentence with no numbers in it', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    toWorker.mockResolvedValue(hits('zzq', [], 0))
    type(picker, 'zzq')
    c.fire()
    await flush()
    const html = sheetRows(listOf(picker), 'main', '', 'zzq')
    expect(html).toContain('No branch matches “zzq”.')
    expect(html).not.toContain('this repo has')
  })

  /**
   * THE ECHO IS THE ATTRIBUTION. Two answers to two different filters are indistinguishable
   * by content, so the server names what it answered. An EMPTY echo is tolerated on purpose —
   * that is a server which does not echo, and refusing those would hang the sheet on
   * "Searching…" instead of degrading to the generation counter alone.
   */
  it('drops a reply that answers a different question, but not one that names none', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    toWorker.mockResolvedValue(hits('feature', ['feature/x']))
    type(picker, 'feat')
    c.fire()
    await flush()
    expect(remoteOf(picker)).toEqual({ kind: 'searching', query: 'feat' })

    toWorker.mockResolvedValue(hits('', ['feat/login']))
    type(picker, 'feat/')
    c.fire()
    await flush()
    expect(remoteOf(picker)).toMatchObject({ kind: 'landed', branches: ['feat/login'] })
  })
})

describe('what the panel may ask about', () => {
  /**
   * EVERYTHING, NOW. v1 refused git's whole forbidden set (`~ ^ : ? * [ \`, space, control
   * characters, `..`, `@{`, a leading `/`, a `.`-led part) because `q` was interpolated into a
   * URL PATH SEGMENT server-side and the route 400'd on anything it would not quote. It is a
   * query parameter now, and a GraphQL VARIABLE at GitHub, so there is nothing to quote: every
   * one of these is asked about, and a branch containing one is findable past the page cap.
   */
  it('asks about bytes v1 refused, because there is nothing left to quote', async () => {
    for (const q of ['feat~1', 'a:b', 'a?b', 'a*b', 'a[b', 'a..b', 'a@{b', '/feat', '.git']) {
      const c = clock()
      const picker = await opened(c.deps)
      type(picker, q)
      expect(remoteOf(picker)).toEqual({ kind: 'searching', query: q })
      c.fire()
      await flush()
      expect(toWorker).toHaveBeenLastCalledWith({ kind: 'branches', origin: ORIGIN, q })
    }
  })

  it('and about the ones it always could, encoding and all', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    for (const q of ['feat#1', '50%', '功能', 'café/fix', 'feat/', 'feat.', '-wip']) {
      type(picker, q)
      expect(remoteOf(picker)).toEqual({ kind: 'searching', query: q })
    }
  })

  /**
   * THE ONE GUARD LEFT, and it is a fact rather than a rejection: nothing longer than
   * `BRANCH_MAX_LEN` can be INSIDE a branch name, so no branch can contain it. Asking would
   * spend a request to be told 400, which `sheetRows` would draw as a failed search over a
   * list that is perfectly fine.
   *
   * CODE POINTS, matching the server's `len()`. `.length` counts UTF-16 units, which would
   * make a 101-emoji filter unaskable here while the route answers it.
   */
  it('sends nothing longer than a branch name can be, and says so without asking', async () => {
    const c = clock()
    const picker = await opened(c.deps)
    type(picker, '\u{1F600}'.repeat(MAX_FILTER))
    expect(c.pending()).toBe(1)

    const long = 'x'.repeat(MAX_FILTER + 1)
    type(picker, long)
    expect(c.pending()).toBe(0)
    expect(toWorker).toHaveBeenCalledTimes(1)
    expect(remoteOf(picker)).toEqual({ kind: 'landed', query: long, branches: [], total: 0 })
  })
})
