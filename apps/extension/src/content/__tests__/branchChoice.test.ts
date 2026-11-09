import { describe, expect, it } from 'vitest'
import { chosenIn, normaliseBranch, sitePointer } from '../branchChoice'

/**
 * THE ONE INVARIANT THIS FEATURE CANNOT GET WRONG.
 *
 * `extension_resolve.branch_for` reads `site.branch` ONLY when `site.branch_source` says a
 * human chose it, and that pairing is the whole contract: a branch sent with
 * `branch_source: 'default'` is a placeholder the backend must ignore, and a branch sent with
 * `user_selected` is an instruction it must obey. Sending the first shape with a real name in
 * it is what put a project whose default is `develop` on a second clone of `main` — wrong
 * tree, confident edits, or an outright clone failure.
 *
 * So the pointer is built HERE rather than inline in contentScript.ts: that file registers
 * chrome and window listeners at module scope and cannot be imported under vitest, which is
 * why its predecessor was only ever checked by a regex over its own source.
 */
describe('the site pointer a draft is opened with', () => {
  it('names no branch, and says so, when nobody has chosen one', () => {
    expect(sitePointer('https://acme.com', '')).toEqual({
      origin: 'https://acme.com',
      branch: '',
      branch_source: 'default',
    })
  })

  it('carries the choice with the source the backend reads as a human choice', () => {
    // `user_selected` is not a name invented here — it is one of the two members of
    // `extension_resolve.CHOSEN_BRANCH_SOURCES`. The other is `remembered_per_domain`, which
    // this extension never sends: the design is per-build, so nothing is remembered.
    expect(sitePointer('https://acme.com', 'release/2.0')).toEqual({
      origin: 'https://acme.com',
      branch: 'release/2.0',
      branch_source: 'user_selected',
    })
  })

  it('never pairs a real branch name with the default source', () => {
    for (const chosen of ['', 'main', 'develop', 'release/2.0']) {
      const pointer = sitePointer('https://acme.com', chosen)
      expect(pointer.branch === '' || pointer.branch_source !== 'default').toBe(true)
    }
  })

  it('chooses the default branch BY NAME as a real choice', () => {
    // A designer who opens the picker and presses `main` has chosen `main`. Reporting that as
    // `default` would be true of the outcome and false of the act, and the two stop agreeing
    // the moment somebody changes the project default between the press and the build.
    expect(sitePointer('https://acme.com', 'main').branch_source).toBe('user_selected')
  })
})

describe('what the panel is allowed to send', () => {
  it('trims, and treats blank as no choice at all', () => {
    expect(normaliseBranch('  release/2.0  ')).toBe('release/2.0')
    expect(normaliseBranch('   ')).toBe('')
    expect(normaliseBranch('')).toBe('')
  })

  it('refuses anything that is not a string', () => {
    // The message hop is JSON and the panel is a separately loaded bundle. `7` reached
    // `.strip()` on the backend and raised AttributeError inside a pre-loop with no per-route
    // guard, which left the build claimed RUNNING with no failure reason and no way back.
    for (const junk of [7, null, undefined, {}, ['main']]) {
      expect(normaliseBranch(junk)).toBe('')
    }
  })

  it('caps the length at what the column can store', () => {
    // `ExtensionBuild.searched_branch` is CharField(200); a longer string raised DataError in
    // the same unguarded pre-loop. git's own ref limit is far below this, so nothing real is
    // being truncated.
    expect(normaliseBranch('b'.repeat(400))).toHaveLength(200)
  })
})

describe('reading a choice back off a restored draft', () => {
  it('takes the branch when the source says a human chose it', () => {
    expect(chosenIn({ origin: 'x', branch: 'release/2.0', branch_source: 'user_selected' })).toBe(
      'release/2.0',
    )
  })

  it('accepts the remembered spelling too, because the backend does', () => {
    // Never written by this build. Read anyway: a draft stored by a later extension that does
    // remember per domain must not have its choice silently downgraded to the default here.
    expect(
      chosenIn({ origin: 'x', branch: 'uat1', branch_source: 'remembered_per_domain' }),
    ).toBe('uat1')
  })

  it('ignores a branch that only claims to be the default', () => {
    expect(chosenIn({ origin: 'x', branch: 'main', branch_source: 'default' })).toBe('')
  })

  it('survives a draft from a build of the extension that had no branch at all', () => {
    expect(chosenIn(undefined)).toBe('')
    expect(chosenIn(null)).toBe('')
    expect(chosenIn({ origin: 'x' })).toBe('')
  })
})
