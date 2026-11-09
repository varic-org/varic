// WHERE the GitHub consent screen opens, decided once for both planes.
//
// A LEAF beside `useGitHubConnect`, and the reason is the defect it replaces: the hook did
// `window.location.href = url` on web. That is a full-page navigation, and the callback returns
// to /devtools/projects — where `modalOpen` is plain `useState(false)` and nothing reopens it.
// So "click Connect GitHub WHILE CREATING A PROJECT", the flow this feature exists for, came
// back to a closed modal and an empty form. Every other part of the hook already assumed the
// surface survives the round trip (that is what the poll is for); only web did not.
//
// A POPUP is what makes the assumption true. The click is user-initiated, so it is permitted;
// the modal never unmounts, exactly as it already survives on desktop via `openExternal`; and
// the poll that was dead code on web starts doing the job it was written for.
//
// Blocked pop-ups are the one thing that must not be silent — `window.open` answers `null` and
// nothing else happens, which is a button that appears broken. So this returns WHICH of the
// three things happened and the caller says so.
//
// A THIRD HOST reads that `null` differently: the hosted page INSIDE the desktop app. It has no
// bridge, so it takes the `open` road — and the shell refuses the child window and hands the
// URL to the system browser. There `null` is the consent screen opening, not a blocker.
//
// Run: npm test -w apps/frontend  (test/github_consent.test.mjs)

/** What happened when we tried to put the consent screen in front of the user. */
export type ConsentOpen = 'external' | 'popup' | 'blocked'

/** NAMED, so pressing Connect twice reuses one window instead of stacking two consent
 *  screens the user then has to reconcile. `_blank` would open a second every time. */
export const POPUP_TARGET = 'varic-github-consent'

/** `popup` is what makes it a window rather than a tab; the size is a consent screen plus a
 *  2FA prompt. Features are also what stops most browsers treating this as a tab-hijack. */
export const POPUP_FEATURES = 'popup=yes,width=1000,height=820'

/** Both roads out, because a blocker is not something we can fix from here: allow the window,
 *  or take the paste lane — which is a PEER of Connect on every surface, not a fallback
 *  (`components/ProviderConnections/index.tsx:9`), and on a locked-down browser it is the only
 *  road there is. */
export const POPUP_BLOCKED =
  'Your browser blocked the GitHub window. Allow pop-ups for this site and press '
  + 'Connect GitHub again — or use a token instead.'

export interface ConsentHost {
  /** The desktop bridge's system-browser opener, when this is the packaged app. Its presence
   *  IS the plane check: a laptop has no address for GitHub to redirect to, so consent happens
   *  in the real browser and the cloud callback completes it. */
  openExternal?: (url: string) => unknown
  /** `window.open`, wrapped by the caller so it keeps its receiver. Answers null when a
   *  blocker refused. */
  open: (url: string, target: string, features: string) => unknown
  /** The hosted page inside the desktop app: the shell sends the window to the system browser
   *  and answers null. */
  cloudWindow?: boolean
}

export function openConsent(url: string, host: ConsentHost): ConsentOpen {
  if (host.openExternal) {
    host.openExternal(url)
    return 'external'
  }
  if (host.open(url, POPUP_TARGET, POPUP_FEATURES)) return 'popup'
  // NO CAPABILITY FLAG for "which shell is this", and none is needed: an OLD shell still opens
  // the child window and answers with it, which is `popup` above. Only a shell that sent the
  // URL to the system browser answers null from inside the app.
  return host.cloudWindow ? 'external' : 'blocked'
}
