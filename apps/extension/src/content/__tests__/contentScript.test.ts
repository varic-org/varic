import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

/**
 * THE SITE POINTER MUST NOT ASSERT A BRANCH NOBODY CHOSE.
 *
 * `site()` filled `branch` with the literal `'main'` and set `branch_source: 'default'` to say
 * so honestly — but the backend's `extension_resolve.branch_for` ranked `site.branch` ABOVE
 * the project default and documented it as "the DESIGNER's answer". So a placeholder travelled
 * the wire as a choice, and a project whose default branch is `develop` had marks made on its
 * deployed site resolved against a second clone of `main` — a different tree, confident edits
 * to code nobody was looking at, or an outright clone failure where no `main` exists.
 *
 * THIS FILE IS NO LONGER WHERE THAT IS CHECKED, and that is the point of the change. The
 * pairing moved to `content/branchChoice.ts`, which is a pure module a test can IMPORT and
 * drive — see branchChoice.test.ts. What survives here is the structural half: that this file
 * does not spell a site pointer of its own. A regular expression over source text was the best
 * guard available while the literal lived in a file that registers chrome and window listeners
 * at module scope; it is not a good one, and it caught nothing that a real test could not.
 */
const source = readFileSync(join(dirname(dirname(fileURLToPath(import.meta.url))), 'contentScript.ts'), 'utf8')

describe('the site pointer', () => {
  it('is built by branchChoice.ts, never spelled here', () => {
    expect(source).toContain("import { sitePointer } from './branchChoice'")
    // NOT `expect(source).not.toMatch(/branch_source:/)`, which was written and deleted in the
    // same hour: it matched the COMMENT explaining why the literal left, so the guard's own
    // documentation failed it. A regex over source text cannot tell code from prose, which is
    // the whole reason the real check now lives in branchChoice.test.ts.
  })

  it('asks for the choice the page is holding, rather than a constant', () => {
    expect(source).toContain('return sitePointer(location.origin, branch.chosen())')
  })

  /**
   * WHAT IS LEFT HERE IS WIRING, and only wiring. Every rule about which branch a build is
   * aimed at moved to `content/branchState.ts`, which a test can import and drive — see
   * branchState.test.ts. These assertions exist because this file cannot be imported at all
   * (chrome and window listeners at module scope), so the hops it owns have no other seam.
   */
  it('persists the choice the moment it is made, draft or no draft', () => {
    // `persist()` returns early with no draft open, so a branch picked before the first mark
    // reached storage nowhere and died at the next navigation — the case R209 says must keep.
    expect(source).toContain('rememberBranch(picked)')
    // WITH THE ORIGIN ON IT. Without that stamp the worker has to borrow an origin from the
    // stored draft to decide whether the choice is still valid — and in the very case this
    // key exists for, before the first mark, there is no draft to borrow one from.
    expect(source).toContain("{ kind: 'branch-save', branch, origin: location.origin }")
  })

  it('tells the worker when a build spends the choice', () => {
    expect(source).toContain('branch.spend()')
    expect(source).toContain("rememberBranch('')")
  })

  it('hands hydrate`s answer to the merge rule rather than assigning it', () => {
    expect(source).toContain('branch.adopt(')
  })
})

/**
 * "Clear all changes" has to take the PIXELS as well.
 *
 * `clearEntries` empties the entries and the AssetRefs; the crop bytes live in a separate
 * module-global shelf in this page, and nothing referenced them any more. Left there they
 * are unreachable — `attachAsset` only ever runs from a live popover — so they are a leak
 * for the life of the page and the only production caller `clearShelf` ever had.
 *
 * Asserted on the SOURCE for the reason at the top of this file: importing contentScript.ts
 * under vitest executes its module-scope chrome listeners.
 */
const clearHandler = source.slice(source.indexOf("msg?.kind === 'draft-clear'"), source.indexOf('overlay-mode'))

describe('clearing the draft', () => {
  it('drops the shelved crop bytes along with the marks that referenced them', () => {
    expect(clearHandler).toContain('clearShelf()')
    // deliverCrops is gone: there is nothing to deliver after the submit, because the
    // pixels were uploaded before it.
    expect(source).toContain("import { clearShelf } from '../capture/cropAsset'")
    expect(source).not.toContain('deliverCrops')
  })
})

/**
 * "MARK UP THIS PAGE" OVER A SENT SESSION OPENS A FRESH ONE. The decision itself — a sent
 * draft is spent, an unsent one is never discarded — is pure and tested in packetDraft.test.ts
 * (`isSpent`); what is pinned here, on the source for the reason at the top of this file, is
 * that BOTH paths run through it and through the same `markingOn` funnel, never a second
 * minting path.
 */
describe('renewing a spent session', () => {
  it('the panel`s renew message reuses the §7 funnel, guarded by isSpent', () => {
    const renew = source.slice(
      source.indexOf("msg?.kind === 'draft-renew'"),
      source.indexOf("msg?.kind !== 'build-now'"),
    )
    expect(renew).toContain('if (isSpent(draft))')
    expect(renew).toContain('markingOn()')
    expect(renew).toContain('announce()')
    expect(renew).toContain('sendResponse(draftList())')
  })

  it('the next mark decides "fresh or keep" through the same shared rule', () => {
    expect(source).toContain('const current = draft === null || isSpent(draft) ? startDraft() : draft')
  })
})

/**
 * ONE ACTIVE THING AT A TIME. Live testing found a recording running while the page floated
 * the dock with Region pressed: if DevTools is selected, no other picker may read selected.
 * The PAGE is where both states live (the recording in
 * devtoolsControl, the armed picker in the capture controller), so the page is where the
 * invariant is enforced — a panel whose own `armed` mirror is stale (a picker armed from
 * the page dock is invisible to it, and a reopened panel starts at null) can then never
 * produce the forbidden state, whatever it believes. Source-pinned for the reason at the
 * top of this file.
 */
describe('one active thing at a time', () => {
  it('starting a recording disarms the armed picker in the SAME handler — nothing to race', () => {
    // The panel used to send a separate fire-and-forget overlay-mode:null beside the start
    // press; two async sends race, and a page-armed picker got no disarm at all. Riding the
    // start message itself makes the ordering a non-question.
    const start = source.slice(
      source.indexOf("msg?.kind === 'devtools-start'"),
      source.indexOf("msg?.kind === 'draft-renew'"),
    )
    expect(start).toContain("if (msg.kind === 'devtools-start') overlay.disarm()")
    expect(start.indexOf('overlay.disarm()')).toBeLessThan(start.indexOf('devtools.start()'))
  })

  it('every arm goes through overlayControl, whose arm() stops any recording first', () => {
    // The rule itself — stop before arm, controller built on first arm and never for a
    // disarm — is REAL-tested in overlayControl.test.ts; what this pins is that both arm
    // messages actually route through it, wired to devtoolsControl's own stop.
    const armPaths = [
      source.slice(source.indexOf("msg?.kind === 'overlay-mode'"), source.indexOf('overlay-close')),
      source.slice(source.indexOf("msg?.kind === 'overlay-toggle'"), source.indexOf('devtools-discard')),
    ]
    for (const path of armPaths) expect(path).toContain('overlay.arm(')
    expect(source).toContain('stopRecording: () => devtools.stopIfRecording()')
  })
})
