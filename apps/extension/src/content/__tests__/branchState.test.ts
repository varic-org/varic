import { describe, expect, it } from 'vitest'
import { createBranchState } from '../branchState'

/**
 * The rules that decide which branch a build is aimed at, driven directly.
 *
 * These lived in `contentScript.ts`, which registers chrome and window listeners at module
 * scope and so cannot be imported — the guard was a regex over its source text, and a
 * cross-origin leak shipped straight through it with 871 tests green.
 */
const open = (over = {}) => ({ sent_at: '', site: { origin: 'https://acme.com' }, ...over })
const sent = (site: object) => ({ sent_at: '2026-08-27T00:00:00.000Z', site })
const PICKED = { origin: 'https://acme.com', branch: 'release/2.0', branch_source: 'user_selected' }

describe('choosing', () => {
  it('normalises what the panel sent, which is not to be trusted', () => {
    const b = createBranchState()
    // The message hop is JSON and the panel is a separately loaded bundle, so neither the
    // type nor the length is anybody's promise.
    expect(b.choose(7)).toBe('')
    expect(b.choose('  release/2.0  ')).toBe('release/2.0')
    expect(b.chosen()).toBe('release/2.0')
  })

  it('is spent by a build, so the next one starts at the project default', () => {
    const b = createBranchState()
    b.choose('release/2.0')
    b.spend()
    expect(b.chosen()).toBe('')
  })
})

describe('adopting what the tab was holding', () => {
  it('takes the per-tab answer', () => {
    const b = createBranchState()
    b.adopt('release/2.0', null)
    expect(b.chosen()).toBe('release/2.0')
  })

  it('reads an older draft`s own pointer when the tab has no answer at all', () => {
    // What a draft written before the branch key existed leaves behind.
    const b = createBranchState()
    b.adopt(null, open({ site: PICKED }))
    expect(b.chosen()).toBe('release/2.0')
  })

  it('does NOT read a SENT draft`s pointer — that branch is spent', () => {
    const b = createBranchState()
    b.adopt(null, sent(PICKED))
    expect(b.chosen()).toBe('')
  })

  it('treats "" as spent rather than as no answer', () => {
    // The tri-state is the whole design: '' means a build took the choice. Falling back to
    // the pointer here silently re-arms the next build with a branch already spent.
    const b = createBranchState()
    b.adopt('', sent(PICKED))
    expect(b.chosen()).toBe('')
  })

  it('ignores a default-source pointer, which is a placeholder and not a choice', () => {
    const b = createBranchState()
    b.adopt(null, open({ site: { origin: 'x', branch: 'main', branch_source: 'default' } }))
    expect(b.chosen()).toBe('')
  })
})

/**
 * THE RACE. `hydrate()` is async, and the designer can press `change` while its round trip
 * is still out. The reply then landed on top of the fresh choice and reverted the card to the
 * project default — while session storage still held the name that was picked, so the panel
 * and the stored answer disagreed with nothing on screen to say so.
 *
 * The draft itself already guards this ("a draft that appeared while we were asking WINS");
 * the branch was moved out from under that guard and given none of its own.
 */
describe('a choice made while the reply is still in flight', () => {
  it('is not overwritten when the reply lands', () => {
    const b = createBranchState()
    b.choose('release/2.0') // the designer presses mid-flight
    b.adopt(null, null) // ...and the older reply arrives after
    expect(b.chosen()).toBe('release/2.0')
  })

  it('is not overwritten by a stored answer either', () => {
    const b = createBranchState()
    b.choose('release/2.0')
    b.adopt('uat1', null)
    expect(b.chosen()).toBe('release/2.0')
  })

  it('survives a build that spent it mid-flight, rather than being revived', () => {
    const b = createBranchState()
    b.choose('release/2.0')
    b.spend()
    b.adopt('release/2.0', null)
    expect(b.chosen()).toBe('')
  })

  it('still adopts when this document has answered nothing', () => {
    const b = createBranchState()
    expect(b.answered()).toBe(false)
    b.adopt('release/2.0', null)
    expect(b.chosen()).toBe('release/2.0')
  })
})
