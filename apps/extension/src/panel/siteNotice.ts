import { destination } from './branchNotice'
import { esc, trunc } from './escape'
import type { BranchPick } from './branchNotice'

/**
 * Every user-facing string about WHICH PROJECT THIS TAB BUILDS INTO, in one pure module.
 *
 * PURE BECAUSE THE PANEL CANNOT BE TESTED. `vitest.config.ts` runs in the `node` environment
 * and there is no renderer, so panel.ts and panelView.ts are reachable from no test at all —
 * anything that decides what a designer READS has to live out here or it is checked by
 * nobody. Same split as changeList.ts: strings here, DOM there.
 *
 * The name is the thing being got right. A designer presses Build on the strength of this
 * line; a name that is wrong is worse than no name, because no name asks a question and a
 * wrong name answers one (R205).
 */

/**
 * What the panel knows about the site in front of it. A DISCRIMINATED UNION rather than a
 * string, so the view structurally cannot render a project name in a state that has none —
 * which is exactly how the placeholder `fernway / web-app` survived to ship.
 */
export type SiteState =
  /** A request is out, or one is about to be. Never shows a name, not even a stale one. */
  | { kind: 'checking' }
  | { kind: 'signed-out' }
  /** The network, or Varic, could not answer. NOT the same as "no project". */
  | { kind: 'unknown' }
  /** A tab no extension may touch: chrome://, the Web Store, the PDF viewer. */
  | { kind: 'blocked' }
  | { kind: 'connected'; repo: string; project: string; branch: string; host: string }
  | { kind: 'unconnected'; host: string; origin: string }
  /**
   * The marks in hand were made somewhere else. `dest` is where they would actually land,
   * when the panel happens to have checked that origin already — never re-asked for.
   */
  | {
      kind: 'moved'
      from: string
      fromUrl: string
      to: string
      marks: number
      dest: { repo: string } | null
    }

/** The header line is 352px wide minus the mark, the account button and 34px of padding. */
const WHERE_MAX = 28

/** Every 404 says this, and never "nobody has claimed it" — see `destCard`. */
const BUILDABLE = 'a project you can build to'

/**
 * The ONE action a site with no project offers, spelled once for every place that offers it.
 *
 * TWO AFFORDANCES IS DELIBERATE — the header is on screen from both screens and never
 * scrolls, the card carries the explanation and the width for it — but two behaviours would
 * not be. The labels differ because the widths do; `act` is the same string in all of them,
 * so the header and the Build button cannot drift into doing different things.
 *
 * IT NO LONGER LEAVES THE BROWSER. `act: 'connect'` used to reach `siteAction`, which opened
 * the web hand-off page so a human could retype this origin into Settings › Site origins. It
 * now opens the project picker in the panel (projectAction.ts claims this act ahead of
 * siteAction in the chain), and the only thing that still opens a tab is the picker's own
 * `project:new` row. That is why the `↗` is gone from every label here and appears only in
 * the sheet: in this panel the arrow means "this leaves", and it must keep meaning it.
 *
 * `head` IS UNCHANGED AT 'Connect' because the header slot is 183px and has no slack. `build`
 * is NOT: the Build press opens the picker now, and a button must name what the press does
 * next.
 */
const CONNECT = {
  act: 'connect',
  head: 'Connect',
  build: 'Pick a project',
  why: 'Connect this site to a Varic project',
}

export interface WhereLine {
  /** What is on screen — truncated to what the header can hold. */
  text: string
  /** The whole thing, for `aria-label` and `title`. Never truncated. */
  label: string
  /**
   * The slot's whole inner markup: the sentence, plus a control in the one state that has
   * one. The slot is `aria-live`, and a live region with a button in it would re-announce
   * "Connect, button" on every write — so `label` stays the thing that is read out, the
   * button is named by its own text, and `panelView.site` writes neither unless the markup
   * actually changed.
   */
  html: string
}

function said(text: string, label: string, control = ''): WhereLine {
  return { text, label, html: control === '' ? esc(text) : `<span>${esc(text)}</span>${control}` }
}

/**
 * The header's second line: WHERE YOU ARE — except in the one state where where-you-are is
 * not the news.
 *
 * IT NAMED THE REPOSITORY UNTIL 2026-08-26; it now carries the current URL under the Varic
 * Pointer title instead. Nothing is lost by that swap: the destination card
 * directly under it says `Opens a PR in <repo> against <branch>`, and is now the only place
 * the project is named — so the header answers "which page am I marking up" and the card
 * answers "where does it go", and neither says the other's half twice.
 *
 * AN UNCONNECTED SITE TAKES THE LINE OVER, control and all. It carried the URL for exactly
 * one day: on an unclaimed origin the panel read `github.com` sitting quietly under "Varic
 * Pointer", where it should say `project not connected` with a Connect button. A URL is the
 * least useful thing on screen at the moment the panel has bad news — Chrome's address bar
 * already says it, and this row is
 * the only element visible on BOTH screens, so it is the only place a fix is always one
 * press away from.
 *
 * `moved` IS NOT FOLDED IN. Its marks are real, its way out is two controls wide, and the
 * question it has to answer is *which* two sites — so it keeps the card and this line keeps
 * reporting the tab it is actually on.
 *
 * THE TWO STATES THAT HAVE NO URL KEEP THEIR SENTENCE. Signed out there is no page to speak
 * for, and on a chrome:// tab there is no page at all — printing a route nothing read would
 * be the same fabrication `fernway / web-app` was (R205).
 */
export function whereLine(state: SiteState, route = ''): WhereLine {
  if (state.kind === 'signed-out') {
    return said('Not signed in', 'Sign in to see which project this site builds into.')
  }
  if (state.kind === 'blocked') {
    return said(
      "Varic can't run here",
      'Chrome blocks extensions on this tab — open the site you want to mark up.',
    )
  }
  if (state.kind === 'unconnected') {
    // DELIBERATELY NOT PARAMETERISED BY `route`. The slot is rewritten only when its markup
    // changes, and a sentence that ignored the URL while still varying with it would tear
    // this button out from under the designer's cursor on every navigation of the tab.
    return said(
      'Project not connected',
      `${state.host} isn't connected to ${BUILDABLE}. Connect it to build from this site.`,
      // `id` SO FOCUS CAN COME BACK HERE when the dropdown closes, and it is also what the
      // menu is ANCHORED to — projectSheet measures this button's rect. `aria-haspopup` is
      // `listbox` rather than `dialog`: it opens a menu of projects, not a modal. The id is
      // looked up fresh on every close (panelView) — this slot is rewritten when its markup
      // moves, and focus returned to a detached element goes to <body>, which is nowhere.
      `<button class="cx" id="cxConnect" data-site-act="${CONNECT.act}" ` +
        `aria-haspopup="listbox" aria-expanded="false" title="${esc(CONNECT.why)}">` +
        `${esc(CONNECT.head)}</button>`,
    )
  }
  // `route` is host+path and comes from the page itself, so it is empty for exactly as long
  // as the panel has not heard from a content script. The state's own host covers the frames
  // in between; before either lands there is nothing honest to print but the wait.
  const where = route !== '' ? route : hostIn(state)
  if (where === '') {
    return state.kind === 'unknown'
      ? said(
          "Couldn't check this site",
          'Varic could not be reached to check this site. It will try again.',
        )
      : said('Checking this site…', 'Checking which project this site builds into.')
  }
  // CONNECTED SAYS SO. The unconnected line has said its half in words since it was added,
  // so a connected site answering with nothing but a URL was the asymmetry: a designer
  // could not tell "we checked and it is
  // fine" from "we have not checked". The tick is the affirmative, the repo is the answer, and
  // the URL rides `title` where the tick's own sentence already goes.
  if (state.kind === 'connected') {
    // THE TICK IS THE WHOLE AFFIRMATIVE, and the URL stays. Naming the repo here would put it
    // on screen twice — the card twelve pixels below already says `PR into <repo>` — and
    // this line's first job is naming the page, not the connection. A tick costs two
    // characters and answers the question the unconnected line answers in words.
    const repo = state.repo !== '' ? state.repo : state.project
    return said(
      `✓ ${trunc(where, WHERE_MAX - 2)}`,
      `${state.host} builds into ${repo} — connected.`,
    )
  }
  return said(trunc(where, WHERE_MAX), where)
}

function hostIn(state: SiteState): string {
  switch (state.kind) {
    case 'connected':
      return state.host
    // Where the TAB is, which is what this line reports — `from` is where the marks came
    // from, and the card is what says so.
    case 'moved':
      return state.to
    default:
      return ''
  }
}

function head(text: string): string {
  return `<div class="dc-h">${esc(text)}</div>`
}

function body(text: string): string {
  return `<p class="dc-p">${esc(text)}</p>`
}

/**
 * A control in the card. TWO TONES, NEITHER OF THEM LOUD — `danger` (solid --danger-ink, at
 * Build's size) was deleted with its stylesheet rule on 2026-08-26.
 *
 * It was there because "a designer whose site has no project cannot do anything else from
 * this panel", and that sentence is simply false: they can mark the page up, the marks are
 * kept, and Build re-checks the origin and falls through if it now resolves. What the red
 * slab actually did was outweigh Build — the one real primary action on the screen — and tell
 * someone to stop working who did not have to. It was too tempting to obey.
 */
function action(act: string, label: string, tone: 'go' | 'quiet' = 'go'): string {
  return `<button class="dc-btn ${tone}" data-site-act="${act}">${esc(label)}</button>`
}

/**
 * The destination line — the `.branch` chip, which now says where the build GOES rather than
 * only which branch it lands on.
 *
 * WHY THE PROJECT MOVED INTO IT. The branch was the only half the panel could state, so the
 * chip read "Opens a PR against the project default branch" — true, and unable to answer the
 * question a designer actually has, which is *whose* repo. Naming the repo is what makes the
 * branch worth printing.
 *
 * A 404 NEVER SAYS THE SITE IS UNCLAIMED. The endpoint answers 404 both for an origin nobody
 * has claimed and for one claimed by a project this account cannot see, and it conflates them
 * deliberately (claiming otherwise would leak the existence of other people's projects). So
 * the copy says what is true for the reader: there is no project *you* can build to.
 *
 * `pick` IS THE ONE STATE'S EXTRA ARGUMENT and is optional on purpose: panelShell.ts paints
 * the pre-mount frame before anything has been asked of the page, and a card that needed a
 * picker to render would be a card the first frame renders without. Its copy and its markup
 * live in branchNotice.ts — every control in it is a `data-site-act` on this same card, so
 * panel.ts's one delegated handler reaches them with no new binding.
 */
export function destCard(state: SiteState, pick?: BranchPick): string {
  switch (state.kind) {
    case 'connected':
      // DELEGATED LIKE EVERY OTHER CONTROL IN THIS CARD: the card is rewritten on every
      // repaint, so a listener bound to an id in here would die on the next one. `#branchName`
      // and `#chBranch` keep their ids because the mock and the shell test both name them.
      return destination(state.repo, state.branch, pick)
    case 'checking':
      return 'Checking where this build goes…'
    case 'signed-out':
      return 'Sign in to see which project this builds into.'
    case 'unknown':
      return "Varic couldn't check this site. It will try again — Build still works."
    case 'blocked':
      return "Varic can't run on this tab — open the site you want to mark up."
    case 'unconnected':
      // NO CARD. The header says it and offers the fix, on every screen, and a second copy
      // twelve pixels below was the loudest thing on a panel whose primary action is Build —
      // for a state that does not block anything. Marking up works unconnected; only the
      // final Build needs a claimed origin, and it re-checks on press. `#dest` answers
      // "where does this go", and when the answer is "nowhere yet" the honest render is
      // nothing at all rather than a block explaining an absence.
      return ''
    case 'moved':
      return (
        head('These marks are from another site') +
        body(movedBody(state)) +
        '<div class="dc-row">' +
        action('back', `Back to ${state.from}`) +
        action('clear', 'Clear the marks', 'quiet') +
        '</div>'
      )
  }
}

function movedBody(state: Extract<SiteState, { kind: 'moved' }>): string {
  const marks = `${state.marks} mark${state.marks === 1 ? '' : 's'}`
  // NAMED WHEN KNOWN. "The wrong project" is a warning; "acme/web-app" is a warning the
  // designer can check against what they meant to do.
  const lands =
    state.dest === null
      ? 'Building from here would open the pull request against the wrong site.'
      : `Building from here would open the pull request in ${state.dest.repo}.`
  return `${marks} made on ${state.from}; this tab is on ${state.to}. ${lands}`
}

export interface BuildIntent {
  /** '' means the count decides the label, which is the normal case. */
  label: string
  /** Whether the SITE permits pressing at all. The mark count still gates separately. */
  enabled: boolean
  /** What `#status` must say about a button the site turned off. '' when it did not. */
  reason: string
}

/**
 * What the Build button says and whether the site lets it be pressed.
 *
 * ONE RULE RUNS THIS, and it is panel.ts's own: a dead button with marks behind it is the
 * moment a designer decides the tool is broken. So an unconnected site keeps a live button
 * that re-checks and then routes them to the fix, and being signed out starts a sign-in.
 *
 * `moved` IS THE ONE EXCEPTION, because it is the one whose failure is not a confused
 * designer but a real pull request in somebody else's repository. It is not a dead end
 * either: the reason is on screen and the card under it carries both ways out.
 *
 * Precedence: blocked > moved > signed-out > checking > unconnected/unknown/connected.
 */
export function buildIntent(state: SiteState, marks: number): BuildIntent {
  switch (state.kind) {
    case 'blocked':
      return { label: '', enabled: false, reason: '' }
    case 'moved':
      return {
        label: '',
        enabled: false,
        reason:
          `These marks were made on ${state.from} — Build is off here. ` +
          `Go back to ${state.from}, or clear them.`,
      }
    case 'signed-out':
      return { label: 'Sign in to build', enabled: true, reason: '' }
    case 'unconnected':
      return { label: marks === 0 ? '' : CONNECT.build, enabled: true, reason: '' }
    default:
      return { label: '', enabled: true, reason: '' }
  }
}

/**
 * What the designer reads after `Connect this site ↗`.
 *
 * The control opens the web hand-off page, which launches the DESKTOP app on Settings ›
 * Site origins carrying the origin — so the line says "press Claim there", not "paste". It
 * does NOT say the field is filled in: the panel cannot see that, and without the app the
 * tab ends on Download. THE ORIGIN STILL GOES TO THE CLIPBOARD, because the hand-off can
 * lose it (app not installed, deep link refused, an old build without the section param)
 * and the form wants the exact string — `https://acme.com`, scheme included, no trailing
 * slash — which a designer retyping from the address bar gets wrong. When the clipboard
 * refuses (it can, and the failure is silent), the line still names the origin so it can be
 * read off the screen.
 */
export function connectStatus(origin: string, copied: boolean): string {
  const opening = `Opening varic on Site origins for ${origin} — press Claim there.`
  return copied ? `${opening} (Copied it too.)` : opening
}

/**
 * Build pressed on a site that is still unconnected after a fresh check.
 *
 * IT NO LONGER PROMISES A TAB. The press opens the project picker in the panel now, so a line
 * saying "I've opened varic on Site origins" would describe something that did not happen —
 * and the reader would be looking at a sheet while being told to go somewhere else.
 */
export function stillUnconnected(host: string): string {
  return `${host} still isn't connected — pick the project it should build into.`
}
