import { describe, expect, it } from 'vitest'
import {
  SHEET_TITLE,
  branchAct,
  branchInAct,
  chosenLine,
  destination,
  sheetFrame,
  sheetRows,
} from '../branchNotice'
import { destCard } from '../siteNotice'
import type { BranchPick } from '../branchNotice'
import type { SiteState } from '../siteNotice'

/**
 * Every string the branch picker puts in front of a designer, in a pure module.
 *
 * PURE BECAUSE THE PANEL CANNOT BE TESTED. `vitest.config.ts` runs the `node` environment and
 * there is no renderer, so panel.ts and panelView.ts are reachable from no test at all. Same
 * split, and the same reason, as siteNotice.ts next door.
 *
 * The thing worth being right about here is the state where the branch is NOT the project
 * default: that is the one that produces a pull request somebody was not expecting, and it is
 * the only state whose copy has a job beyond naming a string.
 */
const REPO = 'acme/web-app'
/**
 * A pick with the two SHEET fields filled in. `destination` reads neither — they exist so the
 * sheet can render from `pick` alone and keep no filter state of its own (branchSheet.ts).
 */
const pickOf = (over: Partial<BranchPick> = {}): BranchPick => ({
  chosen: '',
  list: { kind: 'closed' },
  filter: '',
  onFilter: () => undefined,
  ...over,
})
const shut = pickOf()

describe('the destination line, with nothing chosen', () => {
  it('is the line that was there before a picker existed', () => {
    const html = destination(REPO, 'main', shut)
    expect(html).toContain('PR into acme/web-app')
    expect(html).toMatch(/<code id="branchName"[^>]*>main<\/code>/)
    expect(html).toContain('data-site-act="branch"')
  })

  it('still says "the default branch" when the server named none', () => {
    expect(destination(REPO, '', shut)).toMatch(
      /<code id="branchName"[^>]*>the default branch<\/code>/,
    )
  })

  it('says nothing about a choice, because there is none', () => {
    expect(destination(REPO, 'main', shut)).not.toContain('picked off')
  })

  it('is what destCard renders for a connected site with no pick at all', () => {
    // panelShell.ts paints the pre-mount frame with one argument, and the shell test pins the
    // markup. A picker that only works when it is passed would be a picker the first frame
    // renders without.
    const state: SiteState = {
      kind: 'connected',
      repo: REPO,
      project: 'Acme Marketing',
      branch: 'main',
      host: 'acme.com',
    }
    expect(destCard(state)).toMatch(/<code id="branchName"[^>]*>main<\/code>/)
  })
})

describe('the destination line, with a branch chosen', () => {
  const picked = pickOf({ chosen: 'release/2.0' })

  it('names the chosen branch, not the default', () => {
    const html = destination(REPO, 'main', picked)
    expect(html).toContain('release/2.0')
    // `picked off` — chosen AND not the default. The chip carries both facts now that the
    // warning paragraph is gone, so the class is the callout, not decoration.
    expect(html).toContain('class="picked off"')
  })

  /**
   * THE STATE THAT PRODUCES A SURPRISING PR. A designer who picked `release/2.0` an hour and
   * three marks ago must not have to open the picker to find out that this build is not going
   * where every other build of theirs went.
   */
  it('says out loud that this is not the default — on the chip, not in a paragraph', () => {
    // The sentence was cut for space, but R209 requires a non-default branch be called out
    // BEFORE Build. So the chip wears --warn instead of the accent, and the sentence itself
    // moves to title/aria-label where a hover and a screen reader still get it. Losing the
    // paragraph must not mean losing the callout.
    const html = destination(REPO, 'main', picked)
    expect(html).toContain('picked off')
    expect(html).toContain('Not the default')
    expect(html).toContain('goes back to main')
    // and it is not spent as a whole extra line any more
    expect(html).not.toContain('bp-warn')
  })

  it('says the choice is spent after this build — because it is', () => {
    // The design is per-build, so nothing is remembered per domain. A panel that showed a chosen
    // branch and said nothing about its lifetime would be describing the remembered design,
    // which is not the one that was built.
    expect(destination(REPO, 'main', picked)).toContain('this build only')
  })

  it('falls back to naming no default when the server named none', () => {
    const html = destination(REPO, '', picked)
    expect(html).toContain('the project default')
  })

  it('treats choosing the default BY NAME as the default, on screen', () => {
    // The packet still reports it as `user_selected` (branchChoice.test.ts) — that is what the
    // designer did. But there is nothing surprising about the outcome, so there is nothing to
    // warn about.
    const html = destination(REPO, 'main', pickOf({ chosen: 'main' }))
    expect(html).not.toContain('picked off')
    expect(html).toMatch(/<code id="branchName"[^>]*>main<\/code>/)
  })

  it('escapes a branch name into both the chip and the control', () => {
    const html = destination(REPO, 'main', pickOf({ chosen: '"><img src=x onerror=alert(1)>' }))
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })
})

describe('the card, once the sheet is open', () => {
  const open = pickOf({ list: { kind: 'ready', branches: ['main'], truncated: false } })

  it('says so on the control, and keeps the list out of the aria-live card', () => {
    // #dest IS aria-live="polite". The list used to render inside it, so pressing `change`
    // read every branch out to a screen reader and left focus on the button. The card now
    // says only that something opened; the sheet is a dialog in its own slot.
    const html = destination(REPO, 'main', open)
    expect(html).toContain('aria-expanded="true"')
    expect(html).toContain('aria-haspopup="dialog"')
    expect(html).not.toContain('bp-row')
    expect(html).not.toContain('bs-list')
  })

  it('and the off-default warning stays on the CARD, where it is read without opening', () => {
    const html = destination(REPO, 'main', { ...open, chosen: 'release/2.0' })
    expect(html).toContain('picked off')
    expect(html).toContain('Not the default')
  })
})

describe('the sheet frame', () => {
  it('is a real dialog, labelled by its own title', () => {
    const frame = sheetFrame()
    expect(frame).toContain('role="dialog"')
    expect(frame).toContain('aria-modal="true"')
    expect(frame).toContain('aria-labelledby="bsTitle"')
    expect(frame).toContain(`id="bsTitle">${SHEET_TITLE}`)
  })

  /**
   * THE ONE THING THE SHEET BUYS OVER THE LIST IT REPLACES. The demo repo has 16 branches and
   * a real one has hundreds; a scroller in a 352px column is not a way to find one.
   */
  it('carries the filter, wired to the rows it narrows', () => {
    const frame = sheetFrame()
    expect(frame).toContain('id="bsFilter"')
    expect(frame).toContain('role="combobox"')
    expect(frame).toContain('aria-controls="bsRows"')
    expect(frame).toContain('id="bsRows"')
  })

  it('offers a way out that is the same act every other control uses', () => {
    // Closing goes through branchAction's `open` flag like the `change` press does. A sheet
    // that hid itself would leave that module believing it is still open.
    expect(sheetFrame()).toContain('id="bsClose" data-site-act="branch"')
  })
})

describe('the sheet rows', () => {
  const READY = { kind: 'ready' as const, branches: ['main', 'develop', 'release/2.0'], truncated: false }

  it('says it is reading while the list is in flight', () => {
    expect(sheetRows({ kind: 'loading' }, 'main', '')).toContain('Reading the branches')
  })

  it('lists what the repo actually has, one control each', () => {
    const html = sheetRows(READY, 'main', '')
    expect(html).toContain('data-site-act="branch:develop"')
    expect(html).toContain('data-site-act="branch:release/2.0"')
  })

  it('marks the project default, so the ordinary answer is findable', () => {
    const html = sheetRows({ kind: 'ready', branches: ['develop', 'main'], truncated: false }, 'main', '')
    expect(html).toContain('bp-tag')
    expect(html).toContain('default')
  })

  it('marks the branch already chosen', () => {
    const html = sheetRows({ kind: 'ready', branches: ['main', 'develop'], truncated: false }, 'main', 'develop')
    expect(html).toMatch(/data-site-act="branch:develop"[^>]*aria-current="true"/)
    expect(html).not.toMatch(/data-site-act="branch:main"[^>]*aria-current="true"/)
  })

  /**
   * TWO MARKS, TWO MEANINGS. `aria-current` is the branch this build uses and survives the
   * sheet closing; `aria-selected` is where the arrow keys are, moved by branchSheet.ts and
   * decided by no render. Every row therefore ships selected=false and is corrected on paint.
   */
  it('ships every row unselected — the keyboard cursor is not a render decision', () => {
    const html = sheetRows(READY, 'main', 'develop')
    expect(html).toContain('role="listbox"')
    expect((html.match(/aria-selected="false"/g) ?? []).length).toBe(3)
    expect(html).not.toContain('aria-selected="true"')
    // tabindex="-1": Tab must not walk three hundred branches, the arrows do that job.
    expect((html.match(/tabindex="-1"/g) ?? []).length).toBe(3)
  })

  /**
   * A CAPPED LIST IS NOT A COMPLETE ONE. The endpoint pages, and a designer whose branch is
   * not on screen has to be told the list is short rather than concluding the branch is gone.
   */
  it('says how many it is showing when the list was capped', () => {
    expect(sheetRows({ kind: 'ready', branches: ['main', 'develop'], truncated: true }, 'main', '')).toContain(
      'first 2',
    )
  })

  it('says nothing about a cap when there was none', () => {
    expect(sheetRows({ kind: 'ready', branches: ['main'], truncated: false }, 'main', '')).not.toContain('first 1')
  })

  /**
   * THE DISTINCTION THIS WHOLE FEATURE TURNS ON, and it is the same one `siteAction.settle`
   * draws: a refusal we could not read is not an answer. An empty list reads as "this repo has
   * no branches", which is a claim about the repo; a failure is a claim about us.
   */
  it('says we could not read the list, never that the repo has no branches', () => {
    const html = sheetRows({ kind: 'failed', detail: 'Varic could not be reached.' }, 'main', '')
    expect(html).toContain("Couldn't read the branches")
    expect(html).toContain('Varic could not be reached.')
    expect(html).not.toContain('bp-row')
  })

  it('and says the build still has somewhere to go', () => {
    const html = sheetRows({ kind: 'failed', detail: 'Varic could not be reached.' }, 'main', '')
    expect(html).toContain('main')
  })

  it('an empty list is its own sentence, not an empty box', () => {
    const html = sheetRows({ kind: 'ready', branches: [], truncated: false }, 'main', '')
    expect(html).toContain('no branches')
    expect(html).not.toContain('bp-row')
  })
})

describe('the filter', () => {
  const MANY = {
    kind: 'ready' as const,
    branches: ['main', 'develop', 'feat/login', 'feat/logout', 'release/2.0'],
    truncated: false,
  }

  it('narrows the list to what matches, and keeps the rest of the markup intact', () => {
    const html = sheetRows(MANY, 'main', '', 'feat')
    expect(html).toContain('data-site-act="branch:feat/login"')
    expect(html).toContain('data-site-act="branch:feat/logout"')
    expect(html).not.toContain('data-site-act="branch:main"')
    expect(html).not.toContain('data-site-act="branch:release/2.0"')
  })

  it('matches anywhere in the name, and ignores case and stray spaces', () => {
    expect(sheetRows(MANY, 'main', '', '  LOGOUT ')).toContain('branch:feat/logout')
    expect(sheetRows(MANY, 'main', '', 'LOGOUT')).not.toContain('branch:feat/login"')
  })

  it('keeps the default tag and the chosen mark on a row that survives the filter', () => {
    const html = sheetRows(MANY, 'develop', 'develop', 'dev')
    expect(html).toContain('bp-tag')
    expect(html).toMatch(/data-site-act="branch:develop"[^>]*aria-current="true"/)
  })

  /**
   * THE THIRD EMPTY STATE, and it must not be readable as either of the other two: a filter
   * that matches nothing is neither a repo with no branches nor a list we could not read. It
   * takes a LANDED answer to say it at all — the local filter is only a preview of one, and
   * an exact `total` of 0 is what makes the sentence a fact about the whole repository.
   */
  it('a filter that matches nothing says so, and says nothing more', () => {
    const nothing = { ...MANY, remote: { kind: 'landed' as const, query: 'zzz', branches: [], total: 0 } }
    const html = sheetRows(nothing, 'main', '', 'zzz')
    expect(html).toContain('No branch matches “zzz”.')
    expect(html).not.toContain('bp-row')
    expect(html).not.toContain('no branches')
    expect(html).not.toContain("Couldn't read")
  })

  it('escapes what was typed — it is going into markup like everything else', () => {
    const html = sheetRows(MANY, 'main', '', '<img src=x onerror=alert(1)>')
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })

  it('stops talking about the page cap once all branches are being searched', () => {
    // The cap only ever mattered because the loaded page was all the filter had. It is not any
    // more, and counting the whole page under rows that were filtered out of it was a false
    // number — the same defect as the zero-match copy this change came to fix.
    const html = sheetRows({ ...MANY, truncated: true }, 'main', '', 'feat')
    expect(html).not.toContain('first 5')
    expect(html).toContain('Searching all branches for “feat”…')
  })

  it('escapes a branch name into the control it draws', () => {
    const html = sheetRows(
      { kind: 'ready', branches: ['"><img src=x onerror=alert(1)>'], truncated: false },
      'main',
      '',
    )
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })
})

describe('the act a control carries', () => {
  it('round-trips a branch name through the attribute', () => {
    for (const name of ['main', 'release/2.0', 'feat/a-b_c.d']) {
      expect(branchInAct(branchAct(name))).toBe(name)
    }
  })

  /**
   * `:` IS THE SEPARATOR BECAUSE GIT CANNOT PUT ONE IN A REF. `git check-ref-format` forbids
   * `:`, `?`, `*`, `[`, `\`, `~`, `^`, space and control characters — so the first colon is
   * always ours and the rest of the string is always the whole name.
   */
  it('claims only its own acts', () => {
    expect(branchInAct('connect')).toBeNull()
    expect(branchInAct('back')).toBeNull()
    expect(branchInAct('clear')).toBeNull()
    expect(branchInAct('branch')).toBeNull()
  })
})

describe('what the status line says after a press', () => {
  it('names the branch and says the choice is spent after one build', () => {
    const line = chosenLine('release/2.0', 'main')
    expect(line).toContain('release/2.0')
    expect(line).toContain('main')
  })

  it('says plainly when the choice IS the default', () => {
    expect(chosenLine('main', 'main')).toContain('main')
    expect(chosenLine('main', 'main')).not.toContain('Not the default')
  })
})
