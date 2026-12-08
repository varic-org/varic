import { clearToken } from './auth'
import { cancel as cancelSignIn } from './signIn'
import { forgetTab, markOpen, openTabs } from './tabSessions'
import {
  SERVER_KEY,
  allowsLoopback,
  canonicalOrigin,
  NO_SERVER,
  choiceFor,
  loadServer,
  originPattern,
} from '../server'
import type { ServerChoice } from '../server'

/**
 * CHANGING SERVER, the worker's half (R730). The panel has already probed the new server; this is the part that must not be skippable, so it lives
 * where a page cannot reach it (`server-set` is answered for our own extension pages only).
 *
 * `raw` null is DISCONNECT: forget the server, back to a fresh install's first screen.
 *
 * In this order:
 *   1. refuse while an organisation has pinned the server, or for an address that is not one;
 *   2. refuse a server the extension holds no Chrome permission for. The build
 *      grants every https site, so this fails only when the person has narrowed the
 *      extension's site access in Chrome's settings — then say so instead of failing later;
 *   3. sign out and drop every tab's unsent work: marks, crops, the chosen branch and the
 *      sent-build list all belong to the server they were made against;
 *   4. store the choice. Last, so a failure above leaves the old server fully in place.
 */
export type SwitchResult = { ok: true; server: ServerChoice } | { ok: false; error: string }

export async function switchServer(raw: string | null): Promise<SwitchResult> {
  const current = await loadServer()
  if (current.locked) return { ok: false, error: 'Your organisation set this server. It can’t be changed here.' }

  let origin: string | null = null
  if (raw !== null) {
    origin = canonicalOrigin(raw, { loopback: allowsLoopback() })
    if (origin === null) return { ok: false, error: 'That isn’t a server address. Use https://your-server.' }
  }

  const nextChoice = origin === null ? NO_SERVER : choiceFor(origin)
  if (origin !== null) {
    let granted = false
    try {
      granted = await chrome.permissions.contains({ origins: [originPattern(nextChoice.apiBase)] })
    } catch {
      granted = false
    }
    if (!granted) {
      return {
        ok: false,
        error: 'Chrome isn’t letting the extension reach that server. Check the extension’s site access in Chrome’s settings.',
      }
    }
  }

  cancelSignIn()
  await clearToken()
  for (const tabId of await openTabs()) {
    try {
      // The page holds its own copy of the draft in memory; without this the next mark would
      // re-save the old server's marks under the new one.
      await chrome.tabs.sendMessage(tabId, { kind: 'draft-clear' })
    } catch {
      /* no content script in that tab (closed, navigated, restricted page) */
    }
    await forgetTab(tabId)
    await markOpen(tabId) // the panel stays open on that tab
  }

  if (origin === null) await chrome.storage.local.remove(SERVER_KEY)
  else await chrome.storage.local.set({ [SERVER_KEY]: { origin } })

  return { ok: true, server: nextChoice }
}

/**
 * May this sender hand the extension a token? Only a page on the CHOSEN server's own origin —
 * the `/extension/connect` page it was sent to. The content script is injected into every
 * site, so without this any page could post a token for an account it controls and the
 * designer's next build would open a pull request in a stranger's project. The origin comes
 * from Chrome (`sender.origin`), not from the page.
 */
export function tokenSenderAllowed(sender: ChromeMessageSender | undefined, server: ServerChoice): boolean {
  if (server.appOrigin === '' || sender?.tab === undefined) return false
  let from = sender.origin
  if (from === undefined) {
    try {
      from = new URL(sender.url ?? sender.tab.url ?? '').origin
    } catch {
      return false
    }
  }
  return from === server.appOrigin
}
