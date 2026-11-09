import { branchInAct, chosenLine } from './branchNotice'
import { chooseBranch } from './tabAction'
import type { BranchList, BranchPick, BranchRemote } from './branchNotice'
import type { BranchesResult, ContentToWorker } from '../types/messages'
import type { SiteState } from './siteNotice'

/**
 * The branch picker's state machine — which branch THIS build opens against.
 *
 * Shaped like siteAction.ts: it touches chrome and nothing else, so a Node test can drive the
 * whole thing. What it deliberately does NOT hold is the answer. The choice is owned by the
 * page (`content/branchState.ts`), next to the packet it will ride on, and reaches this module
 * the same way the mark list and the origin do — on the next `draft-list`. A panel that kept its own copy would be a second
 * source of truth for the one field whose wrong value opens a pull request against a tree
 * nobody was looking at (R205, and `extension_resolve.branch_for`'s own history).
 *
 * TWO HOPS, TO TWO PLACES. The LIST is bearer-authenticated, so the service worker fetches it
 * and the token never comes near here. The CHOICE goes to the content script, because that is
 * what builds the packet.
 *
 * AND THE FILTER LIVES HERE TOO, debounced, because what was typed is now a THIRD request on
 * that first hop — a 2000-branch repo's branch is not inside the 300 the picker loads, so the
 * server searches every branch for it and the page is filtered locally beside it as an instant
 * preview of the same question. It is here and not in branchSheet.ts for the reason that
 * module's own header gives: `vitest.config.ts` runs the `node` environment with no renderer,
 * so a debounce implemented there would be covered by nothing but a real-Chrome e2e. The clock is injected (`BranchPickerDeps`), the same seam
 * `devtools/autoCapture.ts` uses and for the same reason.
 */
export interface BranchPicker {
  /**
   * Point at the tab in front of the panel and hand back what the card should draw.
   *
   * Called from `draw()`, so it must be cheap and must not repaint by itself — the only thing
   * that repaints here is a list ARRIVING, long after the press that asked for it.
   */
  at(state: SiteState, origin: string, chosen: string): BranchPick
  /** A control in the destination card. The line to show, or `null` when the act is not ours. */
  act(kind: string): Promise<string | null>
}

/**
 * Everything environmental, injected so a Node test can drive the debounce on a hand clock.
 * Copied from `devtools/autoCapture.ts`, which is the established seam here — and note there
 * is deliberately no `vi.useFakeTimers()` anywhere in this package.
 */
export interface BranchPickerDeps {
  /** Quiet time before what was typed goes to the server. */
  filterMs?: number
  schedule?(fn: () => void, ms: number): unknown
  cancel?(timer: unknown): void
}

/**
 * Long enough that a burst of keystrokes is ONE request, short enough that a designer who
 * stopped typing is not waiting. The endpoint bypasses its cache and calls GitHub live, so a
 * request per letter is a real cost and not just noise.
 */
export const FILTER_MS = 250

/**
 * `devtools/branch_naming_shape.BRANCH_MAX_LEN`, and THE ONLY THING LEFT TO CHECK ABOUT `q`.
 * Its bytes are nobody's business here: v1 rejected git's whole forbidden set because `q`
 * landed in a URL PATH SEGMENT server-side, and it is a query parameter now and a GraphQL
 * variable at GitHub, so there is nothing to quote and nothing to refuse.
 */
export const MAX_FILTER = 200

const CLOSED: BranchList = { kind: 'closed' }

function settle(reply: BranchesResult | undefined): BranchList {
  if (reply?.ok === true) {
    return { kind: 'ready', branches: reply.branches, truncated: reply.truncated }
  }
  // NEVER AN EMPTY `ready`. A non-200, a dead network, a worker that was asleep: none of them
  // is the repository telling us it has no branches, and rendering them as one would invite a
  // designer to go looking for branches that are there.
  return { kind: 'failed', detail: reply?.detail || 'Varic could not be reached.' }
}

/**
 * WHO IS ASKING, AND ABOUT WHERE — the identity the cached list belongs to.
 *
 * Keyed on the origin ALONE, the cache survived a change of account. The extension's
 * identity moves without a sign-out: `ExtensionConnectPage` mints a token on every visit and
 * the worker overwrites the stored one outright. Side panels are per WINDOW, so a panel left
 * open in window A keeps running while that swap happens in window B — and then listed the
 * previous account's repository, with every row a control the designer can press. `choose()`
 * would stamp `branch_source: 'user_selected'` on a branch that need not exist in the new
 * account's repo. `repo`/`project` are what the site lookup resolved for THIS identity, so
 * they move when it does — the same reasoning as `siteAction.keyFor`, whose (account, origin)
 * pair exists for exactly this.
 *
 * The separator is written as an escape, never as a literal byte: a raw NUL in the source
 * makes git classify the whole file as binary, and it then ships with no reviewable diff.
 */
function identityOf(state: SiteState, origin: string): string {
  if (state.kind !== 'connected') return origin
  return `${origin}\u0000${state.repo}\u0000${state.project}`
}

export function createBranchPicker(
  repaint: () => void,
  deps: BranchPickerDeps = {},
): BranchPicker {
  const filterMs = deps.filterMs ?? FILTER_MS
  const schedule = deps.schedule ?? ((fn: () => void, ms: number) => setTimeout(fn, ms))
  const cancel = deps.cancel ?? ((timer: unknown) => clearTimeout(timer as number))
  /** The identity the cache below belongs to. A change of either half drops it — see `at`. */
  let key = ''
  /** The origin to ASK about. `key` is not it — it carries the account half too. */
  let site = ''
  let open = false
  /** A resolved answer for `key`, or null for "not asked yet". Never persisted. */
  let cached: BranchList | null = null
  let asking = false
  /**
   * WHICH LOAD IS THE LIVE ONE. `asking` alone was a bare boolean cleared by whichever reply
   * happened to land, so a superseded one cleared the flag while a newer request was still
   * out — the `!asking` guard in `act` then let a SECOND concurrent request through to a
   * route that deliberately bypasses its cache and hits GitHub live, and whichever answer
   * arrived last won regardless of which was asked for last.
   */
  let gen = 0
  /** Whether there is a repository to list branches of at all. */
  let can = false
  /** The project's default branch, as the site lookup named it. */
  let fallback = ''
  /**
   * The filter text. IT LIVES HERE, NOT IN THE SHEET, so that a render is a pure function of
   * the `BranchPick` the sheet is handed — see `BranchPick.filter`. The sheet forwarding its
   * keystrokes to `onFilter` is also what makes the debounce testable at all.
   */
  let filter = ''
  /** The whole-repo answer for the CURRENT `filter`, or undefined for "we did not ask". */
  let remote: BranchRemote | undefined
  /** The armed debounce, or null. Cancelled on every keystroke and on close. */
  let timer: unknown = null

  function clearTimer(): void {
    if (timer !== null) cancel(timer)
    timer = null
  }

  /**
   * Shut the picker and drop everything that belonged to it being open.
   *
   * THE TIMER IS THE POINT. Nothing used to cancel it, so a debounce armed by the last
   * keystroke before a close fired into a torn-down sheet, and the reply then repainted rows
   * for a question nobody was asking. Clearing `remote` is what makes the in-flight reply drop
   * itself as well (see `search`).
   */
  function shut(): void {
    open = false
    filter = ''
    remote = undefined
    clearTimer()
  }

  /** The list as the sheet must see it: the loaded page, carrying this query's remote answer. */
  function showing(): BranchList {
    if (!open) return CLOSED
    if (cached === null) return { kind: 'loading' }
    return cached.kind === 'ready' ? { ...cached, remote } : cached
  }

  /**
   * Ask the server which branches CONTAIN `q`. The loaded page cannot answer this: it is the
   * first 300 of a repo that may have thousands.
   *
   * IT READS `gen`, IT NEVER BUMPS IT. That counter belongs to the LIST load and to the
   * identity change that invalidates one, so a search claiming it would orphan a list load
   * still in flight — the reply dropped, `asking` left set, and the picker sat on "Reading the
   * branches…" with nothing pending and no way back but closing the panel. A search supersedes
   * itself instead: `remote` names the only query anyone is still waiting for, so an older
   * reply finds its question gone and returns. Reading `gen` still buys the other half — an
   * account or origin change kills a search in flight, exactly as it kills a list load.
   */
  async function search(q: string): Promise<void> {
    const mine = gen
    const forKey = key
    let reply: BranchesResult | undefined
    try {
      reply = await chrome.runtime.sendMessage<ContentToWorker, BranchesResult>({
        kind: 'branches',
        origin: site,
        q,
      })
    } catch {
      reply = undefined
    }
    if (mine !== gen || forKey !== key) return
    if (remote?.kind !== 'searching' || remote.query !== q) return
    // THE ECHO IS THE ATTRIBUTION. Neither the counter nor `remote.query` can tell a reply for
    // `feat` from one for `feature` — by content the two are indistinguishable. An EMPTY echo
    // is tolerated on purpose: it means a server that does not echo, and refusing those would
    // hang the sheet on "Searching…" rather than degrade to the counter alone.
    if (reply?.ok === true && reply.query !== '' && reply.query !== q) return
    if (reply?.ok !== true) {
      remote = { kind: 'failed', query: q, detail: reply?.detail || 'Varic could not be reached.' }
    } else if (reply.match !== 'substring') {
      // ASKED FOR A SEARCH AND TOLD `all`: this is the UNFILTERED page, not a search result,
      // and rendering it as one would list every branch in the repo as a match. A server that
      // did not search is a search that did not happen — which is a FAILED one, and the failed
      // arm is already the state that keeps the local preview on screen beside what it says.
      remote = { kind: 'failed', query: q, detail: 'the server did not search.' }
    } else {
      remote = { kind: 'landed', query: q, branches: reply.branches, total: reply.total }
    }
    repaint()
  }

  /**
   * A keystroke in the sheet's filter.
   *
   * REPAINTS SYNCHRONOUSLY, WHICH IS NOT OPTIONAL: the sheet keeps no filter state, so the
   * letter reaches the screen only once `at()` has handed it a pick carrying the new text.
   */
  function onFilter(text: string): void {
    filter = text
    const q = text.trim()
    clearTimer()
    remote = undefined
    if (q !== '') {
      // NO REQUEST, AND NOT A LIE EITHER. No branch name can be this long, so no branch can
      // contain it — and the 400 the server would answer with is that same fact spelled as a
      // failure, which `sheetRows` would draw as an error over a list that is fine. CODE
      // POINTS, matching the server's `len()`: `.length` counts UTF-16 units, which would make
      // a 101-emoji filter unaskable here while the route answers it.
      if ([...q].length > MAX_FILTER) {
        remote = { kind: 'landed', query: q, branches: [], total: 0 }
      } else {
        remote = { kind: 'searching', query: q }
        timer = schedule(() => {
          timer = null
          void search(q)
        }, filterMs)
      }
    }
    repaint()
  }

  async function load(want: string, forOrigin: string): Promise<void> {
    const mine = ++gen
    asking = true
    let reply: BranchesResult | undefined
    try {
      reply = await chrome.runtime.sendMessage<ContentToWorker, BranchesResult>({
        kind: 'branches',
        // THE UNFILTERED PAGE. `q: ''` is the pre-existing behaviour spelled out loud — the
        // route's cache posture and its prepended default branch both hang off it being empty.
        q: '',
        origin: forOrigin,
      })
    } catch {
      reply = undefined
    }
    // A SUPERSEDED REPLY CHANGES NOTHING — not the cache, and not the in-flight flag, which
    // belongs to the load that replaced it. Clearing it here is what allowed two concurrent
    // requests and let an older list arrive last and win.
    if (mine !== gen) return
    asking = false
    // LAST WRITE BY KEY, NOT BY ARRIVAL. A tab switch mid-flight must not fill this origin's
    // picker with the previous origin's branches — the exact shape of leak this feature is
    // most dangerous for, since every row is a control the designer can press.
    if (want !== key) return
    cached = settle(reply)
    repaint()
  }

  async function choose(name: string): Promise<string> {
    // SHUT FIRST, AND SAY SO ON SCREEN. The question has been answered, and leaving the list
    // open over a card that now says something else reads as a press that did not land. The
    // BRANCH itself arrives a moment later, when the page announces and the panel re-reads.
    shut()
    repaint()
    const problem = await chooseBranch(name)
    // The page announces the change and the panel re-reads the draft, which is what puts the
    // new branch on screen. Nothing here writes it down.
    return problem !== '' ? problem : chosenLine(name, fallback)
  }

  return {
    at(state, origin, chosen) {
      const want = identityOf(state, origin)
      if (want !== key) {
        // A BRANCH PICKED FOR STAGING MUST NEVER RIDE A BUILD MADE ON PROD. The choice is
        // kept per tab and stamped with the origin it was made on, so the worker drops it on
        // leaving (tabSessions.loadBranch); this drops the cached LIST, which could otherwise
        // leave an open picker showing the previous site's branches, every row a control.
        key = want
        site = origin
        cached = null
        shut()
        // AND THE IN-FLIGHT FLAG WITH THEM. This was left set, so a switch made while the
        // first origin's fetch was still out left the picker stuck on "Reading the branches…"
        // for the second: the `!asking` guard below skipped the load, and the first reply then
        // returned early at `want !== key` without ever filling or repainting. Only closing
        // and reopening the panel recovered. The window is wide on purpose — `/extension/
        // branches/` bypasses the 5-minute cache and hits GitHub live, up to 3 pages.
        //
        // Safe because the reply that is still out is already discarded by that same guard,
        // and the generation bump makes it drop its claim on the flag as well.
        asking = false
        gen += 1
      }
      can = state.kind === 'connected'
      fallback = state.kind === 'connected' ? state.branch : ''
      if (!can) shut()
      return { chosen, list: showing(), filter, onFilter }
    },

    async act(kind) {
      const name = branchInAct(kind)
      if (name !== null) return choose(name)
      if (kind !== 'branch') return null
      // No repo, nothing to list. The control is not drawn in that state anyway; this is the
      // belt-and-braces case (a repaint that landed between the press and the handler).
      if (!can) return ''
      // ASKED AGAIN ON EVERY OPEN. It used to re-ask only after a failure, so the first answer
      // served for the life of the panel document on that origin — and `extension_branches`
      // passes `refresh=True` for the stated reason that "a picker that cannot see a branch
      // made a minute ago is the reason people stop trusting pickers". Cutting a branch and
      // reopening the sheet still could not see it; only navigating to another origin re-asked.
      //
      // DROPPED, NOT SHOWN WHILE REVALIDATING: every row is a control that stamps
      // `user_selected` on the branch it names, so a stale row is a press the designer cannot
      // tell from a live one. "Reading the branches…" is the honest state.
      if (open) {
        shut()
      } else {
        open = true
        if (!asking) {
          cached = null
          void load(key, site)
        }
      }
      // AND REPAINT, WHICH IS NOT OPTIONAL. Nothing else redraws on a press: `panel.ts` only
      // writes the status line, and the arrival of a list is the sole other repaint here. So
      // with a list already cached — every open after the first — pressing `change` toggled a
      // boolean and put nothing on screen. Caught in a real browser, invisible to every unit
      // test that asserted on the returned state rather than on what was drawn.
      repaint()
      return ''
    },
  }
}
