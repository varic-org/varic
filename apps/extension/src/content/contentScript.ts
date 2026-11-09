import { addMeasureEntry, addRegionEntry } from '../capture/areaEntry'
import { createDevtoolsBridge } from '../devtools/devtoolsBridge'
import { createDevtoolsControl } from './devtoolsControl'
import { addPickEntry } from '../capture/pickEntry'
import { createBranchState } from './branchState'
import { sitePointer } from './branchChoice'
import { installConnectBridge } from './connectBridge'
import { collectEnvironment, collectPageContext } from './pageContext'
import { createCaptureController } from '../overlay/captureController'
import { createOverlayControl } from './overlayControl'
import { createPixelService } from '../capture/pixelService'
import { clearShelf } from '../capture/cropAsset'
import { checkPacketSize } from '../packet/packetSize'
import { clearEntries, createDraft, isSpent, liveEntries, removeEntry, toPacket } from '../packet/packetDraft'
import { reviveDraft, serializeDraft } from '../packet/draftCodec'
import { pagesOf, toRows } from '../packet/draftSummary'
import { clearToast, showToast } from '../overlay/toast'
import { isMode } from '../overlay/modeDock'
import type { ArmedBroadcast } from '../types/messagesOverlay'
import type { CaptureSubmission } from '../overlay/modeContext'
import type {
  ContentToWorker,
  DraftBroadcast,
  DraftListResult,
  SubmitResult,
  ToContent,
} from '../types/messages'
import type { PacketDraft } from '../packet/packetDraft'
import type { PacketEntry } from '../types/packet'
import type { SitePointer } from '../types/packet'

/**
 * The unprivileged half. It runs inside the customer's page and shares that page's DOM with
 * the customer's own JavaScript, so it holds NO credential and imports NOTHING from
 * src/background/. Every authenticated call goes over chrome.runtime.sendMessage to the
 * service worker. The build fails if that boundary is ever crossed —
 * src/tooling/bundleGuard.js checks the emitted bundle, not the intention.
 */

let draft: PacketDraft | null = null

/**
 * The branch the designer picked in the panel for THIS build. '' is the project default.
 *
 * IT LIVES HERE, IN THE PAGE, and that is the whole plumbing decision. The packet is built in
 * this file, so keeping the choice next to it makes the value on screen and the value on the
 * wire the same value by construction — `site()` is the only thing that reads it, and
 * `draftList()` is what the panel draws from. It also gets both lifetimes right without
 * anybody maintaining them: a document dies at every navigation, so a branch picked for
 * staging CANNOT ride a build made on prod, and the panel re-reads it with the mark list on
 * every repaint, so a repaint cannot lose it.
 *
 * PER BUILD, NOT PER DOMAIN. Nothing is remembered: this is reset when a build is accepted, so
 * the next session starts at the project default again. `branch_source` therefore only ever
 * says `user_selected` — see branchChoice.ts, and `extension_resolve.CHOSEN_BRANCH_SOURCES`.
 */
const branch = createBranchState()

function site(): SitePointer {
  // BUILT IN branchChoice.ts, AND ONLY THERE. Spelled inline, this sent the literal 'main'
  // with the honest `branch_source: 'default'` — and the backend read the branch and ignored
  // the source. See branchChoice.ts for what that cost and why the pairing is now one tested
  // function instead of two literals sitting next to each other.
  return sitePointer(location.origin, branch.chosen())
}

/**
 * Take the panel's choice, and put it on the draft that is already open.
 *
 * BOTH HALVES ARE NEEDED: a draft opened BEFORE the press was stamped already and has to be
 * rewritten, or the packet ships the branch the designer replaced; one opened after it reads
 * `chosenBranch` in `site()`. A sent draft is spent and is left exactly as it went.
 */
function chooseBranch(value: unknown): void {
  const picked = branch.choose(value)
  if (draft !== null && draft.sent_at === '') {
    Object.assign(draft.site, sitePointer(draft.site.origin, picked))
  }
  // SAVED APART FROM THE DRAFT: `persist()` returns early with none open, so a branch picked
  // before the first mark reached storage nowhere and died at the next navigation (R209).
  rememberBranch(picked)
  // The page announces and the panel re-reads, exactly as it does for a mark. That round trip
  // IS how the choice reaches the screen — nothing here is drawn optimistically.
  announce()
}

/** Called when the designer starts marking up. The build id is minted here, exactly once. */
export function startDraft(): PacketDraft {
  draft = createDraft({
    site: site(),
    page: collectPageContext(),
    environment: collectEnvironment(),
  })
  return draft
}

/**
 * The tab bitmap, shared by everything that needs pixels: pick and region crops, Pick's
 * lens, and the DevTools witness's Start/Capture shots. One instance, because it is also
 * what curtains the overlay for the duration of a shot — and the DevTools witness takes shots
 * without any mode being armed, which is why it is created here rather than inside the
 * controller.
 */
const pixels = createPixelService()

/**
 * The draft, with `currentPage` brought up to date first.
 *
 * EVERY PATH THAT MAKES A MARK GOES THROUGH HERE, and that is the whole point. A build
 * covers one origin but may cover several pages of it: the designer marks up /pricing,
 * walks to /demo in the same tab, and marks again. Both marks ride one build, and each one
 * has to say where IT was made — the route is what tells the resolver which instance of a
 * shared component was meant, so a mark carrying the wrong page is a confident edit to a
 * page nobody was looking at.
 *
 * READ AT MARK TIME, not on navigation. A single-page app changes route with `pushState`
 * and never re-injects this script, so anything hung off a page load would miss the case a
 * designer hits most. `location` is always current; asking it costs nothing.
 */
function markingOn(): PacketDraft {
  // A SENT DRAFT IS SPENT (`isSpent`, packetDraft.ts). `build_id` and `idempotency_key` are
  // minted once per draft, so a mark added after Build would ride a packet the server already
  // has: the submit dedups on the key and returns the ORIGINAL build, and the new mark is
  // silently swallowed. Nothing anywhere would have said so. So the next mark after a build
  // opens a new draft — which is also what makes a panel session exactly one build
  // (EXTENSION_SESSIONS_PLAN §2.1).
  //
  // AUTOMATIC, rather than a "new session" button. The plan replaces `Clear all changes`
  // with `See the build ↗` on acceptance, which leaves the designer no control to press;
  // asking them to press one before marking again would be a rule they discover by losing
  // work. Marking again IS the intent — and the panel's "Mark up this page" over a sent
  // session runs this SAME funnel early (`draft-renew` below), never a second minting path.
  const current = draft === null || isSpent(draft) ? startDraft() : draft
  current.currentPage = collectPageContext()
  return current
}

/**
 * One draft, three kinds of mark, one entry each (a measurement is made inside Pick, by
 * Shift-click, and is still its own entry). Every kind routes through its own entry builder so
 * the `mode` string on the wire is decided in exactly one place per mode — the vocabulary
 * drifted from the backend's once already, silently, because open payloads never 400.
 */
function record(submission: CaptureSubmission): PacketEntry {
  const current = markingOn()
  if (submission.mode === 'pick') return addPickEntry(current, submission.pick)
  if (submission.mode === 'measure') return addMeasureEntry(current, submission.measure)
  return addRegionEntry(current, submission.region)
}

/**
 * The overlay's lifecycle — created on first arm, never for a disarm, and never over a live
 * recording — lives in overlayControl.ts, where a test can drive it. What is wired here:
 * NO TOAST FOR A MARK THAT WORKED. A mark already lands on four surfaces (the change list,
 * the status line's count, the session row, the docked panel itself), so a fifth over the
 * page the designer is looking at is narration. Every toast that survives reports a
 * PROBLEM or a FINDING — those have no other channel to someone whose eyes are on the page.
 */
const overlay = createOverlayControl({
  controller: () =>
    createCaptureController({
      pixels,
      onToast: (message) => showToast(message),
      // The panel's mode row mirrors this. No panel open is the normal case, hence the catch.
      onArmed(mode) {
        const message: ArmedBroadcast = { kind: 'overlay-armed', mode }
        void chrome.runtime.sendMessage(message).catch(() => undefined)
      },
      onSubmit(submission) {
        record(submission)
        announce()
      },
    }),
  stopRecording: () => devtools.stopIfRecording(),
})

/**
 * DevTools capture (§6). The recording lives HERE, in the page, not in the panel: the panel is
 * a popup and it closes the instant the designer clicks into DevTools. A baseline that died
 * with the popup would silently turn "diff against the original" into "diff against the last
 * capture", which is the one thing §6.4 forbids.
 *
 * The control wraps the bridge with the AUTO CAPTURE watcher (devtoolsControl.ts): once Start
 * has taken a baseline — still only ever from the panel's button — DevTools edits are captured
 * by themselves, debounced, each replacing the last. Discard, from either the Build path or
 * the panel's deactivating press, ends the watcher with the recording.
 */
const devtools = createDevtoolsControl({
  bridge: createDevtoolsBridge({
    onPending: (message) => showToast(message),
    exclude: () => null,
    // §2's pixel witness. Null when no screenshot was possible — activeTab lapses on
    // navigation — and the witness falls back to element geometry, correctly labelled.
    // THE LAST CAPTURE'S TOAST GOES BEFORE THE WITNESS SHOT, rather than being hidden for it.
    // It is about to be replaced by this capture's pending line anyway, and hiding it meant
    // it blinked out and back on every DevTools edit made within ten seconds of the last.
    // Gone, nothing of ours is painted, so the shot raises no curtain at all. Two frames for
    // the removal to reach the screen first.
    shot: async () => {
      if (clearToast()) await new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
      return pixels.sample({ x: window.scrollX, y: window.scrollY })
    },
  }),
  markingOn,
  announce,
  onToast: showToast,
})

async function build(): Promise<SubmitResult> {
  const current = draft ?? startDraft()
  const packet = toPacket(current)

  // CHECKED HERE, BEFORE ANYTHING IS SENT. The ingest cap rejects the WHOLE submission, and
  // finding that out after a round trip — as a 400 about a number nothing on screen ever
  // showed — is failing late for no reason. The bytes are already in hand.
  const size = checkPacketSize(JSON.stringify(packet))
  if (!size.ok) {
    showToast(size.reason)
    return { ok: false, error: 'packet_too_large', detail: size.reason, retryable: false }
  }

  const message: ContentToWorker = { kind: 'submit-build', packet }
  const result = await chrome.runtime.sendMessage<ContentToWorker, SubmitResult>(message)
  // The crop BYTES do not ride the packet — the ingest endpoint caps a submission at 1 MiB
  // and three WebP crops would blow it — so they are PUT one by one afterwards, keyed on the
  // ids the packet declared. ONLY AFTER A SUCCESSFUL SUBMIT: there is no build to hang an
  // asset off otherwise, and uploading into a 404 would strand every crop while telling the
  // designer the images failed, when what actually failed was the build.
  // SAID OUT LOUD, both ways. A refusal used to reach the panel as `http_400` and reach the
  // page not at all; the designer is standing in front of the page, so the page is where
  // they are looking.
  if (!result.ok) {
    showToast(result.detail || `Build failed: ${result.error}`)
    return result
  }
  for (const warning of result.warnings ?? []) {
    // An unknown capture mode, an unknown field, a client below the envelope floor. These
    // arrive on a 202 and were dropped on arrival — a warning nobody sees is not a warning.
    showToast(`Varic accepted the build with a note: ${warning.detail || warning.code}`)
  }
  // SEALED THE MOMENT THE BUILD IS ACCEPTED, and BEFORE the crops — the opposite of what
  // this did, for a reason the old comment had backwards.
  //
  // `markingOn()` hands back this same draft for as long as `sent_at` is empty. Crop
  // delivery is N sequential uploads, so sealing afterwards left a window of seconds in
  // which a designer's new mark was appended to a draft whose packet had ALREADY been
  // serialized and sent — not in the build, then stamped spent and dropped by the next
  // `markingOn()`. Silent loss of work they watched themselves do.
  //
  // Sealing here closes that window: a mark made during crop delivery opens a fresh draft
  // and survives. The old comment feared "anything reads the draft between the two", but
  //
  // ONLY AFTER `result.ok`. A failed submit must leave the draft editable, or a network
  // blip would spend a designer's marks and send nothing.
  current.sent_at = new Date().toISOString()
  // THE CHOICE IS SPENT WITH THE DRAFT. It applies to one build — per-build, not
  // remembered-per-domain — so the next session starts at the project default again. The
  // draft that just went keeps the branch it was sent with; only the pending choice resets.
  branch.spend()
  rememberBranch('')
  persist()
  return result
}

/**
 * Tell any open side panel that the list changed.
 *
 * Fire-and-forget, and the catch is not laziness: with no panel open there is no receiver and
 * `sendMessage` rejects, which is the NORMAL case — the designer marks up a page with the
 * panel closed all the time. An unhandled rejection here would print an error in the
 * customer's console on every single pick.
 */
function announce(): void {
  const message: DraftBroadcast = { kind: 'draft-changed' }
  void chrome.runtime.sendMessage(message).catch(() => undefined)
  persist()
}

/**
 * Hand the draft to the worker, which keys it by the tab id Chrome puts on the sender.
 *
 * EVERY change, because there is no other moment to choose. The page can be navigated away
 * from at any instant and nothing tells this script first — the old design kept the draft in
 * a module variable and lost it every time, silently. Persisting on announce() means the
 * saved copy is never more than one mark behind what the designer can see.
 *
 * Fire-and-forget for the same reason announce() is: a worker that has been killed and not
 * yet restarted rejects, and that is normal rather than exceptional.
 */
function rememberBranch(branch: string): void {
  void chrome.runtime.sendMessage({ kind: 'branch-save', branch, origin: location.origin }).catch(() => undefined)
}

function persist(): void {
  if (draft === null) return
  void chrome.runtime
    .sendMessage({ kind: 'draft-save', draft: serializeDraft(draft) })
    .catch(() => undefined)
}

/**
 * Take back whatever this tab had before the page changed under it.
 *
 * RACE, AND THE RULE FOR IT. This is async and the designer may capture something before it
 * resolves — so a draft that appeared while we were asking WINS, and the stored one is
 * dropped. Restoring over it would delete a mark the designer just made and watched appear,
 * which is a worse failure than losing marks from a page they already left.
 */
async function hydrate(): Promise<void> {
  try {
    type Loaded = { draft?: unknown; branch?: string | null }
    const ask = { kind: 'draft-load', origin: location.origin }
    const reply = await chrome.runtime.sendMessage<unknown, Loaded>(ask)
    if (draft !== null) return
    const restored = reviveDraft(reply?.draft)
    // THE BRANCH COMES BACK WHETHER OR NOT A DRAFT DID. The merge rule — including the case
    // where the designer answered while this round trip was still out — is branchState.adopt.
    branch.adopt(typeof reply?.branch === 'string' ? reply.branch : null, restored)
    if (restored === null) return
    draft = restored
  } catch {
    // No worker, or a worker that rejected: the tab simply starts fresh.
  }
}

/**
 * ANNOUNCE ON ARRIVAL, whether or not anything was restored.
 *
 * A fresh document is the only signal that this tab has navigated, and the panel cannot get
 * it any other way: `tabs.onUpdated` reports `url: undefined` without the `tabs` permission,
 * which this extension does not hold and will not ask for (it reads as "read your browsing
 * history" on the Web Store listing for one string the page already knows). So the page says
 * it has arrived and the panel re-reads — the list, and the origin the site check is keyed
 * on. It used to announce only when a draft came back, so a designer who navigated to a
 * different site kept looking at the previous site's name.
 */
void hydrate().finally(announce)

installConnectBridge()

/** The mock's section label: which page these marks belong to. */
function route(): string {
  return `${location.host}${location.pathname}`.replace(/\/$/, '')
}

function draftList(): DraftListResult {
  const entries = draft === null ? [] : liveEntries(draft.entries)
  return {
    kind: 'draft',
    rows: toRows(entries),
    route: route(),
    // TWO SPELLINGS OF "WHERE", and they are not interchangeable. `route` is host+path, a
    // label for the section header. `origin` is a real origin, scheme and all, and is the
    // only one the backend's site lookup can match — see DraftListResult.origin. The panel
    // holds no `tabs` permission and cannot read either from Chrome, so the page says both.
    origin: location.origin,
    // Where the MARKS are from, which is `origin` on every healthy page and differs only
    // when a draft has outlived a cross-origin navigation. The panel refuses to build on
    // that rather than opening a pull request in the first site's project while naming the
    // second one's.
    marks_origin: draft?.site.origin ?? '',
    // WHERE THE PANEL READS THE CHOICE FROM. Not a copy the panel keeps: this is the same
    // state `site()` stamps onto the packet, so the card and the wire cannot disagree.
    branch: branch.chosen(),
    // WHAT THE PANEL NAMES A SESSION AFTER. The draft is the session — same id, same clock —
    // and only the page can answer what it should be called (`document.title`) or which
    // pages its marks landed on. The panel has no DOM but its own.
    session:
      draft === null
        ? null
        : {
            build_id: draft.build_id,
            title: draft.page.title,
            created_at: draft.created_at,
            sent_at: draft.sent_at,
            pages: pagesOf(entries),
          },
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  const msg = message as ToContent
  // Liveness probe. The panel injects this bundle on demand for tabs that predate the
  // extension, and it must be able to tell "already here" from "needs injecting" WITHOUT
  // side effects — injecting twice registers a second listener and doubles every reply.
  if ((msg as { kind?: string })?.kind === 'ping') {
    sendResponse({ ok: true })
    return false
  }
  if (msg?.kind === 'draft-list') {
    sendResponse(draftList())
    return false
  }
  if (msg?.kind === 'entry-remove' || msg?.kind === 'draft-clear') {
    if (draft !== null) {
      if (msg.kind === 'draft-clear') {
        clearEntries(draft)
        // AND THE PIXELS. `clearEntries` drops every AssetRef that pointed at the shelved
        // crops, and nothing else can ever reach them — `attachAsset` only runs from a live
        // popover — so held bytes are a leak for the life of the page.
        clearShelf()
      } else removeEntry(draft, msg.entry_id)
    }
    sendResponse(draftList())
    return false
  }
  if (msg?.kind === 'branch-choose') {
    chooseBranch(msg.branch)
    sendResponse({ ok: true })
    return false
  }
  // The panel's mode row arms the overlay directly. `null` disarms — see ToContent. The
  // arm is async because it stops any live recording FIRST (one active thing at a time —
  // overlayControl.ts); the disarm answers synchronously and never grows an overlay.
  if (msg?.kind === 'overlay-mode') {
    if (msg.mode === null) {
      overlay.disarm()
      sendResponse({ ok: true })
      return false
    }
    // A mode this build cannot arm (an older panel still offering Draw or Measure) is REFUSED
    // out loud: answering `ok` let that panel light a button over a page with nothing armed.
    if (!isMode(msg.mode)) {
      sendResponse({ ok: false, error: 'this build cannot arm that mode' })
      return false
    }
    void overlay.arm(msg.mode).then(() => sendResponse({ ok: true }))
    return true
  }
  if (msg?.kind === 'overlay-close') {
    overlay.close()
    sendResponse({ ok: true })
    return false
  }
  if (msg?.kind === 'overlay-toggle') {
    if (!msg.on) {
      overlay.disarm()
      sendResponse({ ok: true, build_id: '', warnings: [] })
      return false
    }
    void overlay.arm().then(() => sendResponse({ ok: true, build_id: '', warnings: [] }))
    return true
  }
  if (msg?.kind === 'devtools-discard') {
    sendResponse(devtools.discard())
    return false
  }
  // THE PAGE IS THE AUTHORITY ON WHETHER A BASELINE EXISTS, and this is how the panel asks.
  // Cheap on purpose — two fields off an object already in hand, no sweep — because the panel
  // asks on every repaint, which is also every tab switch, every focus and every draft change.
  if (msg?.kind === 'devtools-state') {
    sendResponse(devtools.state())
    return false
  }
  if (msg?.kind === 'devtools-start' || msg?.kind === 'devtools-capture') {
    // STARTING A RECORDING DISARMS ANY ARMED PICKER, in this same handler — one active
    // thing at a time. The panel used to send a separate fire-and-forget overlay-mode:null
    // that raced this message, and a picker armed FROM THE PAGE (the dock's own buttons)
    // was invisible to the panel entirely, so its guard skipped the disarm and the dock
    // floated stale pressed state through the whole recording.
    if (msg.kind === 'devtools-start') overlay.disarm()
    const run = msg.kind === 'devtools-start' ? devtools.start() : devtools.capture()
    run.then(sendResponse, (err: unknown) => sendResponse({ kind: 'error', error: String(err) }))
    return true
  }
  // The panel's "Mark up this page" over a SENT session. A spent draft is not a place marks
  // can land (§7), so the fresh one is opened NOW — through markingOn(), the same funnel the
  // next mark would have used, never a second minting path — and the clean list goes back in
  // the same reply. An UNSENT draft is left exactly as it is: renewing must never discard
  // work in progress. No draft at all mints nothing — the first mark still does that.
  if (msg?.kind === 'draft-renew') {
    if (isSpent(draft)) {
      markingOn()
      announce()
    }
    sendResponse(draftList())
    return false
  }
  if (msg?.kind !== 'build-now') return false
  build().then(sendResponse, (err: unknown) => {
    sendResponse({ ok: false, error: String(err), retryable: false })
  })
  return true
})
