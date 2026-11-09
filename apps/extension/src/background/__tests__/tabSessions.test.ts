import { afterEach, describe, expect, it } from 'vitest'
import {
  clearBranch,
  clearDraft,
  forgetTab,
  isOpen,
  loadBranch,
  loadDraft,
  markOpen,
  openTabs,
  saveBranch,
  saveDraft,
} from '../tabSessions'

/**
 * One session per tab, and the failure that matters is CROSS-CONTAMINATION: a designer
 * marking up two tabs and having one overwrite the other's marks. Every test here is
 * therefore about two tabs rather than one.
 */

type Bag = Record<string, unknown>

/** The origin every branch below was chosen on, unless a test says otherwise. */
const SITE = 'https://shop.example'

function stubStorage(): Bag {
  const bag: Bag = {}
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    storage: {
      session: {
        get: async (keys: string | string[] | null) => {
          // `null` means the whole area — forgetCrops sweeps it to find one tab's crops.
          if (keys === null) return { ...bag }
          const list = typeof keys === 'string' ? [keys] : keys
          const out: Bag = {}
          for (const k of list) if (k in bag) out[k] = bag[k]
          return out
        },
        set: async (values: Bag) => {
          Object.assign(bag, values)
        },
        remove: async (keys: string | string[]) => {
          for (const k of typeof keys === 'string' ? [keys] : keys) delete bag[k]
        },
      },
    },
  }
  return bag
}

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

describe('one draft per tab', () => {
  it('keeps two tabs apart', async () => {
    stubStorage()
    await saveDraft(1, { v: 1, build_id: 'bld_one' })
    await saveDraft(2, { v: 1, build_id: 'bld_two' })

    expect(await loadDraft(1)).toEqual({ v: 1, build_id: 'bld_one' })
    expect(await loadDraft(2)).toEqual({ v: 1, build_id: 'bld_two' })
  })

  it('returns null for a tab that has nothing, rather than undefined', async () => {
    stubStorage()
    // `null` is the value the worker puts on the wire; `undefined` would vanish through
    // JSON and reach the content script as a missing key, which reads as a transport bug.
    expect(await loadDraft(99)).toBeNull()
  })

  it('clearing one tab leaves the other alone', async () => {
    stubStorage()
    await saveDraft(1, { v: 1, build_id: 'bld_one' })
    await saveDraft(2, { v: 1, build_id: 'bld_two' })

    await clearDraft(1)

    expect(await loadDraft(1)).toBeNull()
    expect(await loadDraft(2)).toEqual({ v: 1, build_id: 'bld_two' })
  })
})

describe('which tabs have the panel open', () => {
  it('records a tab once, however many times it is opened', async () => {
    stubStorage()
    await markOpen(7)
    await markOpen(7)
    expect(await openTabs()).toEqual([7])
  })

  it('opening a second tab does not close the first', async () => {
    stubStorage()
    await markOpen(1)
    await markOpen(2)

    expect(await isOpen(1)).toBe(true)
    expect(await isOpen(2)).toBe(true)
  })

  it('survives a junk value in storage instead of throwing', async () => {
    const bag = stubStorage()
    bag['varic_open_tabs'] = 'not an array'
    // The worker reads this on every action click. A throw here would make the toolbar
    // button dead until the browser restarted.
    expect(await openTabs()).toEqual([])
  })
})

describe('forgetting a tab', () => {
  it('takes that tab and only that tab', async () => {
    stubStorage()
    await markOpen(1)
    await markOpen(2)
    await saveDraft(1, { v: 1, build_id: 'bld_one' })
    await saveDraft(2, { v: 1, build_id: 'bld_two' })

    await forgetTab(1)

    expect(await isOpen(1)).toBe(false)
    expect(await loadDraft(1)).toBeNull()
    expect(await isOpen(2)).toBe(true)
    expect(await loadDraft(2)).toEqual({ v: 1, build_id: 'bld_two' })
  })

  it('is safe on a tab that was never opened', async () => {
    stubStorage()
    await expect(forgetTab(404)).resolves.toBeUndefined()
  })
})

/**
 * THE PENDING BRANCH, which is stored apart from the draft because the case that broke is
 * the one with NO draft: `persist()` returns early when nothing is open, so a branch picked
 * before the first mark reached storage nowhere and died at the next same-origin navigation
 * — the ordering R209 says must keep the choice.
 */
describe('the branch picked for the next build', () => {
  it('is remembered on a tab that has no draft at all', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.0', SITE)

    expect(await loadDraft(1)).toBeNull()
    expect(await loadBranch(1, SITE)).toBe('release/2.0')
  })

  it('keeps two tabs apart', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.0', SITE)
    await saveBranch(2, 'hotfix/1.1', SITE)

    expect(await loadBranch(1, SITE)).toBe('release/2.0')
    expect(await loadBranch(2, SITE)).toBe('hotfix/1.1')
  })

  it('tells "spent by a build" apart from "never answered"', async () => {
    stubStorage()
    // '' is a REAL ANSWER: a build took the choice, so the next one starts at the project
    // default. `null` is the absence of one. Collapsing them is what let a spent branch be
    // read back off the sent draft's own site pointer and silently arm the next build.
    await saveBranch(1, '', SITE)

    expect(await loadBranch(1, SITE)).toBe('')
    expect(await loadBranch(2, SITE)).toBeNull()
  })

  it('survives a junk value in storage instead of throwing', async () => {
    const bag = stubStorage()
    bag['varic_branch_1'] = { name: 'release/2.0' }

    expect(await loadBranch(1, SITE)).toBeNull()
  })

  it('is dropped on its own without touching the draft', async () => {
    stubStorage()
    await saveDraft(1, { v: 1, build_id: 'bld_one' })
    await saveBranch(1, 'release/2.0', SITE)
    await clearBranch(1)

    expect(await loadBranch(1, SITE)).toBeNull()
    expect(await loadDraft(1)).toEqual({ v: 1, build_id: 'bld_one' })
  })

  /**
   * THE REGRESSION THIS KEY SHIPPED WITH, and the case neither suite covered.
   *
   * The choice first stored a bare string and left the origin check to `draft-load`, which
   * derives the origin it compares from the STORED DRAFT. Picking a branch before the first
   * mark writes ONLY this key — `persist()` bails with no draft — so there was no origin to
   * compare, the guard never fired, and the branch was handed to the next site: pick
   * `release/2.1` on shop.example, navigate the same tab to docs.other.example, mark up,
   * Build, and the packet went out `user_selected` on another project's branch.
   *
   * `tabSessions.test.ts` proved `forgetTab` DROPS the branch but never that anything CALLS
   * it in the no-draft case, and `branch_pick_e2e.py` navigates away only after a mark exists
   * — so both suites drove the draft-present path only, and stayed green.
   */
  it('is not handed to a site it was not chosen on, even with no draft', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.1', SITE)

    expect(await loadBranch(1, 'https://docs.other.example')).toBeNull()
  })

  it('is discarded on leaving, not merely withheld — R209', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.1', SITE)
    await loadBranch(1, 'https://docs.other.example')

    // Back on the original origin, and it must still be gone: R209 says leaving the origin
    // DISCARDS the choice, so a value that revives on navigating back is a different rule.
    expect(await loadBranch(1, SITE)).toBeNull()
  })

  it('survives moving around inside the same origin', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.1', SITE)

    expect(await loadBranch(1, SITE)).toBe('release/2.1')
    expect(await loadBranch(1, SITE)).toBe('release/2.1')
  })

  it('goes with the marks when the tab is forgotten', async () => {
    stubStorage()
    await saveBranch(1, 'release/2.0', SITE)
    await saveBranch(2, 'hotfix/1.1', SITE)
    // `forgetTab` runs on a cross-origin navigation. Leaving the branch behind would arm the
    // next origin's first build with a branch chosen for a site the designer has left —
    // R209: "Leaving the origin discards the choice."
    await forgetTab(1)

    expect(await loadBranch(1, SITE)).toBeNull()
    expect(await loadBranch(2, SITE)).toBe('hotfix/1.1')
  })
})
