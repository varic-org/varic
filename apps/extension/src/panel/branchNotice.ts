import { esc } from './escape'

/**
 * Every user-facing string about WHICH BRANCH THIS BUILD OPENS AGAINST, in one pure module.
 *
 * PURE BECAUSE THE PANEL CANNOT BE TESTED — `vitest.config.ts` runs the `node` environment and
 * there is no renderer, so anything that decides what a designer READS has to live out here or
 * it is checked by nobody. Same split, same reason, as siteNotice.ts, whose `destCard` calls
 * straight into `destination` below for the one state that has a branch to name.
 *
 * ONE QUESTION, ANSWERED TWICE. The filter is no longer only client-side: what was typed goes
 * to the SERVER as well (branchAction.ts debounces it), because on a 2000-5000 branch repo the
 * designer's branch is very unlikely to be inside the first 300 the picker loaded and no
 * amount of client-side filtering can reach past that page. The server searches EVERY branch
 * for the typed SUBSTRING — the same question the local filter asks of the page it holds — so
 * the local answer is an instant, stale PREVIEW of the authoritative one and never a second
 * kind of truth. That is why `sheetRows` below is short: it draws the reply once it lands and
 * the preview until then, and no sentence has to say which of two questions produced a row.
 *
 * THE STATE WORTH BEING RIGHT ABOUT is the one where the chosen branch is not the project
 * default. Every other state is a string; that one is the state that produces a pull request
 * somebody was not expecting, so it says so on the card without being opened.
 */

/** What the picker has to show. `closed` is the picker being shut, not an empty list. */
export type BranchList =
  | { kind: 'closed' }
  | { kind: 'loading' }
  /**
   * The unfiltered page the picker loaded, plus — once something is typed — the whole-repo
   * answer for that query. `remote` ABSENT means nothing is typed. It is deliberately not a
   * fourth `kind`: the page is a fact about the repo that survives every keystroke, and the
   * remote answer is a fact about ONE query, so they arrive, go stale and fail apart.
   */
  | { kind: 'ready'; branches: string[]; truncated: boolean; remote?: BranchRemote }
  /**
   * We could not read the list. DELIBERATELY NOT AN EMPTY `ready`: an empty list is a claim
   * about the repository ("it has no branches") and a failure is a claim about us. The same
   * distinction `siteAction.settle` draws between a 404 and everything else.
   */
  | { kind: 'failed'; detail: string }

/**
 * The WHOLE-REPO answer for what is being typed, which the loaded page cannot give.
 *
 * `query` IS THE SERVER'S OWN ECHO of what produced this list, so a render is ATTRIBUTABLE.
 * Two replies for two different filters are byte-indistinguishable by content, and the
 * generation counter in branchAction.ts can only tell that SOMETHING moved on — the echo is
 * what makes a wrong render debuggable instead of mysterious. `sheetRows` treats an echo that
 * does not match what is on screen as still-searching, never as an empty answer.
 *
 * `total` IS EXACT — the match count over the whole repository, not a guess from a page
 * boundary. It replaces a `truncated` flag that could only ever say "there may be more", and
 * it is what lets the copy name a true number instead of the loaded count the old zero-match
 * sentence passed off as a repo total.
 */
export type BranchRemote =
  | { kind: 'searching'; query: string }
  | { kind: 'landed'; query: string; branches: string[]; total: number }
  /** The search failed. It must NOT replace the list — see `sheetRows`. */
  | { kind: 'failed'; query: string; detail: string }

export interface BranchPick {
  /** The branch this build will be resolved against. '' means the project default. */
  chosen: string
  list: BranchList
  /**
   * The filter text, so a render is a pure function of `pick` and the SHEET HOLDS NO FILTER
   * STATE. It rides here because this object already travels `branchAction.at()` -> panel.ts
   * -> panelView.site() -> sheet.paint() untouched, so the port arrives beside the data it
   * drives and no module in between learns a new parameter.
   *
   * HONEST ABOUT THE ALTERNATIVE: a fourth argument to `createBranchSheet` would have worked
   * too, and costs panel.ts no new lines (`panel.ts:177` is 81 characters and there is no
   * `max-len` rule for this tree) — an earlier version of this comment claimed the 500-line
   * ceiling forbade it, which was simply wrong. The trade actually made is that `BranchPick`
   * stopped being comparable by value (its tests use `toMatchObject`, not `toEqual`) and every
   * module on the path now carries a function it must ignore. If a second port ever wants to
   * ride here, that is the signal to take the argument instead.
   */
  filter: string
  /** The sheet forwards every keystroke here; the picker debounces it to the server. */
  onFilter(text: string): void
}

/**
 * The wire format of a picker control's `data-site-act`.
 *
 * `:` IS THE SEPARATOR BECAUSE GIT CANNOT PUT ONE IN A REF — `git check-ref-format` forbids
 * `:`, `?`, `*`, `[`, `\`, `~`, `^`, space and control characters. So the first colon is always
 * ours and everything after it is always the whole name, however odd the name is.
 */
export const branchAct = (name: string): string => `branch:${name}`

/** The branch a control names, or `null` when the act belongs to somebody else. */
export function branchInAct(act: string): string | null {
  return act.startsWith('branch:') ? act.slice('branch:'.length) : null
}

/** The default's name, or the phrase that stands in when the server never named one. */
function defaultName(defaultBranch: string): string {
  return defaultBranch === '' ? 'the project default' : defaultBranch
}

/**
 * The destination line — `Opens a PR in <repo> against <branch>`, plus the control that opens
 * the sheet.
 *
 * THE LIST IS NO LONGER IN HERE. It was an inline `.bp-rows` scroller inside this card, which
 * in a 352px docked column meant about seven rows of a repo that can have hundreds, no way to
 * search them, and — because `#dest` is `aria-live="polite"` — the whole list read out to a
 * screen reader the moment `change` was pressed, with focus left behind on the button. It is a
 * modal sheet over the panel now (`branchSheet` below, mounted in `#sheet`), so this card keeps
 * its one row and its one job: naming where the build goes, and saying when that is unusual.
 *
 * The `#branchName` id and the `#chBranch` control keep their names: the mock names them, the
 * shell test names them, and the whole card is rewritten on every repaint so nothing binds to
 * them anyway (`panel.ts` delegates every `data-site-act` from the card's container).
 */
export function destination(repo: string, defaultBranch: string, pick?: BranchPick): string {
  const chosen = pick?.chosen ?? ''
  const open = pick !== undefined && pick.list.kind !== 'closed'
  // OFF THE DEFAULT is the only state with anything extra to say. Choosing the default BY NAME
  // is a real choice (the packet reports it as one) with an unsurprising outcome, so there is
  // nothing here to warn about.
  const off = chosen !== '' && chosen !== defaultBranch
  const shown = chosen !== '' ? chosen : defaultBranch || 'the default branch'
  // THE SENTENCE IS GONE, THE SIGNAL IS NOT. The warning paragraph was cut for space — it
  // covered too much of the card — but R209 requires that a branch which is not
  // the project default be called out BEFORE Build is pressed — a surprising pull request is
  // the whole failure this card exists to prevent. So the callout moves onto the chip itself:
  // off-default renders in --warn, and the full sentence rides `title`/`aria-label` where a
  // hover and a screen reader still get it. Same guarantee, one line instead of three.
  const why = off
    ? `Not the default — this build only. The next one goes back to ${defaultName(defaultBranch)}.`
    : `The project default for this site.`
  return (
    `PR into ${esc(repo)} · ` +
    // `picked` MEANS THE DESIGNER CHOSE IT, and it has to keep meaning that — the e2e reads
    // it to prove that leaving and returning to an origin resets the choice. `off` is the new
    // bit: chosen AND not the default, which is the only combination that surprises anyone.
    `<code id="branchName"${chosen === '' ? '' : off ? ' class="picked off"' : ' class="picked"'}` +
    ` title="${esc(why)}" ` +
    `aria-label="${esc(shown)} — ${esc(why)}">${esc(shown)}</code>` +
    `<button class="ch" id="chBranch" data-site-act="branch" aria-haspopup="dialog" ` +
    `aria-expanded="${open}">change</button>`
  )
}


/** The sheet's title, spelled once — it is also what the dialog is labelled by. */
export const SHEET_TITLE = 'Pick a branch for this build'

/**
 * The sheet's FRAME: everything that does not change while the designer types.
 *
 * SPLIT FROM THE ROWS ON PURPOSE. The filter narrows the list on every keystroke, and a repaint
 * that rewrote this markup would rewrite the input the designer is typing into — taking the
 * caret, and any IME composition, with it. So `branchSheet.ts` writes this once per opening and
 * writes `sheetRows` into `#bsRows` as often as it likes.
 *
 * A REAL DIALOG, which is the half the inline list could not be: `role="dialog"` +
 * `aria-modal="true"` takes the sheet out of the `aria-live` card that used to announce the
 * whole list on every open, and gives the panel behind it something to be modal OVER.
 */
export function sheetFrame(): string {
  return (
    '<div class="bs-scrim"></div>' +
    '<div class="bs" role="dialog" aria-modal="true" aria-labelledby="bsTitle">' +
    `<div class="bs-h"><h2 class="bs-t" id="bsTitle">${SHEET_TITLE}</h2>` +
    '<button class="bs-x" id="bsClose" data-site-act="branch" ' +
    'aria-label="Close without changing the branch">✕</button></div>' +
    '<input class="bs-f" id="bsFilter" type="text" role="combobox" aria-expanded="true" ' +
    'aria-autocomplete="list" aria-controls="bsRows" aria-label="Filter branches" ' +
    'placeholder="Filter branches" autocomplete="off" spellcheck="false">' +
    '<div class="bs-rows" id="bsRows"></div>' +
    '</div>'
  )
}

/**
 * What is inside the sheet's scroller: the branches, or the one sentence that stands in for
 * them.
 *
 * THE SERVER ANSWERS THE SAME QUESTION AS THE LOCAL FILTER — every branch in the repo searched
 * for the typed SUBSTRING — so there is ONE answer to draw here, not a union of two. The loaded
 * page is filtered locally only to fill the gap before the reply lands: it paints on the
 * keystroke, the reply replaces it, and nothing has to explain which of two different questions
 * produced a row. That is the whole of the simplification `total` and a substring search bought.
 *
 * THE TABLE, with `q` the trimmed filter:
 *  - `q === ''`          — the whole page, plus the existing "showing the first N" note.
 *  - searching           — draw the local preview, and say all branches are being searched.
 *  - landed, none        — `No branch matches “q”.` FULL STOP: `total` is the whole repository,
 *                          so there is no cap to blame and no count to qualify it with. The old
 *                          sentence ("this repo has 300") named a LOADED count as if it were
 *                          the repo total, which the wire could not tell apart until now.
 *  - landed, all of them — draw them and say nothing. The list IS the answer.
 *  - landed, capped      — draw them and name both exact numbers.
 *  - failed              — draw the preview and say the SEARCH failed. A filter failure must
 *                          never replace a list that is sitting there working.
 */
export function sheetRows(
  list: BranchList,
  defaultBranch: string,
  chosen: string,
  filter = '',
): string {
  if (list.kind === 'closed') return ''
  if (list.kind === 'loading') return note('Reading the branches…')
  if (list.kind === 'failed') {
    // NAMES WHERE THE BUILD STILL GOES. A designer who cannot pick has not lost anything yet,
    // and telling them only that something failed invites them to go and look for the damage.
    return (
      note(`Couldn't read the branches — ${esc(list.detail)}`, true) +
      note(`Build still opens against ${esc(defaultName(defaultBranch))}.`)
    )
  }
  const q = filter.trim()
  if (q === '') {
    return list.branches.length === 0
      ? note(emptyRepo(defaultBranch))
      : listOf(list.branches, defaultBranch, chosen) + pageNote(list)
  }
  // A REPLY IS ONLY AN ANSWER TO THE QUESTION IT ECHOES, and an ABSENT reply is not an answer
  // either. Both read as STILL SEARCHING, which is what they are — not as an answer that came
  // back empty, and not as a question we never asked. Those are three different sentences and
  // the echo is the only thing that can tell them apart.
  const reply = list.remote
  const remote: BranchRemote =
    reply !== undefined && reply.query === q ? reply : { kind: 'searching', query: q }
  // THE PREVIEW UNTIL THE ANSWER LANDS: the same substring question, over the page we hold.
  const want = q.toLowerCase()
  const shown =
    remote.kind === 'landed'
      ? remote.branches
      : list.branches.filter((n) => n.toLowerCase().includes(want))
  if (list.branches.length === 0 && shown.length === 0) return note(emptyRepo(defaultBranch))
  return (
    (shown.length === 0 ? '' : listOf(shown, defaultBranch, chosen)) +
    searchNote(q, remote, defaultBranch)
  )
}

/** The repo has nothing to pick. Not a failure, and not a filter that matched nothing. */
function emptyRepo(defaultBranch: string): string {
  return `Varic saw no branches here — build opens against ${esc(defaultName(defaultBranch))}.`
}

/**
 * A LISTBOX, because the input keeps focus: the filter is a `combobox` and the rows are its
 * options, pointed at one at a time by `aria-activedescendant`. Arrowing REAL focus onto a row
 * would mean every letter after the first arrow key went nowhere.
 */
function listOf(shown: string[], defaultBranch: string, chosen: string): string {
  return (
    '<div class="bs-list" role="listbox" aria-label="Branches">' +
    shown.map((name, i) => row(name, i, name === defaultBranch, name === chosen)).join('') +
    '</div>'
  )
}

/**
 * A CAPPED PAGE IS NOT A COMPLETE REPO. Without this, a designer whose branch is missing
 * concludes the branch is gone rather than that the list is short.
 */
function pageNote(list: { branches: string[]; truncated: boolean }): string {
  return list.truncated ? note(`Showing the first ${list.branches.length} — there are more.`) : ''
}

/** The sentence under a FILTERED list. The table in `sheetRows`' doc is this function. */
function searchNote(q: string, remote: BranchRemote, defaultBranch: string): string {
  const typed = esc(q)
  if (remote.kind === 'searching') return note(`Searching all branches for “${typed}”…`)
  if (remote.kind === 'failed') {
    // NOT "COULDN'T READ THE BRANCHES" — the branches are on screen. What failed is the
    // search, and the list below it is still every bit as pressable as it was.
    return (
      note(`Couldn't search all branches — ${esc(remote.detail)}`, true) +
      note(`Build still opens against ${esc(defaultName(defaultBranch))}.`)
    )
  }
  const shown = remote.branches.length
  // NEVER FEWER THAN WHAT IS ON SCREEN. `total` is exact, and the rows themselves are a lower
  // bound on it, so taking the larger of the two is what keeps "no branch matches" from ever
  // appearing over rows that match — the one way an absent or stale `total` could still lie.
  const total = Math.max(remote.total, shown)
  if (total === 0) return note(`No branch matches “${typed}”.`)
  return shown < total ? note(`Showing ${shown} of ${total} matches — narrow the filter.`) : ''
}

/**
 * Where the keyboard cursor lands after a render, given the rows now on screen and the branch
 * it was on. `''` — what a keystroke resets the anchor to — means the top match.
 *
 * IT IS A NAME AND NOT AN INDEX BECAUSE THE WRONG BRANCH GOT CHOSEN. branchSheet.ts used to
 * put the cursor back on row 0 after every render whose HTML differed, which was safe only
 * while a keystroke was the only thing that could change the rows. A debounced whole-repo
 * reply changes them too: type `log`, arrow down twice to `feat/logout`, the reply lands and
 * re-renders, the cursor snaps to row 0, press Enter — `feat/login` is chosen and stamped
 * `branch_source: 'user_selected'`. Row 0 stays the answer for the case it was always right
 * for: the anchored branch is no longer on screen.
 *
 * OUT HERE RATHER THAN IN THE SHEET because the sheet is reachable from no test — `node`
 * environment, no renderer — and this is a decision, not plumbing. Same line branchNotice.ts
 * draws for every sentence in it.
 */
export function cursorAt(names: string[], anchor: string): number {
  if (anchor === '') return 0
  const at = names.indexOf(anchor)
  return at === -1 ? 0 : at
}

/**
 * One branch.
 *
 * TWO MARKERS THAT MEAN DIFFERENT THINGS. `aria-current` is the branch THIS BUILD USES — it
 * survives closing the sheet and is what the ✓ draws. `aria-selected` is where the keyboard
 * cursor is right now, which `branchSheet.ts` moves and no repaint decides.
 */
function row(name: string, index: number, isDefault: boolean, isChosen: boolean): string {
  return (
    `<button class="bp-row" id="bsr-${index}" role="option" tabindex="-1" aria-selected="false"` +
    ` data-site-act="${esc(branchAct(name))}"` +
    `${isChosen ? ' aria-current="true"' : ''}>` +
    `<span class="bp-n">${esc(name)}</span>` +
    (isDefault ? '<span class="bp-tag">default</span>' : '') +
    '</button>'
  )
}

/**
 * A sentence in the picker. Takes MARKUP, not text — the same rule the rest of this file and
 * siteNotice.ts follow: our own copy is a literal, and every value that came from somewhere
 * else is `esc`'d at the point it is interpolated. Escaping whole sentences instead would put
 * `&#39;` where an apostrophe belongs in the one thing a test can read.
 */
function note(html: string, bad = false): string {
  return `<p class="bp-msg${bad ? ' bad' : ''}">${html}</p>`
}

/** What the status line says once a branch has been pressed. */
export function chosenLine(chosen: string, defaultBranch: string): string {
  return chosen === defaultBranch || defaultBranch === ''
    ? `This build opens against ${chosen}.`
    : `This build opens against ${chosen} — the next one goes back to ${defaultBranch}.`
}
