import { connectStatus } from './siteNotice'
import { CREATE_ACT as PROJECT_NEW, RELEASE_ACT as PROJECT_RELEASE } from './projectNotice'
import { creatingLine } from './projectNotice'
import type { ContentToWorker, SiteResult } from '../types/messages'
import type { SiteState } from './siteNotice'

/**
 * Which project the tab in front of the panel builds into — asked, cached, and superseded.
 *
 * Shaped like tabAction.ts: it touches chrome and nothing else. No `document`, so a Node test
 * can drive the whole state machine, which matters more here than anywhere else in the panel:
 * the rule this module exists to hold is R205 — *a wrong name is worse than no name* — and
 * every way of getting it wrong is a timing bug that a browser would show you once a week.
 *
 * THE KEY IS (ACCOUNT, ORIGIN), NEVER ORIGIN ALONE. Two people share a browser profile far
 * less often than one person has two Varic accounts, and an answer cached under the origin
 * alone would show the previous account's repository to the next one — authoritatively, with
 * no way to tell it was stale.
 */

/**
 * Where a designer claims an origin. The tab this opens is the fix for every 404 here.
 *
 * THROUGH `/open`, NOT `/devtools`. Since the desktop-only pivot (#591, R243) the cloud web
 * build folds /devtools into /get-varic, so the old Settings link landed on a download page
 * and the Site-origins ask was lost with it. `/open` is the hand-off interstitial that fires
 * `varic://open?…` at the desktop app (R244), whose parser lands a no-project link on the
 * projects list carrying tab/section/origin (docs/private/EXTENSION_HANDOFF_PLAN.md, task 1). An
 * empty origin is not carried at all: `origin=` with nothing after it would read as a claim.
 */
export function connectUrl(appBase: string, origin: string): string {
  const url = `${appBase}/open?tab=settings&section=siteorigins`
  return origin === '' ? url : `${url}&origin=${encodeURIComponent(origin)}`
}

/** What the panel knows when it asks. `account` is undefined when signed out. */
export interface SitePoint {
  account: string | undefined
  /** The page's own `location.origin`. '' on a tab Varic cannot run on. */
  origin: string
  /** The origin the marks were made on. '' when there is no draft. */
  marksOrigin: string
  marks: number
}

export interface SiteLookup {
  /** What to render right now. */
  state(): SiteState
  /**
   * Point at a tab. SYNCHRONOUS in the part that matters: a changed key blanks the name in
   * this same frame, before any request goes out, so no repaint can show the old site's
   * project next to the new site's marks.
   */
  point(at: SitePoint): void
  /** Ask again, ignoring the cache. What Build does before refusing to submit. */
  recheck(): Promise<SiteState>
  /**
   * Record `unconnected` for the tab in front of us because SOMETHING ELSE proved it.
   *
   * The something else is a 404 from the build itself, and it is the only proof that cannot
   * be missed. The lookup can be in flight, or can have failed — `checking` and `unknown`
   * both leave Build live, deliberately, because the server is authoritative and a slow
   * lookup must never wedge the button. So the packet goes out, and what comes back is the
   * server saying no project owns this origin. Before this existed that arrived as the raw
   * sentence "No project is connected to this site. (http_404)" in the status line, with the
   * connect affordance nowhere on screen.
   */
  markUnconnected(): void
  /** A control in the destination card. Returns the line to show, or '' for nothing. */
  act(kind: string): Promise<string>
}

function hostOf(origin: string): string {
  return origin.replace(/^https?:\/\//, '')
}

/** A reply, as a state. `unknown` is deliberately NOT cacheable — see `remember` below. */
function settle(reply: SiteResult | undefined, origin: string): SiteState {
  if (reply?.ok === true) {
    return {
      kind: 'connected',
      repo: reply.github_repo || reply.project_name,
      project: reply.project_name,
      branch: reply.default_branch,
      host: hostOf(origin),
    }
  }
  // 404 IS THE ONLY "NO". Everything else — a dead network, a 500, a token the server no
  // longer likes — means we did not find out, and saying "no project for this site" on those
  // sends a designer to Settings to fix something that was never broken.
  return reply?.error === 'http_404'
    ? { kind: 'unconnected', host: hostOf(origin), origin }
    : { kind: 'unknown' }
}

export function createSiteLookup(repaint: () => void, appBase: string): SiteLookup {
  let base: SiteState = { kind: 'checking' }
  /** Set when the marks in hand belong somewhere else; it outranks whatever `base` says. */
  let moved: SiteState | null = null
  let key = ''
  let at = ''
  let asking = ''
  /**
   * RESOLVED ANSWERS ONLY, in memory, for the panel's lifetime.
   *
   * Never persisted: a name read off disk is a name nobody has checked since, and the whole
   * point of this module is that the panel says what it has just been told. A failure is
   * never written here either, so it is never a name to fall back to.
   */
  const answers = new Map<string, SiteState>()

  function keyFor(account: string | undefined, origin: string): string {
    return account === undefined || account === '' || origin === '' ? '' : `${account}\u0000${origin}`
  }

  /**
   * WHAT IS WORTH REMEMBERING — and `unconnected` is not.
   *
   * The cache exists to stop the project name flickering every time the panel takes focus,
   * which is every time the designer clicks it. That is worth having for `connected`: a
   * claimed origin stays claimed, so re-asking buys nothing.
   *
   * `unconnected` is the opposite. It is the ONE answer the designer is actively working to
   * change — they press Connect, claim the origin in the web app, come back, and the panel
   * must notice. Cached, it never can: `point()` returns the remembered "no" without asking,
   * so the panel says "Project not connected" forever on a site that now IS connected, and
   * the only way out is closing the panel. Reported from a real session.
   *
   * Not caching it costs one request per repaint on an unconnected site — repaints come from
   * designer actions (focus, a new mark, a finished build), not from the 5s status poll —
   * and `asking` already collapses concurrent duplicates. There is no flicker either, because
   * `point()` only blanks the line when the KEY changed, so the previous answer stays on
   * screen while the re-ask is in flight.
   *
   * `unknown` is likewise never remembered: a failure is not an answer to fall back to.
   */
  function remember(want: string, answer: SiteState): void {
    if (answer.kind !== 'unknown' && answer.kind !== 'unconnected') answers.set(want, answer)
  }

  async function ask(want: string, origin: string): Promise<SiteState> {
    asking = want
    let reply: SiteResult | undefined
    try {
      reply = await chrome.runtime.sendMessage<ContentToWorker, SiteResult>({
        kind: 'site',
        origin,
      })
    } catch {
      reply = undefined
    }
    if (asking === want) asking = ''
    const answer = settle(reply, origin)
    // LAST WRITE BY KEY, NOT BY ARRIVAL. Two checks can be in flight across a fast tab
    // switch, and the slower one is not the older one — ordering by when a reply lands is how
    // a panel ends up labelled with the site the designer already left.
    if (want !== key) return answer
    remember(want, answer)
    base = answer
    repaint()
    return answer
  }

  return {
    state() {
      return moved ?? base
    },

    point(now) {
      const want = keyFor(now.account, now.origin)
      const changed = want !== key
      key = want
      at = now.origin
      // The marks outrank the site: where they were MADE decides where they would land, and
      // that is the only question a Build press is actually asking.
      moved =
        now.marks > 0 && now.marksOrigin !== '' && now.origin !== '' && now.marksOrigin !== now.origin
          ? {
              kind: 'moved',
              from: hostOf(now.marksOrigin),
              fromUrl: now.marksOrigin,
              to: hostOf(now.origin),
              marks: now.marks,
              // ONLY FROM WHAT WE ALREADY ASKED. Naming the destination is worth a lot and
              // not worth a second request on a path the designer is about to leave.
              dest: repoIn(answers.get(keyFor(now.account, now.marksOrigin))),
            }
          : null
      if (now.account === undefined || now.account === '') {
        // SIGNING OUT DROPS THE CACHE, not just the line. The next account's projects are not
        // this one's, and a name that survives a sign-out looks live while being unowned.
        answers.clear()
        base = { kind: 'signed-out' }
        return
      }
      if (now.origin === '') {
        base = { kind: 'blocked' }
        return
      }
      const known = answers.get(want)
      if (known !== undefined) {
        // SAME KEY, KNOWN ANSWER, NO REQUEST. This is what stops the name flickering every
        // time the panel takes focus, which is every time the designer clicks it.
        base = known
        return
      }
      // Blanked only when the key MOVED. A repeat of the same question keeps whatever the
      // last answer was on screen — including "couldn't check", whose copy promises a retry.
      if (changed) base = { kind: 'checking' }
      if (asking !== want) void ask(want, now.origin)
    },

    markUnconnected() {
      // `base` ONLY — deliberately not the cache, which no longer holds `unconnected` at all
      // (see `remember`). Writing it here was how the build-404 path poisoned the cache: the
      // designer would claim the origin, come back, and still be told there is no project.
      //
      // It survives the build's `finally` re-point anyway, because `point()` blanks the line
      // only when the KEY changed — and it has not. The re-ask that follows lands on the same
      // 404 and settles here again, so the notice does not flicker; the difference is that
      // the moment the origin IS claimed, the same re-ask returns a project.
      if (key === '' || at === '') return
      base = { kind: 'unconnected', host: hostOf(at), origin: at }
      repaint()
    },

    async recheck() {
      if (key === '' || at === '') return moved ?? base
      answers.delete(key)
      const answer = await ask(key, at)
      return moved ?? answer
    },

    async act(kind) {
      // `branch` and `branch:<name>` are the picker's, claimed by branchAction before this is
      // ever called — see the one delegated handler in panel.ts. This module answered them
      // with "choosing a branch is not built yet" until 2026-08-26.
      if (kind === 'back') {
        const target = moved?.kind === 'moved' ? moved.fromUrl : ''
        if (target === '') return ''
        // NO NEW TAB. The marks live in THIS tab's draft; opening a second one would leave
        // the designer looking at the right site with none of their work in it.
        await chrome.tabs.update({ url: target })
        return ''
      }
      // `connect` NO LONGER REACHES HERE. It opens the panel's own project picker, which
      // claims the act ahead of this module in panel.ts's chain — the whole point of the
      // change is that connecting a site stops being a trip to the web app. What is left are
      // the two acts that still leave, and both are pressed from inside that picker.
      if (kind !== PROJECT_NEW && kind !== PROJECT_RELEASE) return ''
      const origin = base.kind === 'unconnected' ? base.origin : at
      // BOTH LAND ON THE SAME PAGE, and that is not a shortcut. `/open` with no project_id
      // lands on the projects LIST (apps/desktop/lib/deeplink.js), which is where a project is
      // created — and then carries `tab`/`section`/`origin` through to Site origins with this
      // origin prefilled. For `project:new` that is exactly the journey; for `project:release`
      // the panel cannot know WHICH project holds the claim (the 409 names it in prose only),
      // so the list is the honest destination for that too.
      const copied = await copy(origin)
      void chrome.tabs.create({ url: connectUrl(appBase, origin) })
      return kind === PROJECT_NEW ? creatingLine() : connectStatus(origin, copied)
    },
  }
}

function repoIn(state: SiteState | undefined): { repo: string } | null {
  return state?.kind === 'connected' ? { repo: state.repo } : null
}

/**
 * The origin, on the clipboard, so Settings gets the exact string it matches on.
 *
 * Best-effort by design: `writeText` rejects on a document that does not have focus, and the
 * answer to that is a different sentence, never a broken flow.
 */
async function copy(value: string): Promise<boolean> {
  const clip = (globalThis as { navigator?: { clipboard?: { writeText(v: string): Promise<void> } } })
    .navigator?.clipboard
  if (clip === undefined) return false
  try {
    await clip.writeText(value)
    return true
  } catch {
    return false
  }
}
