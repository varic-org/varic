import { authStatus, clearToken, storeToken } from './auth'
import { begin as beginSignIn, cancel as cancelSignIn } from './signIn'
import { loadCrop, saveCrop } from './cropShelf'
import { captureViewport } from './tabCapture'
import { forgetTab, loadBranch, loadDraft, markOpen, saveBranch, saveDraft } from './tabSessions'
import { fetchBranches, fetchBuildStatus, fetchSite, submitPacket, createAsset } from './transport'
import { attachOrigin, fetchProjects } from './transportProjects'
import { switchServer, tokenSenderAllowed } from './serverSwitch'
import { loadServer } from '../server'
import type { ContentToWorker, WorkerResponse } from '../types/messages'

/**
 * The privileged half of the extension. Everything that needs the token happens here and
 * only here; the content script reaches it through chrome.runtime messages (src/types/
 * messages.ts) and gets back results, never credentials.
 */

// STATED, not assumed. TRUSTED_CONTEXTS is already the default for
// chrome.storage.session — and a default is a thing that can change under us, or be flipped
// by some other line of code, with no test anywhere that notices. The token lives in this
// area; that content scripts cannot read it is the property the whole background/content
// split exists to hold, so it is asserted at startup rather than inherited.
void chrome.storage.session
  .setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' })
  .catch((err: unknown) => {
    console.error('varic: could not restrict chrome.storage.session to trusted contexts', err)
  })

/**
 * The toolbar button opens the docked panel ON THE TAB IT WAS CLICKED ON, and there is no
 * popup at all.
 *
 * WHY NO POPUP: two surfaces showing the same draft is two surfaces that can disagree about
 * it, and the popup could never show the draft honestly anyway — it closes the moment the
 * designer clicks the page they are marking up.
 *
 * WHY NOT `openPanelOnActionClick` ANY MORE. That flag opens the panel for the WINDOW, so
 * opening it on one tab put it on every tab — the panel then described whichever tab had
 * focus while the designer was looking at another. The failure that matters is not the
 * clutter: it is that the panel and the page could disagree about which tab they were
 * talking about, which is how somebody presses Build believing they are shipping the marks
 * in front of them. So the panel is DISABLED globally and enabled per tab, on click.
 *
 * Failures are logged, not swallowed: a silent one here leaves a toolbar button that does
 * nothing, which is indistinguishable from the extension being broken.
 */
void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch((err: unknown) => {
  console.error('varic: could not take manual control of the side panel', err)
})
void chrome.sidePanel.setOptions({ enabled: false }).catch((err: unknown) => {
  console.error('varic: could not disable the side panel by default', err)
})

chrome.action.onClicked.addListener((tab) => {
  const tabId = tab.id
  if (tabId === undefined) return
  // NOTHING IS AWAITED BEFORE `open`, and that is the whole shape of this handler.
  // `sidePanel.open()` is gesture-gated: it must be CALLED synchronously inside the click
  // that triggered it. An `await` before it — even on setOptions, which is fast — ends the
  // gesture, and Chrome then rejects the open with "may only be called in response to a
  // user gesture". The toolbar button does nothing, with the reason only visible in the
  // worker's own console.
  //
  // So both calls are dispatched in this turn and their promises handled after. Chrome
  // processes them in order on the same channel, so the panel is enabled for this tab
  // before the open is serviced.
  const enabling = chrome.sidePanel.setOptions({
    tabId,
    path: 'panel/panel.html',
    enabled: true,
  })
  const opening = chrome.sidePanel.open({ tabId })
  void Promise.all([enabling, opening, markOpen(tabId)]).catch((err: unknown) => {
    console.error('varic: could not open the side panel for tab', tabId, err)
  })
})

/**
 * The panel closing must disarm the page it was driving.
 *
 * A designer who closes the panel has stopped marking up — but the overlay lives in the
 * PAGE, and nothing was telling it. So the mode dock stayed on screen with Region still
 * armed, over a page the designer had gone back to using, and every click was captured by a
 * tool they thought they had put away.
 *
 * A PORT, because there is no "panel closed" event. The panel opens one on load and Chrome
 * disconnects it when the document goes away — closed, navigated, or crashed. It also names
 * the tab it belongs to, since a per-tab panel is only ever driving that one.
 */
chrome.runtime.onConnect.addListener((port) => {
  const match = /^varic-panel:(\d+)$/.exec(port.name)
  if (match === null) return
  port.onDisconnect.addListener(() => {
    // EVERY TAB, not the one in the port name.
    //
    // The name carries the tab that was active when the panel LOADED, and a docked panel
    // outlives that: arm Pick on tab A, switch to tab B, arm there, close the panel — and B
    // kept its mode dock forever, because only A was ever named. Reported from a real
    // session: "when i close varic extension.. sometime it does not close fully.. i can see
    // pick menue and all". The port still names a tab and that is still worth keeping (it is
    // what makes the message meaningful to read in a log), but it is not the close list.
    //
    // A BROADCAST rather than a tracked set, deliberately. The panel arms the overlay by
    // messaging the page directly, so the worker never sees an arm and could only learn the
    // set by having the panel tell it — a second thing to keep in step, in a file with no
    // headroom, to save messaging tabs that answer instantly. `overlay-close` on a tab with
    // no overlay is a no-op, and a tab with no content script rejects; both are the outcome
    // we want, so both are swallowed.
    //
    // `tabs.query({})` needs no `tabs` permission for ids — url and title are what that
    // permission gates, and neither is read here.
    void chrome.tabs
      .query({})
      .then((tabs) =>
        Promise.all(
          tabs.map((t) =>
            t.id === undefined
              ? undefined
              : chrome.tabs.sendMessage(t.id, { kind: 'overlay-close' }).catch(() => undefined),
          ),
        ),
      )
      .catch(() => undefined)
  })
})

/** A closed tab takes its session with it, and nothing else's. */
chrome.tabs.onRemoved.addListener((tabId) => {
  void forgetTab(tabId).catch(() => undefined)
})

/**
 * Leaving the SITE ends the session; moving around inside it does not.
 *
 * WHY THIS IS NOT `tabs.onUpdated`. It was, and it could never have worked: `change.url` is
 * only populated when the extension holds the `tabs` permission or a host permission
 * matching that URL. This extension holds neither for customer sites — `content_scripts`
 * injection does not grant URL visibility — so the listener fired with `url: undefined` on
 * every real page and the reset never happened. Caught by driving a real browser; invisible
 * to every unit test, because the mock supplied a url the browser does not.
 *
 * So the ORIGIN comes from the content script, which knows its own `location.origin` without
 * anyone's permission, and is re-injected by Chrome on every navigation. `draft-load` is
 * therefore the natural moment: the tab says where it is now, and a draft belonging to a
 * different origin is dropped rather than handed back.
 *
 * Adding the `tabs` permission would also have worked, and would have put "read your
 * browsing history" on the Web Store listing for a feature that needs one string the page
 * already tells us.
 */

/** The tab a panel message is about: the active one in the current window. */
async function activeTabId(): Promise<number | undefined> {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
    return tab?.id
  } catch {
    return undefined
  }
}

function fromBase64(value: string): Uint8Array {
  const binary = atob(value)
  const out = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i)
  return out
}

function isMessage(value: unknown): value is ContentToWorker {
  return typeof value === 'object' && value !== null && typeof (value as { kind?: unknown }).kind === 'string'
}

async function handle(
  message: ContentToWorker,
  sender?: ChromeMessageSender,
): Promise<WorkerResponse> {
  // THE TAB ID COMES FROM CHROME, never from the message. A page that could name its own
  // tab could read or overwrite another tab's marks.
  //
  // `sender.tab` is UNDEFINED for a message from the side panel — it is an extension page,
  // not a tab. That is why every thumbnail came back empty and the panel reported three
  // marks as having lost their screenshot: the crop was shelved under the SITE tab's id,
  // and the panel asking for it could not say which tab it meant.
  //
  // So writes stay strictly on `sender.tab.id` (a page may only touch its own tab), and
  // panel-originated READS fall back to the active tab of the current window — which is the
  // tab a docked panel belongs to, and the same resolution `tabAction` already uses for
  // every other thing the panel asks of the page.
  const tabId = sender?.tab?.id
  switch (message.kind) {
    case 'auth-status':
      return authStatus()
    case 'draft-save':
      if (tabId === undefined) return { ok: false, error: 'no_tab', retryable: false }
      await saveDraft(tabId, message.draft)
      return { ok: true }
    case 'branch-save':
      // SEPARATE FROM `draft-save` BECAUSE IT OUTLIVES THE DRAFT. The page sends this the
      // moment the choice is made, whether or not a mark has been captured yet, and again
      // with '' when a build spends it.
      if (tabId === undefined) return { ok: false, error: 'no_tab', retryable: false }
      // STAMPED WITH THE ORIGIN THE PAGE IS ON. The worker cannot read a tab's URL without the
      // `tabs` permission, so the page says where it is — the same arrangement `draft-load`
      // uses, and what lets the choice be dropped without a draft to borrow an origin from.
      await saveBranch(tabId, message.branch, message.origin)
      return { ok: true }
    case 'draft-load': {
      if (tabId === undefined) return { kind: 'draft-loaded', draft: null, branch: null }
      const stored = (await loadDraft(tabId)) as { site?: { origin?: string } } | null
      const was = stored?.site?.origin
      // A draft from another origin describes a page this tab has left. Dropped here rather
      // than handed back, so the tab starts clean and the stale marks cannot be built.
      if (typeof was === 'string' && was !== '' && message.origin !== '' && was !== message.origin) {
        await forgetTab(tabId)
        return { kind: 'draft-loaded', draft: null, branch: null }
      }
      // THE PENDING CHOICE RIDES THE SAME REPLY, so a branch picked before the first mark
      // comes back even though there is no draft to carry it.
      //
      // IT CHECKS THE ORIGIN ITSELF rather than trusting the guard above, and that is not
      // belt-and-braces — the guard reads its origin off the STORED DRAFT, so with no draft
      // there is nothing to compare and it never fires. Picking a branch before the first
      // mark writes ONLY this key, which is exactly that state, so the choice was handed
      // straight to the next site. `loadBranch` drops it when the origin has moved (R209).
      return { kind: 'draft-loaded', draft: stored, branch: await loadBranch(tabId, message.origin) }
    }
    case 'submit-build':
      return submitPacket(message.packet, (await loadServer()).apiBase)
    case 'create-asset':
      // The bytes arrived base64 over the message hop (JSON serialization); the wire body
      // is raw. Decoding HERE keeps `atob` off the hot path in the customer's page.
      return createAsset(
        fromBase64(message.data_base64),
        { role: message.role, w: message.w, h: message.h, sha256: message.sha256 },
        (await loadServer()).apiBase,
      )
    case 'capture-viewport':
      return captureViewport(message.format)
    case 'sign-in': {
      const settled = await beginSignIn((await loadServer()).appBase)
      return settled.phase === 'signed_in'
        ? { kind: 'sign-in', signed_in: true, account: settled.account }
        : {
            kind: 'sign-in',
            signed_in: false,
            reason: settled.phase === 'failed' ? settled.reason : '',
          }
    }
    case 'token-granted':
      // ONLY FROM THE CHOSEN SERVER'S OWN PAGE, checked here on Chrome's word for the sender's
      // origin (R730): the connect bridge runs on every site and no longer knows the server.
      if (!tokenSenderAllowed(sender, await loadServer())) {
        return { ok: false, error: 'not_allowed', retryable: false }
      }
      await storeToken(message.token, message.account || 'your account')
      return { ok: true }
    case 'server-set': {
      // Our own pages only, like the gate below: changing server signs out and drops every
      // tab's unsent work, which no page may trigger.
      if (!(sender?.url ?? '').startsWith(`chrome-extension://${chrome.runtime.id}/`)) {
        return { ok: false, error: 'not_allowed', retryable: false }
      }
      const switched = await switchServer(message.origin)
      return switched.ok ? { ok: true } : { ok: false, error: switched.error, retryable: false }
    }
    case 'sign-out':
      cancelSignIn()
      await clearToken()
      return { ok: true }
    case 'crop-save':
      if (tabId === undefined) return { ok: false, error: 'no_tab', retryable: false }
      return { ok: true, kept: await saveCrop(tabId, message) }
    case 'build-status':
      // NOT SCOPED TO A TAB, and it does not need to be: the poll is scoped SERVER-side to
      // the projects this token's human can reach (404 otherwise), and a build id is not a
      // secret to the person who pressed Build. The panel asks for the ids it stored itself.
      return fetchBuildStatus(message.build_id, (await loadServer()).apiBase)
    case 'site':
    case 'branches':
    case 'projects':
    case 'attach-origin': {
      // OUR OWN PAGES ONLY, unlike `build-status` next door, and the difference is not
      // fussiness. This bundle is injected into EVERY http(s) page, so an ungated handler
      // lets any site ask `{kind:'site', origin:'https://competitor.example'}` and read back
      // whether the designer has a project for it. It crosses no tenant boundary — the
      // server confines every answer to this token's own projects — but it turns a customer's
      // page into an oracle for the designer's private project list, one origin per question.
      //
      // Same test as `crop-load` below, and for the same reason its comment gives: the panel
      // has no `sender.tab`, so presence of a tab is not the discriminator. The sender's URL
      // on our own extension origin is.
      //
      // ONE GATE FOR ALL FOUR, in one `case`, so they cannot drift apart. Each is the same
      // private fact one step further out: `site` answers about an origin the asker already
      // named, `branches` names the repository behind it, `projects` returns the designer's
      // ENTIRE roster with no origin to guess at — and `attach-origin` is a WRITE, the only
      // one on this gate. An ungated write would let any page bind an origin it chose to a
      // project it named, which is the authorization boundary itself.
      if (!(sender?.url ?? '').startsWith(`chrome-extension://${chrome.runtime.id}/`)) {
        return { ok: false, error: 'not_allowed', detail: 'Only the Varic panel may ask this.' }
      }
      // Narrowed by `kind`, which is how each message's own fields are readable here without
      // splitting the shared gate above into four cases that could then drift apart.
      const { apiBase } = await loadServer()
      if (message.kind === 'site') return fetchSite(message.origin, apiBase)
      if (message.kind === 'branches') return fetchBranches(message.origin, message.q, apiBase)
      if (message.kind === 'projects') return fetchProjects(apiBase)
      return attachOrigin(message.project_id, message.origin, apiBase)
    }
    case 'crop-load': {
      // WHO IS ALLOWED TO NAME A TAB. Our own pages are; a customer's page is not.
      //
      // `sender.tab` is not the discriminator it looks like. The docked side panel has no
      // tab, but the SAME document opened as a tab does — so keying off its presence made
      // the worker look up the panel's own tab id and find nothing, which is why every
      // thumbnail came back empty. The honest test is the sender's URL: our extension's
      // own origin.
      //
      // A content script must never be trusted with `tab_id`. Reading another tab's crop is
      // reading a screenshot of a page the designer took somewhere else.
      const ours = (sender?.url ?? '').startsWith(`chrome-extension://${chrome.runtime.id}/`)
      const from = ours ? (message.tab_id ?? (await activeTabId())) : tabId
      return from === undefined
        ? { kind: 'crop-loaded', asset_id: message.asset_id }
        : loadCrop(from, message.asset_id)
    }
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!isMessage(message)) {
    sendResponse({ ok: false, error: 'unknown_message', retryable: false })
    return false
  }
  handle(message, sender).then(sendResponse, (err: unknown) => {
    sendResponse({ ok: false, error: String(err), retryable: false })
  })
  // Keep the message channel open for the async reply.
  return true
})

export { handle }
