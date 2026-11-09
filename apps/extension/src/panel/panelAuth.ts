import type { AuthStatus, ContentToWorker } from '../types/messages'
import type { PanelView } from './panelView'

/**
 * WHO THE PANEL IS SIGNED IN AS, and the two sends that answer it.
 *
 * IT LIVES OUT HERE FOR TWO REASONS. `panel.ts` registers chrome and window listeners at
 * module scope, so a test cannot import it and the only guard available there is a regular
 * expression over its own source — which is what let both defects below ship. And the file
 * sits against a hard 500-line ceiling (CODEBASE_RULEBOOK.md, "File size & structure"), so
 * the fixes did not fit in it at all. A factory taking its dependencies is the shape the
 * panel's other stateful pieces already use — `createSiteLookup`, `createBranchPicker`,
 * `createSessions`, `createDevtoolsMode`.
 *
 * NEITHER SEND MAY REJECT. `tabAction.ts` states the rule for its own five: "each call ends
 * in a line the panel can show rather than a rejected promise nobody catches", and siteAction
 * and shotViewer both follow it. These two did not. `chrome.runtime.sendMessage` rejects on
 * "Extension context invalidated" — the extension reloading or updating underneath a docked
 * panel — and on "Could not establish connection". Bare on the boot path that was a panel
 * that could not be recovered: `signedIn` stayed false, so `modes()` never ran and all four
 * mode buttons kept the `disabled` they ship with, the status line stayed on "Checking
 * sign-in…", and the sessions screen was never reached. A docked panel cannot be closed and
 * reopened to escape it.
 */
export type PanelAuth = {
  signedIn: () => boolean
  /** The account name, or undefined when signed out. Never a stale one — see `refresh`. */
  account: () => string | undefined
  refresh: (quiet?: boolean) => Promise<void>
  /** Sign in, or sign out. One control does both; it is the only one that works signed out. */
  toggle: () => Promise<void>
}

/**
 * `modes` repaints the mode row for the caller's own `armed`, which this module deliberately
 * does not hold: arming is the panel's business and auth stopped gating it (see below).
 * `list` is the draft re-read every refresh ends in.
 */
export type AuthNeeds = {
  view: PanelView
  modes: () => void
  list: () => Promise<void>
}

export function createPanelAuth({ view, modes, list }: AuthNeeds): PanelAuth {
  let signedIn = false
  let account: string | undefined

  async function ask<T>(message: ContentToWorker): Promise<T | null> {
    try {
      return await chrome.runtime.sendMessage<ContentToWorker, T>(message)
    } catch {
      return null
    }
  }

  async function refresh(quiet = false): Promise<void> {
    const auth = (await ask<AuthStatus>({ kind: 'auth-status' })) ?? { signed_in: false }
    signedIn = auth.signed_in
    account = auth.account
    if (!quiet) {
      view.status(
        signedIn ? `Signed in as ${account ?? 'you'}` : 'Mark up the page — sign in when you build.'
      )
    }
    view.auth({ signedIn, account })
    // NOTHING here is gated on sign-in any more. The old rule gated every control together,
    // on the honest reasoning that "marking up a page you cannot submit from is a way to lose
    // work". That reasoning was right, and the fix is to stop losing the work: the draft now
    // lives in the worker, keyed per tab, so it survives the sign-in round trip.
    modes()
    await list()
  }

  async function toggle(): Promise<void> {
    if (signedIn) {
      // A failure here needs no undo: the refresh below reads whatever the worker actually
      // holds, so the panel ends up describing the real state either way.
      await ask({ kind: 'sign-out' })
      await refresh()
      view.status('Signed out. Your marks are still here.')
      return
    }
    view.auth({ signedIn: false, busy: true })
    view.status('Opening the Varic sign-in tab…')
    // BUSY IS SET ABOVE and only the refresh below clears it. A rejection that escaped here
    // left the one control that works when signed out disabled for the life of the document.
    const reply = await ask<{ signed_in?: boolean; reason?: string }>({ kind: 'sign-in' })
    await refresh(true)
    view.status(
      reply?.signed_in === true
        ? `Signed in as ${account ?? 'you'} — press Build when ready.`
        : (reply?.reason ?? 'Signing in did not finish. Your marks are still here.'),
      reply?.signed_in === true ? undefined : 'bad'
    )
  }

  return {
    signedIn: () => signedIn,
    account: () => account,
    refresh,
    toggle,
  }
}
