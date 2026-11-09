import { esc } from './escape'

/**
 * Every user-facing string about WHICH PROJECT THIS SITE GETS CONNECTED TO, in one pure
 * module.
 *
 * PURE BECAUSE THE PANEL CANNOT BE TESTED — `vitest.config.ts` runs the `node` environment
 * and there is no renderer, so anything that decides what a designer READS has to live out
 * here or it is checked by nobody. Same split, same reason, as siteNotice.ts and
 * branchNotice.ts.
 *
 * WHAT THIS REPLACES. `Connect` used to be a link out: `chrome.tabs.create` onto the web
 * hand-off page, which launches the desktop app on Settings › Site origins so a human can
 * retype an origin the extension was already looking at. The list is in the panel now and
 * only one row still leaves.
 *
 * ONE MARKER, NOT TWO. branchNotice.ts draws `aria-current` for the branch this build uses
 * and `aria-selected` for the keyboard cursor. There is no `aria-current` here at all: the
 * picker only opens on an UNCONNECTED site, so by definition no project is in use yet. The
 * natural mistake when porting from the branch sheet is to bring both markers across and
 * wire the ✓ to something that can never be true.
 */

/** One project, as the picker needs it. `repo` is '' for a project with no GitHub repo. */
export interface ProjectRow {
  id: number
  name: string
  repo: string
}

/** What the picker has to show. `closed` is the picker being shut, not an empty list. */
export type ProjectList =
  | { kind: 'closed' }
  | { kind: 'loading' }
  /**
   * The caller's projects. AN EMPTY `ready` IS A REAL ANSWER HERE, unlike `BranchList`'s —
   * "you have no projects yet" is a true claim about the account, and it is the state the
   * Create control exists for. A failure is still a separate kind, for branchNotice's reason:
   * a claim about us is not a claim about the account.
   */
  | { kind: 'ready'; projects: ProjectRow[] }
  | { kind: 'failed'; detail: string }

/**
 * How the attach went. Only the failures need a state — success closes the sheet.
 *
 * `claimed` AND `failed` ARE DIFFERENT KINDS OF FACT, and the difference decides whether the
 * rows stay pressable. A 409 is a fact about the ORIGIN: it is claimed, so NO project in the
 * list can take it, and leaving the rows live would invite a second identical failure on the
 * next press. Everything else — a dead network, a 500, a token the server no longer likes —
 * is a fact about US, where pressing again IS the retry. Same distinction `siteAction.settle`
 * draws between a 404 and everything else, applied to a write instead of a read.
 */
export type AttachState =
  | { kind: 'idle' }
  /**
   * A project has been pressed and NOTHING HAS BEEN SENT YET — the designer is being asked
   * to confirm.
   *
   * WHY A CONFIRM AT ALL, when most dropdown picks do not get one: this write is the one the
   * extension cannot undo. Claiming a public origin takes it globally, the extension token
   * deliberately cannot release it (that is web-app only, by design), and a misclick in a
   * list where two projects can share a name lands the site on the wrong one. The row press
   * and the irreversible act were the same gesture; now they are two.
   *
   * It carries the whole ROW, not an id: the confirm names the project, and re-finding it in
   * a list that may have been filtered underneath is how the sentence ends up naming the
   * wrong one.
   */
  | { kind: 'confirming'; project: ProjectRow }
  | { kind: 'sending'; projectId: number }
  /** `mine` is the server's own flag, never inferred from the sentence — see `errBlock`. */
  | { kind: 'claimed'; detail: string; mine: boolean }
  | { kind: 'failed'; detail: string }

export interface ProjectPick {
  list: ProjectList
  attach: AttachState
  /** The origin being connected, so the sheet can name the subject of the write. */
  origin: string
  /**
   * WHAT THE CONFIRM WILL ACTUALLY CLAIM — the origin, or the pattern the designer edited it
   * into. It rides here for the same reason `filter` does: a render is then a pure function
   * of the pick, and the modal keeps no state of its own.
   */
  confirmOrigin: string
  onConfirmOrigin(text: string): void
  /**
   * The filter text, so a render is a pure function of `pick` and THE SHEET HOLDS NO FILTER
   * STATE — the same arrangement `BranchPick.filter` documents.
   */
  filter: string
  onFilter(text: string): void
}

/**
 * The wire format of a picker control's `data-site-act`.
 *
 * IT CANNOT BE `branchAct`'s. That format is safe because `git check-ref-format` forbids `:`
 * in a ref, so the first colon is always the separator and everything after it is the whole
 * name. Project names have no such guarantee — they are free text and may contain a colon, a
 * quote, an emoji or two hundred characters — so rows key on the ID, which is the only
 * identifier the panel has that cannot collide. Two projects are allowed to share a name.
 */
export const projectAct = (id: number): string => `project:${id}`

/**
 * The project id a control names, or `null` when the act belongs to somebody else.
 *
 * THE DIGITS-ONLY TEST IS WHAT MAKES THE SENTINELS SAFE. `project:new` and `project:release`
 * share this prefix deliberately — they are the picker's acts too — and this is the line that
 * keeps them from parsing as a project called `new`.
 */
export function projectInAct(act: string): number | null {
  if (!act.startsWith('project:')) return null
  const rest = act.slice('project:'.length)
  return /^[0-9]+$/.test(rest) ? Number(rest) : null
}

/** Go through with the attach the confirm step is asking about. */
export const CONFIRM_ACT = 'project:confirm'
/** Back out of it, with nothing sent. */
export const CANCEL_ACT = 'project:cancel'

/** Opens the web app to make a project. The ONE control in this dropdown that leaves. */
export const CREATE_ACT = 'project:new'
/** Opens the web app on Site origins, so a claim the caller owns can be released. */
export const RELEASE_ACT = 'project:release'

/** The sheet's title — it is also what the dialog is labelled by. */
export const SHEET_TITLE = 'Connect this site to a project'

/**
 * The MENU's frame: everything that does not change while the designer types.
 *
 * SPLIT FROM THE ROWS ON PURPOSE, exactly as `branchNotice.sheetFrame` is — a repaint that
 * rewrote this markup would rewrite the input the designer is typing into, taking the caret
 * and any IME composition with it.
 *
 * WHAT WAS STRIPPED OUT OF IT, and why. The first cut carried a title, a ✕ and a line naming
 * the origin, because it was a bottom sheet and a sheet is a small screen that owes you those.
 * A dropdown is not a screen, it is a list of choices — every one of those three was chrome
 * that made it read as a panel that happened to be anchored. So:
 *  - the title is gone; the control it drops from already says Connect
 *  - the ✕ is gone; a menu closes by pressing outside it, by Escape, or by the control that
 *    opened it — `projectSheet.shut()` now clicks the opener, which is the same toggle
 *  - the origin line is gone from HERE and lives in the confirm modal instead, which is the
 *    moment it actually matters (R205 wants the subject named before the WRITE, and nothing
 *    is written from this list any more — a row press only asks)
 *
 * THE CREATE CONTROL IS STILL NOT A ROW, and it is still first. As an `option` inside the
 * listbox it would be the top match every time the filter matched nothing, and type-then-Enter
 * — which is the whole interaction here — would open a browser tab the designer cannot undo.
 * Outside the scroller it also survives filtering and scrolling for free, and it is already on
 * screen for the account that has no projects yet, which is the one that most needs it.
 */
export function sheetFrame(_origin: string): string {
  return (
    // A TRANSPARENT CATCHER, NOT A SCRIM. A dimmed backdrop is a modal's grammar and this is
    // a menu: it would say "the rest of the panel is unavailable", which is false. The layer
    // exists only so a press anywhere outside closes it, which is what every dropdown does.
    '<div class="ps-catch"></div>' +
    // NOT `role="dialog"`, and no `aria-modal`. Those were the bottom sheet's semantics. A
    // dropdown anchored to its own button is a combobox and its listbox; calling it a dialog
    // told a screen-reader user the panel behind it was inert.
    '<div class="bs ps-menu">' +
    `<button class="ps-new" id="psNew" data-site-act="${CREATE_ACT}" ` +
    'aria-label="Create a project — opens Varic in a new tab" ' +
    'title="Create a project — opens Varic in a new tab">' +
    '<span class="ps-plus">+</span>Create a project<span class="ps-out">↗</span></button>' +
    '<input class="bs-f" id="psFilter" type="text" role="combobox" aria-expanded="true" ' +
    'aria-autocomplete="list" aria-controls="psRows" aria-label="Filter projects" ' +
    'placeholder="Filter projects" autocomplete="off" spellcheck="false">' +
    '<div class="bs-rows" id="psRows"></div>' +
    '</div>'
  )
}

/**
 * The CONFIRM, as a modal over the whole panel — the second revision.
 *
 * A MODAL AND NOT A PANE INSIDE THE MENU, which is where it lived for one build. The menu is
 * a list of choices and this is a question about one of them; drawn inside, it inherited the
 * menu's width and its anchoring, so the most consequential sentence in the flow was rendered
 * in the narrowest box on screen, hanging off a button. It also meant the answer to "connect
 * to this one?" sat exactly where another row had been a moment earlier.
 *
 * IT IS A REAL DIALOG, unlike the menu: `role="dialog"` + `aria-modal="true"` are true here —
 * there IS nothing else to do while it is up, and the dimmed scrim says so honestly.
 *
 * IT NAMES THE ORIGIN AND THE PROJECT, because those are the two things a misclick gets wrong
 * and neither is recoverable from inside the extension. `repo` rides along when the project
 * has one — two projects may share a name, and the repo is the only thing that tells them
 * apart (the same reason the row carries it). The origin is EDITABLE here, so a designer can
 * widen it to a wildcard at the one moment they are certain what they are looking at.
 *
 * THE CANCEL IS FIRST IN THE DOM and the affirmative is the styled one, so Tab reaches the
 * safe control first and the eye reaches the deliberate one.
 */
export function confirmFrame(pattern: string, project: ProjectRow): string {
  const named = project.name === '' ? 'this project' : project.name
  const repo = project.repo === '' ? '' : `<p class="ps-cf-r">${esc(project.repo)}</p>`
  return (
    '<div class="ps-scrim"></div>' +
    '<div class="ps-modal" role="dialog" aria-modal="true" aria-labelledby="psCfT">' +
    '<h2 class="ps-modal-t" id="psCfT">Connect this site?</h2>' +
    `<p class="ps-cf-q">This will build into <b>${esc(named)}</b>.</p>` +
    repo +
    // AN INPUT, NOT A SENTENCE, because one deploy is rarely one origin. A preview host is a
    // family (`uf-1234.example.com`, `uf-1236.example.com`, one per branch) and the production and
    // staging hosts are one product; claiming them one at a time is a chore that never ends
    // and every unclaimed one is a Build that 404s. The moment to widen it is the moment you
    // are already looking at it.
    //
    // PRE-FILLED WITH THE EXACT ORIGIN, so the safe thing is the default and the wildcard is
    // a deliberate edit. `spellcheck=off` because this is a URL, not prose.
    '<label class="ps-cf-l" for="psOrigin">Site origin</label>' +
    `<input class="ps-cf-in" id="psOrigin" type="text" value="${esc(pattern)}" ` +
    'autocomplete="off" spellcheck="false" aria-describedby="psOriginHint">' +
    '<p class="ps-cf-hint" id="psOriginHint">Use ' +
    '<code>*</code> for every subdomain — <code>https://*.example.com</code> covers ' +
    'every preview host under it.</p>' +
    // SAYS WHAT CANNOT BE TAKEN BACK HERE. The extension can claim and deliberately cannot
    // release; a designer who reads this and presses on has been told the honest cost.
    '<p class="ps-cf-n">Builds from this site will open pull requests there. To undo it you ' +
    'have to release the site in Varic — the extension can connect, but not disconnect.</p>' +
    '<div class="ps-cf-row">' +
    `<button class="ps-cf-no" data-site-act="${CANCEL_ACT}">Cancel</button>` +
    `<button class="ps-cf-go" id="psGo" data-site-act="${CONFIRM_ACT}">Connect</button>` +
    '</div>' +
    '</div>'
  )
}

/**
 * What is inside the sheet's scroller: the error block if there is one, then the projects or
 * the one sentence that stands in for them.
 *
 * NO REMOTE SEARCH, NO DEBOUNCE, NO CAP. An account has tens of projects, not thousands, and
 * there is no server-side project search — so the loaded list IS the answer and the local
 * filter over it is complete. Porting `BranchRemote`, `FILTER_MS` and the search generation
 * counter would be carrying machinery that exists to reach past a 300-branch page there is no
 * equivalent of here. If a workspace ever has hundreds of projects, the fix is a server-side
 * search FIRST and a cap second: a cap without one makes "no project matches" a lie.
 */
export function sheetRows(pick: ProjectPick): string {
  const { list, attach } = pick
  if (list.kind === 'closed') return ''
  // `confirming` DRAWS NOTHING HERE. The confirm is its own modal now (`confirmFrame`), and
  // the menu is not on screen at all while it is up — projectSheet swaps the whole host.
  if (attach.kind === 'confirming') return ''
  const err = errBlock(attach)
  if (list.kind === 'loading') return err + note('Reading your projects…')
  if (list.kind === 'failed') {
    // NAMES WHAT IS STILL TRUE. A designer who cannot pick has not lost anything yet, and
    // telling them only that something failed invites them to go looking for the damage.
    return (
      err +
      note(`Couldn't read your projects — ${esc(list.detail)}`, true) +
      note('You can still mark this page up — the marks are kept.')
    )
  }
  if (list.projects.length === 0) {
    return err + note("You don't have a project yet — create one and this site can build into it.")
  }
  const q = pick.filter.trim().toLowerCase()
  const shown =
    q === ''
      ? list.projects
      : list.projects.filter(
          (p) => p.name.toLowerCase().includes(q) || p.repo.toLowerCase().includes(q),
        )
  if (shown.length === 0) {
    // NO POSITIONAL WORD. "Create a project, above" would be a lie the next time this sheet
    // is laid out differently; the control's persistence is what answers where it is.
    return (
      err +
      note(`No project matches “${esc(pick.filter.trim())}”.`) +
      note('Create a project, or clear the filter.')
    )
  }
  return err + listOf(shown, attach)
}

/**
 * THE FAILURE, AND IT DOES NOT DISAPPEAR.
 *
 * A toast was the obvious answer. The panel has none, it cannot borrow the overlay's (that one
 * renders into a shadow root in the CUSTOMER'S tab and is gone the moment they look at the
 * panel), and `overlay/toast.ts`'s own header forbids this use in as many words: *"Nothing a
 * designer must ACT on ever lives in a toast — a message that disappears is not how you tell
 * someone their work was not recorded."* One variant of this message ends "Release it there
 * first"; the other ends "contact support". A ten-second timer on either is a joke.
 *
 * AND THE JUXTAPOSITION IS THE REAL ARGUMENT. When the "another Varic workspace" 409 lands,
 * the panel is displaying a list of the designer's own projects, NONE of which is the holder.
 * A toast floating over that list reads as "that project failed", so the next move is to press
 * a different row, which fails identically. The failure is a fact about the origin, not about
 * the row that was pressed, and only a block above a dead list says so structurally.
 *
 * `mine` COMES FROM THE SERVER, never from reading the sentence. The panel would be
 * pattern-matching prose, and the first rewording would silently remove the button with no
 * test failing — which is why `/extension/site-origins/` returns `error` beside `detail`.
 */
function errBlock(attach: AttachState): string {
  if (attach.kind === 'claimed') {
    // The server's sentence, verbatim: there is ONE place that decides how much a refusal may
    // say about a workspace the caller cannot see, and it is the backend.
    const said = `<p>${esc(attach.detail)}</p>`
    const why = attach.mine
      ? '<p>Until then no project here can take it.</p>'
      : '<p>It is not one of the projects below — nothing here can take this site while ' +
        'that claim stands.</p>'
    // NO CONTROL WHEN IT IS NOT THEIRS. Offering a release the designer cannot perform is a
    // dead end wearing a button.
    const fix = attach.mine
      ? `<button data-site-act="${RELEASE_ACT}">Open Site origins ↗</button>`
      : ''
    return `<div class="ps-err" role="alert">${said}${why}${fix}</div>`
  }
  if (attach.kind === 'failed') {
    // `Nothing changed` IS LOAD-BEARING. The designer has just watched a write fail and needs
    // to know it did not half-happen.
    return (
      '<div class="ps-err" role="alert">' +
      `<p>${esc(attach.detail)}</p>` +
      '<p>Nothing changed. Press a project to try again.</p>' +
      '</div>'
    )
  }
  return ''
}

/**
 * A LISTBOX, because the input keeps focus: the filter is a `combobox` and the rows are its
 * options, pointed at one at a time by `aria-activedescendant`. Arrowing REAL focus onto a row
 * would mean every letter after the first arrow key went nowhere.
 */
function listOf(shown: ProjectRow[], attach: AttachState): string {
  return (
    '<div class="bs-list" role="listbox" aria-label="Your projects">' +
    shown.map((p, i) => row(p, i, attach)).join('') +
    '</div>'
  )
}

/**
 * One project.
 *
 * THE REPO TAG IS A DISAMBIGUATOR, NOT DECORATION. Duplicate project names are legal, so
 * without it a list holding two "Marketing site" rows is unreadable and the designer's press
 * is a coin flip. A project with no repo says so and stays pressable: attaching an origin does
 * not need one, and refusing would invent a rule the backend does not have.
 */
function row(project: ProjectRow, index: number, attach: AttachState): string {
  const sending = attach.kind === 'sending'
  const busy = sending && attach.projectId === project.id
  // EVERY ROW GOES DEAD ON A 409, not just the one that was pressed — the claim is on the
  // origin, so no project in this list can take it.
  const dead = (sending && !busy) || attach.kind === 'claimed'
  const tag = project.repo === '' ? 'no repo' : project.repo
  return (
    `<button class="bp-row" id="psr-${index}" role="option" tabindex="-1" aria-selected="false"` +
    ` data-site-act="${projectAct(project.id)}"` +
    ` title="${esc(project.name)} — ${esc(tag)}"` +
    (busy ? ' aria-busy="true" disabled' : '') +
    (dead ? ' disabled aria-disabled="true"' : '') +
    '>' +
    `<span class="ps-n">${esc(project.name)}</span>` +
    `<span class="bp-tag">${esc(tag)}</span>` +
    (busy ? '<span class="spin q"></span>' : '') +
    '</button>'
  )
}

/**
 * A sentence in the picker. Takes MARKUP, not text — the same rule branchNotice.ts follows:
 * our own copy is a literal, and every value that came from somewhere else is `esc`'d at the
 * point it is interpolated.
 */
function note(html: string, bad = false): string {
  return `<p class="bp-msg${bad ? ' bad' : ''}">${html}</p>`
}

/**
 * Where the keyboard cursor lands after a render, given the ids now on screen and the project
 * it was on. `-1` — what a keystroke resets the anchor to — means the top match.
 *
 * IT IS AN ID AND NOT AN INDEX for the reason `branchNotice.cursorAt`'s doc gives at length:
 * a re-render that moves the cursor back to row 0 under a designer who has arrowed down is
 * how the wrong row gets chosen on Enter. An id rather than a name, because two projects may
 * share a name and the anchor has to name exactly one of them.
 */
export function cursorAt(ids: number[], anchor: number): number {
  if (anchor === -1) return 0
  const at = ids.indexOf(anchor)
  return at === -1 ? 0 : at
}

/** What the status line says while an attach is in flight. */
export function connectingLine(host: string, project: string): string {
  return `Connecting ${host} to ${project}…`
}

/** What it says once the server has confirmed the site resolves. */
export function connectedLine(host: string, project: string): string {
  return `${host} now builds into ${project}.`
}

/**
 * A 201 that the follow-up check did not confirm.
 *
 * SAID RATHER THAN SMOOTHED OVER. The claim was accepted, so the write is real, but something
 * raced and the panel has not been told the site resolves — and a panel that wrote "connected"
 * from its own optimism is R205 again, a name nobody checked.
 */
export function connectedUnconfirmedLine(host: string, project: string): string {
  return `Connected ${host} to ${project} — Varic hasn't confirmed it yet. Press Build to try.`
}

/** What the designer reads after pressing the Create row. */
export function creatingLine(): string {
  return 'Opening Varic to create a project — come back and open this list again.'
}
