import { initPanelServer, panelServer } from './panelServer'
import { wireBuildPress } from './buildPress'
import { createDevtoolsMode } from './devtoolsMode'
import { createSessions, footerFor, linkFor } from './sessionController'
import { clearDraft, dropEntry, listDraft, renewDraft, setMode } from './tabAction'
import { armedStatus, followPage } from './armedMirror'
import { createPanelView } from './panelView'
import { paintShots, toggleShot } from './shotViewer'
import { modeForScreen, nextMode } from './panelShell'
import { buildIntent } from './siteNotice'
import { createBranchPicker } from './branchAction'
import { createSiteLookup } from './siteAction'
import { createProjectPicker } from './projectAction'
import { wireSiteActs } from './siteActs'
import { createPanelAuth } from './panelAuth'
import type { DraftView } from './tabAction'
import type { Mode } from '../overlay/modeDock'
import type { Screen } from './panelView'

/**
 * The side panel (`chrome.sidePanel`), docked beside the page — the mock's `aside.panel`.
 *
 * IT IS NOT A POPUP ANY MORE, and that is the whole reason this file changed shape. A popup
 * closes the instant the designer clicks the page, so it could never show the mode that is
 * armed, the list of marks, or what a capture just found; the three bare buttons it had were
 * the most it could honestly be. A docked panel is on screen the whole time the designer is
 * working, so it owns the mode row and the change list, and it re-reads the draft from the
 * page whenever the page says the draft moved.
 *
 * What has NOT changed: the credential still never comes near here (the worker answers
 * yes/no), and the draft still lives in the page, not in this panel.
 */
await initPanelServer() // R730: the server is fixed for this panel's life; choosing reloads it
const view = createPanelView()
let armed: Mode | null = null

/**
 * The last thing the page told us the draft was.
 *
 * Held because the panel now has a SECOND source of repaints — a build's status arriving on
 * the poll — and that one has no draft to hand. Redrawing from the last known list is what
 * lets a status change land without a round trip to the page for marks that have not moved.
 */
let lastView: DraftView = {
  rows: [],
  route: '',
  problem: '',
  origin: '',
  marksOrigin: '',
  branch: '',
  tab: null,
}

/**
 * Which project this tab builds into. Held here, drawn from `draw()`, and never painted from
 * the callback that resolved it: `draw()` rewrites the whole header on every repaint —
 * including the 5s status poll — so a name written straight from an async reply would be on
 * screen for one tick and then silently revert.
 */
const site = createSiteLookup(repaint, panelServer().appBase)

/** Which branch THIS build opens against. The answer lives in the page — see branchAction.ts. */
const branchPick = createBranchPicker(repaint)

/** Which project an UNCONNECTED site connects to. `leave` goes back to the site lookup,
 *  which owns `appBase` and the clipboard — see projectAction.ts. */
const projectPick = createProjectPicker(repaint, {
  recheck: () => site.recheck(),
  status: (line, tone) => view.status(line, tone),
  leave: (kind) => site.act(kind),
})

const sessions = createSessions(repaint)
// `armed` is read at call time, not captured: auth repaints the mode row and the panel owns
// which mode is on. See panelAuth.ts for why this lives outside this file at all.
const auth = createPanelAuth({
  view,
  modes: () => view.modes(armed, true),
  list: () => refreshList(),
})
// It no longer takes an `armed` getter: the DevTools control reads pressed exactly while
// recording (panelShell.devPressed), because a recording and an armed picker can no longer
// coexist — one active thing at a time, enforced below and in the page.
const devMode = createDevtoolsMode(view, () => refreshList())

/** Which screen is on — see `openOnSessions` for why it is always the list first. */
let screen: Screen = 'work'
let screenChosen = false

/**
 * The panel OPENS ON THE SESSIONS. Always, including on a tab that has none.
 *
 * It used to open on the marking surface when a tab had no history, on the reasoning that an
 * empty list is not worth a click before a designer's first mark. That reasoning was wrong in
 * the way that matters: someone looking for the list opens the panel and does not find it,
 * because the state they are in is exactly the state that hid it. A first screen you sometimes
 * get is not a first screen.
 *
 * The empty list carries its own primary button, so the cost is one press.
 */
function openOnSessions(): void {
  if (screenChosen) return
  screenChosen = true
  screen = 'list'
  view.screen(screen)
}

/**
 * Move between the two screens, taking the armed mode with it. LEAVING THE MARKING SURFACE
 * DISARMS: an overlay armed on the marking surface stayed active on the sessions screen,
 * eating that page's clicks behind a screen with no mode row on it. The teardown is the
 * same page message a mode toggle sends, and `armed` clears even when the page cannot be
 * told (no receiver means no overlay to tear down) — the row must show nothing pressed
 * either way. RETURNING ARMS NOTHING: the row arrives unpressed and the press is the
 * designer's to make. `modeForScreen` (panelShell.ts) is that decision, pure and tested.
 */
function setScreen(next: Screen): void {
  screenChosen = true
  screen = next
  const keep = modeForScreen(next, armed) as Mode | null
  if (keep !== armed) {
    armed = keep
    view.modes(armed, true)
    void setMode(null)
  }
  draw()
}

/** To the marking surface. */
const goWork = (): void => setScreen('work')

/**
 * One place decides what the list and the Build button say.
 *
 * `loud` is why this takes a flag. A docked panel re-reads the list constantly — on every
 * broadcast, on every focus — and most of the time it is looking at a tab that has no content
 * script and never will (a chrome:// page, the Web Store, a PDF). Shouting "Varic is not
 * running on this tab" over a perfectly good status line, unprompted, teaches the designer to
 * ignore the status line. So a passive refresh draws an empty list quietly, and only a
 * refresh the designer ASKED for reports why it could not do the thing they asked for.
 */
let lastCount = -1

/**
 * Everything the panel draws from state it already has — no message to the page.
 *
 * Called by paintDraft AND by the session controller when a poll moves a row, which is why
 * it reads `lastView` rather than taking a draft: the poll knows a build's status and knows
 * nothing whatsoever about marks.
 */
/**
 * THE ONLY REPAINT AN ASYNC CALLBACK MAY CALL.
 *
 * `draw()` replaces the session list wholesale, taking the open rename input — and the
 * half-typed name in it — with it. `paintDraft` already knew that and guarded its own call,
 * but the site lookup, the branch picker and the session poll each called `draw()` raw, and
 * each resolves on its own schedule while the designer is typing. The site reply is the
 * likeliest of the three: it lands whenever the panel takes focus.
 */
function repaint(): void {
  if (!sessions.editing()) draw()
}

function draw(): void {
  const draft = lastView
  const all = sessions.all()
  view.sessions(all.html, all.count)
  view.screen(screen)
  // A VIEWED past session shows its own marks (the ledger, in `chunk()`) and no change list
  // under them — the tab's live draft is not what that build was made of.
  view.list(sessions.viewing() ? null : draft.rows, draft.route, sessions.chunk())
  // The list is redrawn wholesale on every change, so the pictures are refilled with it.
  // Async and unawaited: a thumbnail arriving a frame later is fine, a list that waits for
  // pixels before showing the designer their own mark is not.
  void paintShots(view.el('listwrap'), (n) => {
    // BOTH HALVES OF THE OLD SENTENCE WERE WRONG. It said the mark "lost its screenshot"
    // and "will be reported rather than asked about". The worker shelf is the PREVIEW copy
    // — delivery uploads from the content script's own bytes — so a shelf miss costs the
    // thumbnail here and nothing that reaches the build. And nothing is ever "asked about":
    // `packetDraft.CAPABILITIES` deliberately omits `answer_questions`, and the ask step was
    // retired on 2026-08-25. Telling a designer their work is degraded when it is not is the
    // same class of defect as the crop cap that produced this message in the first place.
    view.status(
      `${n} mark${n === 1 ? '' : 's'} could not keep ${n === 1 ? 'its' : 'their'} preview ` +
        `here — the screenshot still goes with the build.`,
      'bad',
    )
  })
  const where = site.state()
  view.site(where, draft.route, branchPick.at(where, draft.origin, draft.branch), projectPick.at(where))
  // ONE SESSION IS ONE BUILD, so a sent session's Build button is done: it says so and stays
  // disabled, and the clear beside it becomes the way back to what was sent. The next mark
  // opens the next session and the footer comes back by itself.
  const current = sessions.current()
  const sent = current !== null && current.sent_at !== ''
  // Enabled on COUNT alone, unless the SITE says otherwise. Pressing it signed out starts
  // signing in rather than failing — a dead button with marks behind it is the moment a
  // designer decides the tool is broken. `moved` is the one state that outranks that rule,
  // because its failure is not a confused designer but a pull request in the wrong repo.
  const intent = buildIntent(where, draft.rows.length)
  if (intent.reason !== '') view.status(intent.reason, 'bad')
  view.build(draft.rows.length, intent.enabled, sent ? 'sent' : 'idle', intent.label)
  view.footer(footerFor(current, sent, draft.rows.length))
}

function paintDraft(draft: DraftView, loud = false): Promise<void> {
  lastView = draft
  // POINTED BEFORE THE DRAW, so a changed account or a changed origin blanks the project line
  // in the same frame the new list arrives in. Pointing it afterwards would leave the previous
  // site's project beside this site's marks for as long as the round trip takes (R205).
  site.point({
    account: auth.signedIn() ? (auth.account() ?? 'you') : undefined,
    origin: draft.origin,
    marksOrigin: draft.marksOrigin,
    marks: draft.rows.length,
  })
  // Fold the draft into the session list first, then draw once. `sync` is async (storage),
  // so the draw it triggers is the one that has the current row in it; drawing before it
  // would flash the previous session's name for a frame on every mark. RETURNED rather than
  // fired and forgotten, so boot can wait for the sessions to be read before it decides
  // which screen to open on.
  const settled = sessions
    .sync(draft.session, draft.rows.length, draft.route, draft.tab)
    // NEVER OVER AN OPEN RENAME — `repaint` is that guard, and now every async caller shares it.
    .then(repaint)
  if (loud && draft.problem !== '') {
    view.status(draft.problem, 'bad')
  } else if (draft.rows.length !== lastCount && lastCount !== -1) {
    // SAY THE COUNT. A designer picked an element, edited the text, pressed "Add change" —
    // and the status line still read "Hover the page", through all of it. They then pressed
    // Build with an empty list and nothing was sent, with nothing on screen explaining why.
    // The number of marks is the panel's most important piece of state; it is now the thing
    // the status line reports whenever it moves.
    const n = draft.rows.length
    view.status(n === 0 ? 'Nothing marked yet.' : `${n} change${n === 1 ? '' : 's'} ready to build.`)
  }
  lastCount = draft.rows.length
  return settled
}

async function refreshList(): Promise<void> {
  await paintDraft(await listDraft())
  // THE PAGE IS ASKED, EVERY TIME — on every tab switch, focus and draft change. It is all
  // that stands between the DevTools button and a lit `Capture` over a page with no baseline.
  await devMode.sync()
}

/**
 * NOTHING ARMS A MODE BUT A PRESS ON ITS BUTTON. The mock opened with Pick pressed, and
 * for a while `goWork` armed Pick on arrival — until the other side of an auto-arm showed
 * up: a mode active that nobody was using. Arming now happens only here, from the
 * designer's own click; disarming has one extra caller, `setScreen`, on the way out.
 */
async function pickMode(mode: Mode): Promise<void> {
  const next = nextMode(armed, mode) as Mode | null
  // ONE ACTIVE THING AT A TIME. Arming a picker while a recording is on STOPS the recording first
  // — the same stop path the deactivating press takes, final flush included, so an edit still
  // inside the auto capture's debounce window rides along instead of being dropped. Nothing is
  // refused and nothing goes dead (R6): the press means "I am marking now", and the recording ends
  // the way every recording ends. The one abort is a stop the page never confirmed — arming over a
  // possibly-live recording is the state this rule exists to make unrepresentable, and
  // stopForArm's failure line is already on screen. (While recording, `armed` is always null, so
  // `next` is never a disarm here.)
  if (next !== null && devMode.recording() && !(await devMode.stopForArm())) return
  const problem = await setMode(next)
  if (problem !== '') {
    view.status(problem, 'bad')
    return
  }
  setArmed(next)
}

function setArmed(mode: Mode | null): void {
  armed = mode
  view.modes(armed, true)
  view.status(armedStatus(mode))
}

view.el('modes').addEventListener('click', (event) => {
  const target = event.target as Element
  // The DevTools control is in this row and is NOT one of the modes: it takes no pointer, so it
  // skips `nextMode` entirely. STARTING a recording disarms the armed picker — one active
  // thing at a time — and the authoritative disarm is PAGE-SIDE, inside the same
  // `devtools-start` handler (contentScript.ts), so no second message can race the start
  // and page-armed state the panel never learned about (the dock's own buttons) goes too.
  // The panel's copy is sent AWAITED, not fire-and-forget: the old `void setMode(null)`
  // raced the start message, and it is still what reaches a page running an older content
  // bundle whose start handler does not disarm. A deactivating press takes nothing, because
  // while recording nothing is armed to take.
  if (target.closest('button[data-dev]') !== null) {
    void (async () => {
      if (!devMode.recording() && armed !== null) {
        armed = null
        view.modes(armed, true)
        await setMode(null)
      }
      await devMode.press()
    })()
    return
  }
  const button = target.closest('button[data-mode]')
  if (button === null) return
  void pickMode(button.getAttribute('data-mode') as Mode)
})

// Delegated, because the list is replaced wholesale on every draft change and per-row
// listeners would have to be re-bound each time — which is exactly the kind of bookkeeping
// that ends with a dead delete button nobody notices.
view.el('listwrap').addEventListener('click', (event) => {
  const target = event.target as Element

  // SESSION CONTROLS FIRST, for the same reason the delete is claimed before the row: they
  // sit inside a `.item`, and the row's own handler would otherwise open a mark drawer on
  // the way to renaming a session that has no marks in it.
  if (sessions.click(target)) return

  // DELETE FIRST, and that ordering is the whole point. The row is now one big toggle, so
  // anything that is NOT a toggle has to be claimed before the row's own handler runs —
  // otherwise the × opens the drawer on its way to deleting, or stops working entirely.
  const del = target.closest('button.del')
  if (del !== null) {
    void (async () => {
      void paintDraft(await dropEntry(del.getAttribute('data-entry') ?? ''), true)
    })()
    return
  }

  // THE WHOLE ROW OPENS IT. Aiming at a 12px chevron to see what a mark contains is a tax
  // on the thing a designer does most; the chevron stays as the affordance that says the row
  // can open at all.
  const row = target.closest('.item')
  if (row === null) return
  const entryId = row.querySelector('.del')?.getAttribute('data-entry') ?? ''
  if (entryId === '') return
  // A row with nothing under it must not look like it responded. `toggleShot` is a no-op
  // without a panel, which is exactly the right behaviour here.
  toggleShot(view.el('listwrap'), entryId)
})

// BOTH SCREENS. A session row is drawn on the marking screen AND on the sessions screen, and
// the rename listeners were bound to the marking screen only — so renaming from the list,
// which is where the panel opens and therefore where renaming actually happens, did nothing
// at all when you pressed Enter. The name is in two places; so are the listeners.
for (const container of ['listwrap', 'sessions']) sessions.wireRename(view.el(container))

/** The header's back arrow, which exists only on the marking side. Disarms on the way out. */
view.el('screenBtn').addEventListener('click', () => setScreen('list'))

/**
 * The list screen's one primary control: go and mark — AND THE WAY A NEW SESSION STARTS.
 *
 * Marking a second time used to land on the existing list rather than a clean one. A sent
 * draft is spent (§7), so the page is asked to renew FIRST: over a sent session it opens a
 * fresh draft through the same path the next mark would have taken — same minting, same
 * idempotency consequences — and the marking screen arrives clean instead of showing the sent
 * build's frozen list. An UNSENT draft is left exactly as it is (renewDraft never discards
 * work in progress), so the button still continues an in-progress session — which is why
 * viewing ends HERE, not only in sync(): an unmoved draft is no signal. The paint lands
 * before the screen change so the first frame of the work screen is already the right list.
 */
view.el('markBtn').addEventListener('click', () => {
  void (async () => {
    sessions.view('')
    await paintDraft(await renewDraft())
    goWork()
  })()
})

/**
 * A row on the list screen OPENS THE SESSION — three rounds to get here.
 *
 * Round one: only the ↗ buttons navigated, since a tab opening from a press the designer
 * did not think was a press is a surprise. Round two ("if list is built.. i can not open
 * and see inside"): the rest of a sent row toggled the ledger in place. Round three ("on
 * click of row .. i should go inside .. and see exactly what we see after clicking build"):
 * the row shows the session on the marking screen — `sessions.view` — with its marks, its
 * status and the footer's way to the build, and no tab opens anywhere. The draft row was
 * always that press; viewing it is what ends viewing. `sessions.click` still claims the real
 * controls first (the name, the ↗ buttons, the disclosure line), so they keep winning.
 */
view.el('sessions').addEventListener('click', (event) => {
  const target = event.target as Element
  if (sessions.click(target)) return
  const row = target.closest('.item.ses')
  if (row === null) return
  const session = sessions.byId(row.getAttribute('data-session') ?? '')
  if (session !== null) { sessions.view(session.id); goWork() }
})

view.el('authBtn').addEventListener('click', () => {
  void auth.toggle()
})

/**
 * The footer's second control, which is TWO controls in one slot (§2.3).
 *
 * Which one it is comes from the session, not from a flag held here: a panel reopened on a
 * tab whose build was sent an hour ago must come back showing `See the build ↗`, and the
 * only thing that survives that is the stored session.
 */
view.el('resetBtn').addEventListener('click', () => {
  const current = sessions.current()
  if (current !== null && current.sent_at !== '') {
    const url = current.pr_url || linkFor(panelServer().appBase, current)
    if (url === null || url === '') {
      view.status('Varic is still starting this build — the link opens as soon as it has.')
      return
    }
    void chrome.tabs.create({ url })
    return
  }
  void (async () => {
    const after = await clearDraft()
    void paintDraft(after, true)
    if (after.problem === '') view.status('Cleared. Nothing will be sent.')
  })()
})

// Every control that acts on the SITE — both pickers and the two ways back from `moved`.
// Split into siteActs.ts at the domain seam, the same move buildPress.ts made; that file
// documents the chain's order and why one handler serves four hosts.
wireSiteActs({
  branchPick,
  projectPick,
  site,
  view,
  clearMarks: async () => {
    const after = await clearDraft()
    void paintDraft(after, true)
    if (after.problem === '') view.status('Cleared. Nothing will be sent.')
  },
})

// The Build press, whole, lives in buildPress.ts — split at the domain seam when this file
// hit the 500-line ceiling. Same flow, same order, behind the deps it always touched.
wireBuildPress(view.el('build') as HTMLButtonElement, {
  view,
  auth,
  site,
  sessions,
  devMode,
  paintDraft: (draft) => paintDraft(draft).then(() => undefined),
  refreshList,
})

/**
 * The page announces every time the draft moves (`DraftBroadcast`). A panel that only read
 * the list when it was opened would show a stale list for as long as the designer keeps
 * working, which with a docked panel is the entire session.
 */
chrome.runtime.onMessage.addListener((message, sender) => {
  if ((message as { kind?: string })?.kind === 'draft-changed') void refreshList()
  void followPage(message, sender.tab?.id, () => armed, setArmed) // Esc or the dock, on the page
  return false
})

/**
 * WHO WE ARE IS RE-READ WITH THE PAGE, not only at boot. `refresh` had three callers — boot,
 * sign-out, sign-in — and the identity change that goes through none of them is
 * `token-granted`: the connect page mints on every visit and the worker overwrites the stored
 * account outright. Side panels are per window, so a panel open in another window ran on
 * across that swap, painting the old account's project name under the new bearer token (R208:
 * "a name never outlives the question it answered") and feeding a stale account into
 * `siteAction.keyFor` and `branchAction.identityOf`, both of which key on it to catch exactly
 * this. Quiet: a re-read answers nothing the designer pressed. It still ends in refreshList().
 */
function reread(): void {
  void auth.refresh(true)
}

// Switching tabs changes which draft the panel is looking at, and the panel is not told.
window.addEventListener('focus', reread)

// The same event, from the browser rather than from the window: `onActivated` carries a tab
// id and nothing else, so unlike `onUpdated` it needs no permission to be useful. Navigation
// WITHIN a tab is reported by the content script instead, which knows its own origin — see
// the announce-on-arrival in contentScript.ts.
chrome.tabs.onActivated.addListener(reread)

/**
 * Tell the worker which tab this panel is driving, and let it notice when we go away.
 *
 * The port is never read from — its whole job is to be disconnected. Chrome does that when
 * this document closes, which is the only signal that the designer has put the tool away.
 */
void (async () => {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
    if (tab?.id !== undefined) chrome.runtime.connect({ name: `varic-panel:${tab.id}` })
  } catch {
    // No port means the overlay is not disarmed on close. Worth logging nowhere and
    // failing quietly: it degrades to the old behaviour rather than breaking the panel.
  }
})()

// NO BASELINE IS TAKEN HERE. This used to end in `devCard.startOnce()`, freezing the
// customer's page for 107.6ms — 782.6ms at 6x CPU — on every panel open, for a feature most
// sessions never use. Only the DevTools button takes one now.
// `.catch` is not decoration: `refresh` no longer rejects, but `openOnSessions` can.
void auth.refresh().then(openOnSessions).catch(() => undefined)
