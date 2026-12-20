// The GitHub browser round trip, owned once for both surfaces that start it: the
// Integrations identity row and the create wizard's GitHub step.
//
// WHY A HOOK AND NOT A COPY IN EACH. The two surfaces disagree about almost everything —
// one has a project id, the other runs before any project exists; one draws a row, the
// other an inset card — and agree about exactly the part that is easy to get wrong twice:
// open the consent URL in the right browser, then find out whether it landed. The wizard
// hitting `?github=connected` in its own URL is not available to it (the modal is not a
// page), so BOTH have to ask the server, and asking is what this owns.
//
// THE POLL IS NOT POLISH — AND IT RUNS ON BOTH PLANES. On desktop the consent URL opens in
// the SYSTEM browser; on web it opens in a POPUP (`githubConsent.ts` — the version that
// navigated the whole app away took the create wizard's half-filled form with it). Either
// way this window stays mounted and nothing else would ever tell it the grant landed: the
// user would come back to a row still reading "Not connected" and press Connect again.
//
// A THIRD HOST, the hosted page INSIDE the desktop app (`isCloudWindowHost`): no bridge, so it
// takes the web road, and the shell sends the window to the system browser. It says so twice —
// to the opener (a refused window is not a blocker there) and to the server (`desktop`, so the
// callback returns that browser to the app and lets a signed-out one sign in first).
import { useCallback, useEffect, useRef, useState } from 'react'
import { githubService } from '../services/githubService'
import type { GitHubGrant, GitHubRepo, GitHubRepos } from '../services/githubTypes'
import { extractError } from '../utils/apiError'
import { isCloudWindowHost } from '../utils/runnerStatus'
import { POPUP_BLOCKED, openConsent } from './githubConsent'

/** How often to ask, and for how long. Three minutes is a consent screen plus an
 *  authenticator app, not a network timeout — past it the honest answer is that the
 *  browser never came back, which is a different sentence from "still waiting".
 *
 *  THE INTERVAL BACKS OFF, because a flat 3s for three minutes is 60 asks and each one is
 *  expensive on the far side: up to nine github.com calls (`/user/installations` plus a walk
 *  of each installation) and a Fernet decrypt of every GitHub connection row this owner has.
 *  A consent screen is finished in seconds or it is being read, so the fast window covers the
 *  first case and the slow one waits out the second — ~25 asks instead of 60, with no
 *  perceptible latency where anyone is actually watching. */
const POLL_MS = 3000
const SLOW_POLL_MS = 10000
const FAST_FOR_MS = 30000
const GIVE_UP_MS = 180000

/** Where the round trip is, as distinct from what the grant SAYS. */
export type ConnectPhase = 'idle' | 'connecting' | 'abandoned'

export interface GitHubConnectState {
  /** The account grant. `null` means NOT READ — a 409 from the local plane, an offline
   *  backend, a session that expired. Never conflated with `unset`, which is a real
   *  answer meaning "this account has never connected". */
  grant: GitHubGrant | null
  /** The connected account's `login`, for the row that says WHO. '' when we have none —
   *  no account, an unread grant, or a `pending` one, which GitHub names nobody for. */
  login: string
  repos: GitHubRepo[]
  /** How many of this user's projects hold a copy of the grant — i.e. exactly what Disconnect
   *  destroys. SERVED, never counted here: a surface sees one project and the answer is about
   *  all of them, so a client-side count could only ever say 0 or 1. 0 until read. */
  linkedProjects: number
  /**
   * The grant THIS surface authorized, named — '' until a round trip started here completes.
   *
   * IT IS WHAT THE WIZARD CARRIES. With several grants per user (D2) "the user's account" is
   * no longer an answer, and the create wizard has no project to name one by until Create —
   * so it holds this across the browser trip and spends it on `linkRepo`. Surfaces that DO
   * have a project (Integrations) still send it, because between the callback and the repo
   * pick the project has no connection row to be resolved from yet.
   */
  connectId: string
  /** The first read has not landed yet. Only the first: a poll must not blank the row. */
  loading: boolean
  /**
   * A RE-CHECK the user asked for is in flight. Deliberately NOT `loading`, which covers only
   * the first read — a surface keyed off `loading` would blank the list it is re-reading, and
   * the picker's current selection with it. This one only disables the button.
   */
  checking: boolean
  /** When the list on screen was last read, ms. 0 until the first read lands. It is the
   *  answer to "how old is what I am looking at", which is the only honest thing a screen with
   *  no `installation` webhook can say. */
  checkedAt: number
  /**
   * THE LAST RE-CHECK FAILED AND THE LIST SURVIVED IT (R299 — a list that failed to refresh is
   * not an account with no repositories). A boolean rather than the server's sentence because
   * the sentence a surface must print here is about the LIST'S AGE, which the server knows
   * nothing about; `checkedAt` is the other half of it.
   */
  checkFailed: boolean
  /** How many repositories the last successful re-check found that the previous list did not
   *  hold. 0 means "nothing new", which is a quiet answer and not a banner. */
  newRepos: number
  phase: ConnectPhase
  /** The server's own sentence for a refused start, shown verbatim — the local plane's
   *  409 explains that GitHub connects through the cloud, and our wording cannot. */
  error: string
  connect: () => void
  /**
   * THE WAY OUT OF `incomplete`. Same round trip, different destination: GitHub's App
   * install page instead of its authorize page.
   *
   * They are two endpoints and not one, which is the whole of the 2026-09-09 dead end.
   * Authorize answers about a USER and always returns a code, so Connect always completes —
   * but it grants no repositories, so a user who has never installed the App lands with a
   * working token and nothing to list (`incomplete`). Install is where repositories are
   * granted, and it is the one that dead-ends when there is nothing left to install.
   */
  install: () => void
  /**
   * THE RETRY — GitHub's authorize page, which answers with a code even when there is nothing
   * left to install. The SAME URL `connect` opens since 2026-09-21, and a separate action on
   * purpose: this one belongs to "Try again" on a trip that did not come back, `connect` to
   * "Connect GitHub" on a row that never has.
   *
   * It was a repair door because `connect` used to be the install page, which authorizes only
   * as a side effect of installing and so yields a code exactly once per installation. With the
   * App already installed — by hand, by an org admin, or by a round trip whose callback failed
   * — that page had nothing to do: github.com rendered the installation's settings, never
   * redirected back, the poll timed out, and the row read `abandoned`. Connect opens this door
   * now, so the state it repaired is one a first press no longer reaches.
   */
  authorize: () => void
  /** The user's own choice, so it clears the error too. Never a failure state. */
  cancel: () => void
  reload: () => void
  /**
   * ASK GITHUB AGAIN, on purpose, for a list that is already on screen.
   *
   * A SECOND PATH AND NOT `reload`, and the difference is what happens when it fails.
   * `reload`'s catch blanks the grant, the repos and the login, which is right for a FIRST
   * read — drawing a stale "Connected — @you" over a 409 invites a user to redo a connection
   * they already have. It is wrong here: the user pressed a button over a working list, and
   * wiping it would turn a failed refresh into "you granted access to no repositories", the
   * one sentence the whole `GitHubRepos` shape exists to avoid saying by accident.
   *
   * It also refuses to double-fire. Every `GET /github/repos/` is a live fan-out to
   * github.com — `/user/installations` plus a page walk of each, up to 81 calls — so a second
   * press while the first is in flight is a third party's rate limit spent on the same answer.
   */
  recheck: () => void
}

export interface UseGitHubConnectOptions {
  /**
   * TWO JOBS, and the second one is new. It steers the browser back to where it started —
   * and it is how the server knows which grant this surface means, because the answer is
   * *the one this project's own connection holds*. Absent in the create wizard, which runs
   * before there is a project to come back to or to resolve a grant from, and which
   * therefore reads "Not connected" until it connects in that session.
   */
  projectId?: number
  /** The grant reached a settled answer after a round trip WE started. The Integrations
   *  row reloads the project's connections on this; the wizard does not need to. */
  onSettled?: (grant: GitHubGrant) => void
  /**
   * Whether to read the grant at all. Default true.
   *
   * It exists because the create modal STAYS MOUNTED across close and reopen, so an
   * unconditional read would ask GitHub for a repository listing on every projects-page
   * load, for every signed-in user, whether or not anybody opened the wizard — a third
   * party's rate limit spent on a screen nobody asked to see.
   */
  enabled?: boolean
}

export function useGitHubConnect(opts: UseGitHubConnectOptions = {}): GitHubConnectState {
  const { projectId, onSettled, enabled = true } = opts
  const cloudWindow = isCloudWindowHost()
  const [grant, setGrant] = useState<GitHubGrant | null>(null)
  const [login, setLogin] = useState('')
  const [repos, setRepos] = useState<GitHubRepo[]>([])
  const [linkedProjects, setLinkedProjects] = useState(0)
  const [loading, setLoading] = useState(true)
  const [phase, setPhase] = useState<ConnectPhase>('idle')
  const [error, setError] = useState('')
  const [checking, setChecking] = useState(false)
  const [checkedAt, setCheckedAt] = useState(0)
  const [checkFailed, setCheckFailed] = useState(false)
  const [newRepos, setNewRepos] = useState(0)
  // What the list held when the re-check started, so the delta is computed against the list
  // the USER WAS LOOKING AT and not against whatever a concurrent poll left behind. A ref
  // because `recheck` must not be rebuilt on every read — the button's identity would churn.
  const reposRef = useRef<GitHubRepo[]>([])
  // The in-flight guard, and a ref rather than the `checking` state on purpose: two presses in
  // the same tick both read the pre-render state and both fire.
  const rechecking = useRef(false)
  /**
   * WHICH SURFACE ASKED — bumped every time the scope changes, and checked by every read
   * before it writes.
   *
   * IT IS NOT DEFENSIVE TIDYING. Every read here is fired at one `projectId`/`connectId` and
   * lands a network round trip later, and this modal STAYS MOUNTED across close and reopen —
   * so "later" is routinely after the user closed project A's panel and opened project B's.
   * With nothing separating them, A's answer is written straight into B's screen: `read`
   * hands B's picker A's repositories AND stamps them `Date.now()`, so the list is not merely
   * wrong, it is dated as if it had just been read about B. The `!enabled` branch below
   * cannot prevent that by clearing state — the request it never cancelled re-sets
   * `checkFailed`/`newRepos` milliseconds after the clear.
   *
   * A generation rather than an AbortController because the answer is not wanted, not merely
   * late: the request is already paid for on github.com's side, and racing a second scope's
   * read against an abort is a third thing to get wrong. Same job as the `let alive = true`
   * that guards the effect-scoped loaders in `ProjectModal/state.tsx`; a ref because these
   * fire from a click, outside any effect's closure.
   */
  const gen = useRef(0)
  // STATE *AND* A REF. The state is what the wizard reads and what re-renders on; the ref is
  // what the poll below reads, because the interval closes over the value it was created
  // with and would otherwise go on asking about the grant from before this connect.
  const [connectId, setConnectId] = useState('')
  const connectRef = useRef('')
  // The interval, and the deadline it stops at. Refs and not state: a re-render must not
  // restart the clock, and the cleanup below has to be able to reach the handle.
  const timer = useRef<ReturnType<typeof setInterval> | null>(null)
  const settled = useRef(onSettled)
  settled.current = onSettled

  const stop = useCallback(() => {
    if (timer.current) clearInterval(timer.current)
    timer.current = null
  }, [])

  const read = useCallback((d: GitHubRepos) => {
    setGrant(d.status)
    setRepos(d.repos)
    reposRef.current = d.repos
    setLogin(d.account_login)
    setLinkedProjects(d.linked_projects)
    // STAMPED HERE AND NOWHERE ELSE, so every path that lands a list — first read, poll tick,
    // re-check — dates the list it just put on screen. A stamp set only by the button would
    // read "Checked 6 minutes ago" over a list the poll refreshed a second ago.
    setCheckedAt(Date.now())
    setCheckFailed(false)
  }, [])

  const reload = useCallback(() => {
    // The scope this read belongs to, captured before it leaves. See `gen`.
    const mine = gen.current
    // SCOPED, always. Unscoped is not "ask about the user" — it is `unset`, which is the
    // right answer for the create wizard before it connects and the wrong one to paper over.
    githubService.repos({ projectId, connectId: connectRef.current })
      .then(d => { if (gen.current === mine) read(d) })
      // NOT `unset`. A read that failed says nothing about the account, and drawing "never
      // connected" over a 409 or an expired session invites a user to redo a connection
      // they already have. The login goes with it: a name we can no longer confirm must not
      // stay on screen beside a status that has stopped claiming anything.
      .catch(() => {
        if (gen.current !== mine) return
        setGrant(null); setRepos([]); setLogin(''); setLinkedProjects(0)
      })
      .finally(() => { if (gen.current === mine) setLoading(false) })
  }, [projectId, read])

  // THE RE-CHECK. Same request as `reload`, opposite failure behaviour — see `recheck` on the
  // state type. It never touches `loading` either: `loading` is what a surface uses to decide
  // whether it has an answer at all, and here it does.
  const recheck = useCallback(() => {
    if (rechecking.current) return
    rechecking.current = true
    // The scope this press belongs to. A re-check outlives the panel that started it — the
    // modal stays mounted, so closing it mid-flight and opening another project's is the
    // ordinary way this lands somewhere it was never asked about. See `gen`.
    const mine = gen.current
    const before = new Set(reposRef.current.map(r => r.full_name))
    setChecking(true)
    setCheckFailed(false)
    // Cleared on the way IN. A "1 new repository" line left over from the previous press would
    // be read as this press's answer for as long as the request is in flight.
    setNewRepos(0)
    githubService.repos({ projectId, connectId: connectRef.current })
      .then(d => {
        if (gen.current !== mine) return
        read(d)
        // BY NAME, not by length. A grant that gained one repository and lost another is the
        // same count and not the same list, and "nothing new" over a repository the person is
        // standing there waiting for is the failure this whole control exists to fix.
        setNewRepos(d.repos.filter(r => !before.has(r.full_name)).length)
      })
      // THE LIST STAYS (R299). Nothing is blanked here — not `repos`, not `grant`, not
      // `login`: the user is looking at a list that was true a minute ago and the picker keeps
      // working on it. All this says is that the refresh did not land.
      .catch(() => { if (gen.current === mine) setCheckFailed(true) })
      // THE GUARD IS RELEASED UNCONDITIONALLY, generation or not: it is about this hook's one
      // in-flight request, not about whose answer it was, and a stale press that kept it would
      // leave the button dead for the rest of the modal's life.
      .finally(() => { rechecking.current = false; setChecking(false) })
  }, [projectId, read])

  useEffect(() => {
    // A NEW SCOPE, so every read still in the air belongs to the OLD one. This effect fires on
    // `enabled` AND on `projectId` (`reload`'s identity carries it), which is exactly the set
    // of moments when an answer already on the wire stops being about the screen in front of
    // the user — see `gen`.
    gen.current += 1
    // THE RE-CHECK'S ANSWERS ARE SCOPED TOO, all four, and they are cleared on BOTH branches
    // rather than only on close. This modal stays mounted, so "1 new repository" from the last
    // project's panel would otherwise greet the next one as if it had just been found — and
    // `checkedAt` is the half that made it worse than untidy: a stamp reading "Checked just
    // now" over a list read about a DIFFERENT project is not a stale label, it is the screen
    // vouching for data it never asked about. 0 prints nothing, which is the honest answer
    // until this scope's own read lands.
    //
    // `checking` is NOT cleared here, and that is the one exception: it does not describe the
    // previous project, it describes a request that is genuinely still in flight. Clearing it
    // would re-enable a button that `rechecking.current` still refuses — pressable and dead,
    // which is worse than "Checking…" for the one round trip it takes `.finally` to land.
    setCheckedAt(0)
    setCheckFailed(false)
    setNewRepos(0)
    // A SWITCHED-OFF SURFACE STOPS POLLING, and that is the whole of `enabled`'s job — it
    // used to gate only the first read. The create modal stays MOUNTED across close and
    // reopen by design, so closing it mid-connect left a 3s interval hammering
    // `/github/repos/` for three minutes, each tick a real installation-repositories walk of
    // up to ten pages: the exact third-party rate-limit spend this flag exists to prevent.
    //
    // The phase resets with it. A row still reading "Waiting for GitHub in your browser…"
    // with nothing watching for the answer is the same species of lie as a pending grant
    // drawn as connected — and on reopen the effect below reads the grant for real.
    //
    // THE CONNECT ID IS DROPPED WITH IT, and that is not tidying — it is D2. The create modal
    // stays mounted, so a grant carried across a close would make the NEXT project's wizard
    // open already reading "Connected — @you" over a project that has been given nothing:
    // the exact inheritance D2 rejected, rebuilt in client state.
    if (!enabled) {
      stop()
      setPhase('idle')
      connectRef.current = ''
      setConnectId('')
      setLoading(false)
      return
    }
    reload()
  }, [enabled, reload, stop])
  useEffect(() => stop, [stop])

  // ONE ROUND TRIP, TWO DOORS. Both start the same way — mint a state, open a github.com
  // page beside this window, poll until the grant settles — and differ only in WHICH page,
  // which the server hands over in the same response. A second copy of the poll for the
  // install door would be a second place for "the browser never came back" to be got wrong.
  const begin = useCallback((door: 'url' | 'install_url' | 'authorize_url') => {
    setError('')
    // The scope that pressed the button. A round trip started on project A's panel must not
    // mint a connect id, a phase or a poll into project B's — the `!enabled` branch already
    // tore all three down when the panel closed. See `gen`.
    const mine = gen.current
    githubService.oauthStart(projectId, cloudWindow)
      .then(({ connect_id, ...urls }) => {
        if (gen.current !== mine) return
        const url = urls[door]
        // BEFORE the window opens, so the poll below cannot ask about the previous grant.
        // This id is what makes "the account I just authorized" a thing a surface can say —
        // the callback stamps it on the row it writes.
        connectRef.current = connect_id
        setConnectId(connect_id)
        // Desktop: the SYSTEM browser (the SlackInstall pattern). Web: a POPUP, so the
        // surface that started this — a half-filled create wizard, most of the time — is
        // still here when the grant lands. `.bind` keeps the bridge's receiver.
        const how = openConsent(url, {
          openExternal: window.varic?.openExternal?.bind(window.varic),
          open: (u, t, f) => window.open(u, t, f),
          cloudWindow,
        })
        if (how === 'blocked') {
          // Nothing was opened, so there is nothing to wait for: say so instead of starting
          // a three-minute poll for a consent screen that never appeared.
          setError(POPUP_BLOCKED)
          return
        }
        setPhase('connecting')

        stop()
        const opened = Date.now()
        const deadline = opened + GIVE_UP_MS
        let asked = 0
        timer.current = setInterval(() => {
          const now = Date.now()
          if (now > deadline) {
            stop()
            // ONE LAST READ BEFORE GIVING UP, because the deadline is about the BROWSER and
            // the sentence it produces is about the GRANT. The callback now chains a first
            // connect on to the install page, so the second leg is a screen a person stops to
            // read — and while it is open the grant is `incomplete`, which the poll rightly
            // does not treat as settled. Timing out into `abandoned` would then print
            // "Didn't finish — the browser never came back" OVER a grant holding a real
            // token, because the phase outranks the grant (`githubStatus.ts`). Anything but
            // `unset` means something did come back; the grant's own row can say what.
            // AND IT SETTLES LIKE ANY OTHER TICK. `onSettled` is how `GitHubSlot` reloads the
            // project's connections, so a grant that lands in the last few seconds would
            // otherwise update this hook and leave the row's connection list stale until a
            // manual reload. Anything but `unset` is an answer, which is the same rule the
            // phase above is set by.
            githubService.repos({ projectId, connectId: connectRef.current })
              .then(d => {
                if (gen.current !== mine) return
                read(d)
                setPhase(d.status === 'unset' ? 'abandoned' : 'idle')
                if (d.status !== 'unset') settled.current?.(d.status)
              })
              .catch(() => { if (gen.current === mine) setPhase('abandoned') })
            return
          }
          // The backoff, on the one interval there is: ticks stay cheap, the ASK does not.
          if (now - asked < (now - opened < FAST_FOR_MS ? POLL_MS : SLOW_POLL_MS)) return
          asked = now
          githubService.repos({ projectId, connectId: connectRef.current })
            .then(d => {
              if (gen.current !== mine) return
              read(d)
              // `pending` is settled too — an org install waiting on an admin is the end
              // of THIS round trip, and holding "Waiting for GitHub in your browser…" over
              // it would promise a return that already happened.
              if (d.status === 'connected' || d.status === 'pending') {
                stop()
                setPhase('idle')
                settled.current?.(d.status)
              }
            })
            .catch(() => { /* a blip mid-consent: keep waiting, the deadline ends it */ })
        }, POLL_MS)
      })
      .catch(e => {
        if (gen.current !== mine) return
        setPhase('idle')
        setError(extractError(e, 'Couldn’t start the GitHub connection. Please try again.'))
      })
  }, [projectId, cloudWindow, read, stop])

  // COMING BACK TO THIS WINDOW IS A SIGNAL, and the poll alone misses it both ways. Slowly:
  // past the fast window an ask is up to ten seconds off, over a row the user is now staring
  // at. And entirely: a system-browser trip can be a Varic sign-in, then GitHub, then the
  // install page — which outlasts `GIVE_UP_MS` honestly, and `abandoned` is then a sentence
  // about a browser that DID come back. So focus asks once, at once. While connecting it
  // settles by the tick's rule; after the deadline by the deadline's (anything but `unset`
  // is an answer). No listener while idle — every ask is a github.com fan-out.
  // One ask at a time and at most one every three seconds: alt-tabbing over an abandoned row
  // must not become a stream of fan-outs, and two answers must not both settle.
  const focusAsk = useRef({ busy: false, at: 0 })
  useEffect(() => {
    if (phase === 'idle') return
    const onFocus = (e: Event) => {
      const ask = focusAsk.current
      // The app saying it finished is an answer, not a glance: it is not held to the interval.
      if (!connectRef.current || ask.busy || (e.type === 'focus' && Date.now() - ask.at < 3000)) return
      ask.busy = true
      ask.at = Date.now()
      const mine = gen.current
      const trip = connectRef.current
      githubService.repos({ projectId, connectId: trip })
        .finally(() => { ask.busy = false })
        .then(d => {
          // `trip`: a Cancel or a second press since this was asked makes the answer stale.
          if (gen.current !== mine || connectRef.current !== trip) return
          read(d)
          const done = phase === 'connecting'
            ? d.status === 'connected' || d.status === 'pending'
            : d.status !== 'unset'
          if (!done) return
          stop()
          setPhase('idle')
          settled.current?.(d.status)
        })
        .catch(() => { /* the poll, or the next focus, asks again */ })
    }
    const signals = ['focus', 'varic-github-finished']
    signals.forEach(s => window.addEventListener(s, onFocus))
    return () => signals.forEach(s => window.removeEventListener(s, onFocus))
  }, [phase, projectId, read, stop])

  // Wrapped rather than passed as `begin` directly: these are bound to `onClick`, which would
  // otherwise hand a MouseEvent in as the door.
  // `url` IS THE AUTHORIZE DOOR NOW (2026-09-21, server side). It used to be the install page,
  // which is what made `abandoned` the ordinary outcome of pressing Connect: with the App
  // already installed on the account being picked, github.com renders that installation's
  // settings and never redirects back. Authorize always does.
  const connect = useCallback(() => begin('url'), [begin])
  // THE DISTINCT DOOR, and the only one of the three that is a different page. Repository
  // access is granted here and nowhere else — `incomplete`'s "Choose repositories" and the
  // Integrations kebab's "Add another organization…" are its two labelled controls. A first
  // connect no longer needs it: the server's callback chains here on its own when the token it
  // just minted reaches no installation.
  const install = useCallback(() => begin('install_url'), [begin])
  // `connect` AND `authorize` NOW RESOLVE TO THE SAME URL, deliberately, and they stay two
  // actions because they are two sentences: one surface says "Connect GitHub" on a row that has
  // never connected, the other says "Try again" on a round trip that did not come back.
  // Collapsing them would put one vocabulary on both surfaces and leave the door map with two
  // keys, which is the shape that hid `authorize` in the first place. What must never come back
  // is `connect` resolving to `install` — see `github_authorize_door.test.mjs`.
  const authorize = useCallback(() => begin('authorize_url'), [begin])

  const cancel = useCallback(() => {
    stop()
    setPhase('idle')
    setError('')
    reload()
  }, [reload, stop])

  return {
    grant, login, repos, linkedProjects, connectId, loading, phase, error,
    checking, checkedAt, checkFailed, newRepos,
    connect, install, authorize, cancel, reload, recheck,
  }
}
