import { describe, expect, it } from 'vitest'
import { cursorAt, sheetRows } from '../branchNotice'
import type { BranchList, BranchRemote } from '../branchNotice'

/**
 * WHAT THE SHEET SAYS while a filter is running, and where the cursor lands.
 *
 * SPLIT FROM branchFilter.test.ts, which drives the picker's state machine against a faked
 * `chrome`, because everything in here is a PURE function and the pair together were over the
 * 500-line ceiling. The seam is the one this package already draws: branchNotice.ts holds the
 * decisions because the surfaces that render them are reachable from no test at all.
 *
 * FOUR SENTENCES WHERE v1 HAD SEVEN, and the shrinking is the change. v1's server could only
 * answer a PREFIX question while the local filter answered a SUBSTRING one, so a filtered
 * render was the union of two different answers and a family of sentences existed to say which
 * one produced — or failed to produce — each row. The server searches every branch for the
 * same substring now, and `total` is exact, so what is left is: searching, nothing at all,
 * some of many, and failed. Every deleted sentence is asserted deleted below.
 */
describe('what the sheet says while a filter is running', () => {
  const PAGE = ['main', 'develop', 'feat/login', 'feat/logout', 'release/2.0']
  const ready = (remote?: BranchRemote, truncated = false): BranchList => ({
    kind: 'ready',
    branches: PAGE,
    truncated,
    remote,
  })
  const landed = (query: string, branches: string[], total = branches.length): BranchRemote => ({
    kind: 'landed',
    query,
    branches,
    total,
  })
  const acts = (html: string, name: string): number =>
    (html.match(new RegExp(`data-site-act="branch:${name.replace('/', '\\/')}"`, 'g')) ?? []).length

  it('1. an empty filter is exactly what it was, cap note included', () => {
    const html = sheetRows(ready(undefined, true), 'main', '')
    expect(html).toContain('Showing the first 5 — there are more.')
    expect(acts(html, 'release/2.0')).toBe(1)
  })

  /**
   * THE PREVIEW. The local hits paint on the keystroke, long before the reply, and they answer
   * the SAME question the server is being asked — so they are not a second kind of truth and
   * nothing here has to hedge about which question produced them.
   */
  it('2. while the search is out, the local preview is drawn and the search is named', () => {
    const html = sheetRows(ready({ kind: 'searching', query: 'log' }), 'main', '', 'log')
    expect(html).toContain('Searching all branches for “log”…')
    expect(acts(html, 'feat/login')).toBe(1)
    expect(acts(html, 'feat/logout')).toBe(1)
    expect(acts(html, 'main')).toBe(0)
  })

  it('3. and with nothing to preview it says only that, never that there is nothing', () => {
    const html = sheetRows(ready({ kind: 'searching', query: 'zzq' }), 'main', '', 'zzq')
    expect(html).toContain('Searching all branches for “zzq”…')
    expect(html).not.toContain('bp-row')
    expect(html).not.toContain('No branch matches')
  })

  /**
   * THE POINT OF THE WHOLE CHANGE. `feat/zzz-far-away` is not in the loaded page and no
   * client-side filter could ever reach it; it is on screen because the server was asked. And
   * the reply REPLACES the preview rather than being unioned with it — it is the same question
   * asked of the whole repo, so the page's answer has nothing left to add.
   */
  it('4. a landed answer is the list, including what the loaded page never had', () => {
    const html = sheetRows(
      ready(landed('feat', ['feat/zzz-far-away', 'feat/login', 'feat/logout'])),
      'main',
      '',
      'feat',
    )
    expect(acts(html, 'feat/zzz-far-away')).toBe(1)
    expect(acts(html, 'feat/login')).toBe(1)
    // COMPLETE MEANS SILENT: the list IS the answer, so there is nothing to say under it.
    expect(html).not.toContain('bp-msg')
  })

  it('5. a capped answer names both exact numbers, and not the page cap', () => {
    const html = sheetRows(ready(landed('feat', ['feat/a', 'feat/b'], 40), true), 'main', '', 'feat')
    expect(html).toContain('Showing 2 of 40 matches — narrow the filter.')
    expect(html).not.toContain('Showing the first')
    expect(html).not.toContain('there are more')
  })

  /**
   * THE BUG BEING FIXED, and now a full stop. `total` is the match count for the WHOLE
   * repository, so there is no cap to blame, no loaded count to name, and nothing to qualify.
   * v1 could not tell a capped page from a whole repo, which is the only reason it ever said
   * "this repo has 300" over a repo with thousands.
   */
  it('6. nothing matched is one sentence with no numbers in it at all', () => {
    const html = sheetRows(ready(landed('zzz', []), true), 'main', '', 'zzz')
    expect(html).toContain('No branch matches “zzz”.')
    expect(html).not.toContain('bp-row')
    // Every sentence the split brain needed, asserted GONE. Each described a distinction
    // between a prefix answer and a substring one that no longer exists.
    for (const dead of [
      'starts with',
      'these contain it',
      'this repo has',
      'loaded',
      'Too many branches',
      "can't search the rest",
    ]) {
      expect(html).not.toContain(dead)
    }
  })

  /**
   * A FILTER FAILURE MUST NOT REPLACE THE LIST. The branches are on screen and pressable; what
   * failed is the search. "Couldn't read the branches" would be a claim about the list.
   */
  it('7. a failed search keeps the preview, names the failure, and names the destination', () => {
    const html = sheetRows(
      ready({ kind: 'failed', query: 'log', detail: 'GitHub did not answer.' }),
      'main',
      '',
      'log',
    )
    expect(html).toContain("Couldn't search all branches — GitHub did not answer.")
    expect(html).toContain('Build still opens against main.')
    expect(html).not.toContain("Couldn't read the branches")
    expect(acts(html, 'feat/logout')).toBe(1)
  })

  /**
   * A REPLY IS ONLY AN ANSWER TO THE QUESTION IT ECHOES. Landed for `lo` while `log` is on
   * screen means the live answer has not arrived — not that it arrived empty. Drawing it as
   * empty would put "no branch matches log" under rows that do.
   */
  it('treats an answer to the previous keystroke as still searching', () => {
    const html = sheetRows(ready(landed('lo', ['feat/login'])), 'main', '', 'log')
    expect(html).toContain('Searching all branches for “log”…')
    expect(html).not.toContain('No branch matches')
  })

  /**
   * AND AN ABSENT REPLY IS NOT AN ANSWER EITHER. Reachable against a backend that predates
   * `?q=`: `match` defaults to 'all' there, which the picker reads as a search that did not
   * happen. Whatever produced it, the one thing this state may not do is claim an answer.
   */
  it('and no reply at all is still searching, never an empty answer', () => {
    const html = sheetRows(ready(undefined), 'main', '', 'zzq')
    expect(html).toContain('Searching all branches for “zzq”…')
    expect(html).not.toContain('No branch matches')
  })

  /**
   * THE COUNT CAN NEVER BE SMALLER THAN THE SCREEN. `total` is exact, and the rows are their
   * own lower bound on it, so a `total` that is absent (0 off the wire) or stale can never put
   * "no branch matches" over rows that match, nor count down from what is drawn.
   */
  it('never contradicts the rows it just drew, whatever total says', () => {
    const html = sheetRows(ready(landed('feat', ['feat/login', 'feat/logout'], 0)), 'main', '', 'feat')
    expect(html).not.toContain('No branch matches')
    expect(html).not.toContain('Showing 2 of 0')
    expect(acts(html, 'feat/login')).toBe(1)
  })

  it('says nothing about the page cap once all branches are being searched', () => {
    // The cap only ever mattered because the loaded page was all we had. It is not, and a
    // count of the whole page under rows that were filtered out of it was a false number.
    for (const list of [ready(landed('feat', ['feat/login']), true), ready(undefined, true)]) {
      expect(sheetRows(list, 'main', '', 'feat')).not.toContain('Showing the first 5')
    }
  })

  it('escapes what was typed into every sentence that names it', () => {
    const q = '<img src=x onerror=alert(1)>'
    for (const list of [ready({ kind: 'searching', query: q }), ready(landed(q, []))]) {
      const html = sheetRows(list, 'main', '', q)
      expect(html).not.toContain('<img')
      expect(html).toContain('&lt;img')
    }
  })

  it('and escapes the failure detail, which is the one string it did not write', () => {
    const html = sheetRows(
      ready({ kind: 'failed', query: 'x', detail: '<img src=x onerror=alert(1)>' }),
      'main',
      '',
      'x',
    )
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })

  it('escapes a remote branch name into the control it draws', () => {
    const html = sheetRows(ready(landed('x', ['"><img src=x onerror=alert(1)>'])), 'main', '', 'x')
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })

  it('an empty repo still says so, filter or no filter', () => {
    const empty: BranchList = { kind: 'ready', branches: [], truncated: false, remote: landed('f', []) }
    expect(sheetRows(empty, 'main', '', 'f')).toContain('no branches')
  })
})

/**
 * THE CURSOR, which is the half of this change that could choose the WRONG BRANCH. Every row
 * is a control that stamps `branch_source: 'user_selected'` on the branch it names, and a
 * reply still changes the rows with no keystroke behind it.
 */
describe('where the keyboard cursor lands after a render', () => {
  const ROWS = ['feat/login', 'feat/logout', 'feat/logs']

  it('stays on the same BRANCH when the rows change under it', () => {
    // type `log`, arrow down to `feat/logout`, then the debounced reply re-orders the list.
    expect(cursorAt(ROWS, 'feat/logout')).toBe(1)
    expect(cursorAt(['feat/logs', 'feat/logout', 'feat/login'], 'feat/logout')).toBe(1)
    expect(cursorAt(['zzz', 'feat/logout'], 'feat/logout')).toBe(1)
  })

  it('falls back to the top match only when the anchored branch is gone', () => {
    expect(cursorAt(ROWS, 'release/2.0')).toBe(0)
    expect(cursorAt([], 'feat/logout')).toBe(0)
  })

  it('and a keystroke resets it, because the top match is the whole interaction', () => {
    // branchSheet.ts clears the anchor on `input`; '' is that state.
    expect(cursorAt(ROWS, '')).toBe(0)
  })
})
