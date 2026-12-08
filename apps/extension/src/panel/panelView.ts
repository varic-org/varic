import { CLIENT_VERSION } from '../clientVersion'
import { LANE_LABEL } from '../lanes'
import { panelServer } from './panelServer'
import { hasServer } from '../server'
import { createServerSheet, serverControlHtml, serverControlLabel } from './serverSheet'
import { updateChip, updateState } from './updateNotice'
import { PANEL_CSS } from './panelStyles'
import { SHELL_HTML } from './panelShell'
import { createBranchSheet } from './branchSheet'
import { createProjectSheet } from './projectSheet'
import { destCard, whereLine } from './siteNotice'
import { devFace, devHint } from './panelShell'
import { renderChangeList } from './changeList'
import type { BranchPick } from './branchNotice'
import type { ProjectPick } from './projectNotice'
import type { ChangeRow } from '../packet/draftSummary'
import type { SiteState, WhereLine } from './siteNotice'
import type { Mode } from '../overlay/modeDock'

/**
 * The panel's DOM: mounted once, then written to by name.
 *
 * Split from panel.ts so that file is only the wiring — which handler sends which message —
 * and this one is only the drawing. Everything that BUILDS markup lives further out still
 * (changeList.ts, siteNotice.ts, panelShell.ts) where a Node test can reach it without a
 * renderer; this module is the thin layer that cannot be tested that way and therefore has
 * as little decision-making in it as possible.
 */
/**
 * What the footer's second control is right now.
 *
 * ONE SLOT, TWO CONTROLS, never both: clearing a session that has already been sent is not a
 * thing to offer — the marks left the designer's control the moment the packet landed — so
 * the clear is REPLACED by the way back to the build (EXTENSION_SESSIONS_PLAN §2.3).
 */
export type FooterAction =
  | { kind: 'clear'; enabled: boolean }
  | { kind: 'see-build'; url: string | null }
  /** A pull request exists. It outranks the run: it is what Build was pressed for. */
  | { kind: 'see-pr'; url: string }

/** What the Build button is doing. `sent` is terminal for the session it belongs to. */
export type BuildPhase = 'idle' | 'sending' | 'sent'

/** The panel's two screens: the history, and the surface you mark from. */
export type Screen = 'list' | 'work'

export interface PanelView {
  status(line: string, tone?: 'bad'): void
  modes(armed: Mode | null, enabled: boolean): void
  /** `rows` null means NO change list at all — a viewed past session, not an empty draft. */
  list(rows: ChangeRow[] | null, route: string, session?: string): void
  /** The session screen's own list — every session on this tab, newest first. */
  sessions(html: string, count: number): void
  /** Which screen is on. `list` is what the panel opens on once a tab has any history. */
  screen(which: Screen): void
  /**
   * The mode row's fifth control. Not part of `modes()` — it is not one of the armable four
   * and never participates in `nextMode()`; what it shares with them is the row and the CSS.
   * `pressed` is decided upstream (`panelShell.devPressed`): one active thing at a time, so
   * it is exactly `recording` — a recording and an armed picker can no longer coexist.
   */
  devMode(state: { recording: boolean; captures: number; busy: boolean; pressed: boolean }): void
  build(count: number, enabled: boolean, phase?: BuildPhase, label?: string): void
  footer(action: FooterAction): void
  /** Where the tab IS (the header line) and where its build GOES (the destination card). */
  site(state: SiteState, route: string, pick?: BranchPick, ppick?: ProjectPick): void
  auth(state: { signedIn: boolean; account?: string; busy?: boolean }): void
  el(id: string): HTMLElement
}

function mount(): void {
  const style = document.createElement('style')
  style.textContent = PANEL_CSS
  document.head.append(style)
  document.body.className = 'panel'
  document.body.innerHTML = SHELL_HTML
}

export function createPanelView(): PanelView {
  mount()
  const el = (id: string): HTMLElement => document.getElementById(id) as HTMLElement
  // The back control is written by two callers — the list changes its count, the screen
  // change decides whether it is on screen at all — so both go through one painter rather
  // than each half-writing the button.
  let sessionCount = 0
  let onList = true
  /** What `site()` last painted, so an unchanged repaint writes nothing. */
  let lastSite = ''
  function paintScreenButton(): void {
    const button = el('screenBtn') as HTMLButtonElement
    button.hidden = onList
    // ONE SLOT, TWO THINGS, never both: the mark identifies the panel on the screen you
    // arrive at, and becomes the way back on the screen you can leave.
    el('logo').hidden = !onList
    button.title =
      sessionCount === 0
        ? 'Everything you have sent from this tab'
        : `Everything you have sent from this tab — ${sessionCount}`
  }
  // Painted once at mount, never again — the build identity cannot change while the panel
  // is open. `v0.0.1` alone on production; `v0.0.1 · UAT` anywhere else, and the lane half
  // is what a bug report actually needs.
  const ver = el('ver')
  ver.textContent = LANE_LABEL ? `v${CLIENT_VERSION} · ${LANE_LABEL}` : `v${CLIENT_VERSION}`
  if (LANE_LABEL) ver.classList.add('lane')
  ver.title = `Extension build ${CLIENT_VERSION}${LANE_LABEL ? ` — ${LANE_LABEL} lane` : ''}`
  // WHICH SERVER, always on screen (R730), and the way to change it. Painted once: choosing
  // another server reloads the panel.
  const server = panelServer()
  const srv = el('serverBtn') as HTMLButtonElement
  srv.innerHTML = serverControlHtml(server)
  srv.title = server.label
  srv.setAttribute('aria-label', serverControlLabel(server))
  srv.classList.toggle('locked', server.locked)
  const serverSheet = createServerSheet({ server, host: el('serverSheet'), opener: () => srv, reload: () => location.reload() })
  srv.addEventListener('click', () => serverSheet.open())
  // ...and then, once, asynchronously: is this still the CURRENT build? An unpacked
  // extension never auto-updates, so without this a designer runs a superseded build
  // indefinitely with nothing anywhere saying so. Deliberately fire-and-forget and
  // deliberately silent on every failure — `updateState` returns 'unknown' for a 404, an
  // offline panel or the local lane, and 'unknown' renders nothing. A false "you are out of
  // date" would burn the credibility of the true one.
  // NOT ASKED when Chrome installed this from the Web Store (it updates it). Asked of the
  // CHOSEN server — there is no default — and a server that publishes no build for this lane
  // answers 404, which is 'unknown' and says nothing.
  const fromStore = typeof chrome.runtime.getManifest().update_url === 'string'
  if (!fromStore && hasServer(server)) void (async () => {
    const lane = (LANE_LABEL || 'production').toLowerCase()
    let published = null
    try {
      const res = await fetch(`${server.appBase}/desktop/extension-${lane}.json`, {
        cache: 'no-store',
      })
      if (res.ok) published = await res.json()
    } catch {
      /* offline, blocked, or no such manifest — stays 'unknown', says nothing */
    }
    const chip = updateChip(updateState(CLIENT_VERSION, published))
    if (!chip) return
    ver.textContent = chip.text
    ver.title = chip.title
    ver.classList.add('stale')
    ver.setAttribute('role', 'button')
    ver.setAttribute('tabindex', '0')
    const openPage = () => {
      void chrome.tabs.create({ url: `${server.appBase}/desktop/extension.html` })
    }
    ver.addEventListener('click', openPage)
    // A chip that only answers the mouse is unreachable for anyone driving the panel from
    // the keyboard, and this one is the only route to the fix.
    ver.addEventListener('keydown', (e) => {
      const key = (e as KeyboardEvent).key
      if (key === 'Enter' || key === ' ') {
        e.preventDefault()
        openPage()
      }
    })
  })()

  const status = el('status')
  const listwrap = el('listwrap')
  /**
   * WHAT THE STATUS LINE LAST SAID, so an unchanged repaint writes nothing — the same guard
   * `lastSite` gives the destination card, and needed for the same reason twice over now that
   * `#status` is `aria-live`: `draw()` runs on the 5s build poll, and rewriting identical text
   * would re-announce the capture verdict to a screen reader on every tick.
   */
  let lastStatus = ''
  /** The two halves of "is this button disabled", held apart because two callers own them. */
  let rowBusy = false
  let modesEnabled = false
  function paintRowDisabled(): void {
    for (const button of Array.from(el('modes').querySelectorAll('button'))) {
      // The DevTools control is NOT gated on sign-in — capturing is what the designer came to
      // do, and an account is only needed to open a pull request. It is gated on the row being
      // busy, because a second press during a frozen page would queue a second sweep.
      const dev = button.hasAttribute('data-dev')
      ;(button as HTMLButtonElement).disabled = rowBusy || (!dev && !modesEnabled)
    }
  }
  const buildBtn = el('build') as HTMLButtonElement
  // The branch picker's modal sheet, over the whole panel. The `change` button it hands back
  // is looked up FRESH on every close, because the card that holds it is rewritten on every
  // repaint — focus returned to a detached element goes to `<body>`, which is nowhere.
  const sheet = createBranchSheet(el('sheet'), () => document.getElementById('chBranch'))
  // The project picker's sheet, on the unconnected site. Its opener is the header's Connect
  // button, looked up fresh for the same reason: `#project` is rewritten on every repaint.
  const psheet = createProjectSheet(el('psheet'), () => document.getElementById('cxConnect'))

  return {
    el,
    status(line, tone) {
      const signature = `${tone ?? ''}|${line}`
      if (signature === lastStatus) return
      lastStatus = signature
      status.textContent = line
      if (tone === undefined) status.removeAttribute('data-tone')
      else status.setAttribute('data-tone', tone)
    },
    modes(armed, enabled) {
      // `button[data-mode]` AND NOT EVERY BUTTON IN THE ROW. The DevTools control lives here
      // too and has no `data-mode`, so the unqualified selector would compare `null === armed`
      // and light it up every time nothing was armed — the one state where it must be dark.
      // Array.from, not for-of: the tsconfig targets ES2020 with a DOM lib whose NodeList
      // is not iterable, and downlevelIteration is not on.
      for (const button of Array.from(el('modes').querySelectorAll('button[data-mode]'))) {
        button.setAttribute('aria-pressed', String(button.getAttribute('data-mode') === armed))
      }
      modesEnabled = enabled
      paintRowDisabled()
    },
    /**
     * The scrolling middle, in the order a designer reads it: the session they are in, what
     * is in it, then what they sent before. The marks keep the section label they had.
     */
    /**
     * The session screen, and the ONE control that moves between the two.
     *
     * WHY IT IS A BACK ARROW AND NOT A TAB. The panel opens on the sessions, always, so this
     * button is never "go to the list" — it is "come back from marking". A chevron reads as
     * navigation at a glance; the quiet bordered chip that was here first did not — in use
     * it was invisible enough that people did not realise the button was there at all.
     *
     * ITS LABEL AND ITS COUNT ARE GONE FROM THE HEADER. The chevron now sits in the mark's
     * own square (panelShell.ts), because the row's width belongs to the project line — a
     * designer needs to know which repository this builds into far more often than they need
     * to be told how many sessions the chevron leads to. The count survives in the title.
     *
     * It is on screen ONLY on the marking side. From the list, the way forward is the primary
     * button at the bottom of the list itself — one control per direction, each where the eye
     * already is, and neither of them a thing that appears and disappears.
     */
    sessions(html, count) {
      el('sessions').innerHTML = html
      sessionCount = count
      paintScreenButton()
    },
    screen(which) {
      const list = which === 'list'
      ;(el('listScreen') as HTMLElement).hidden = !list
      ;(el('workScreen') as HTMLElement).hidden = list
      onList = list
      paintScreenButton()
    },
    /**
     * The marking screen's middle: the session you are in, then what is in it. Everything
     * you sent before lives on the session screen — see panelShell.ts on why.
     */
    list(rows, route, session) {
      listwrap.innerHTML = (session ?? '') + (rows === null ? '' : renderChangeList(rows, route))
    },
    devMode({ recording, captures, busy, pressed }) {
      const button = el('m-dev')
      button.innerHTML = devFace(busy)
      // `pressed` arrives decided (`panelShell.devPressed` — today it is exactly `recording`,
      // because a recording and an armed picker cannot coexist). Wiring the rule here would
      // be a decision this file is not allowed to make.
      button.setAttribute('aria-pressed', String(pressed))
      button.title = devHint(recording, captures)
      // aria-busy, not a class: it is what a screen reader needs anyway, and the rule that
      // keeps the working button lit while its neighbours dim hangs off the same attribute.
      if (busy) button.setAttribute('aria-busy', 'true')
      else button.removeAttribute('aria-busy')
      rowBusy = busy
      paintRowDisabled()
    },
    /**
     * The mock's Build button counts what it is about to send. Nothing to send disables it.
     *
     * AND IT CANNOT BE FIRED TWICE. In flight it shows a spinner and says so; on acceptance
     * it says `Sent to build` and STAYS disabled, because the draft behind it is spent —
     * pressing it again would resubmit the same idempotency key and look, from the panel,
     * exactly like starting a second build. The next mark opens the next session.
     */
    build(count, enabled, phase = 'idle', label = '') {
      if (phase === 'sending') {
        buildBtn.disabled = true
        buildBtn.innerHTML = '<span class="spin"></span>Building…'
        return
      }
      if (phase === 'sent') {
        buildBtn.disabled = true
        buildBtn.textContent = 'Sent to build'
        return
      }
      buildBtn.disabled = count === 0 || !enabled
      // A LABEL FROM THE SITE OUTRANKS THE COUNT. "Connect this site" and "Sign in to build"
      // are what the press will actually do next, and a button that says `Build 3 changes`
      // and then does something else is the press a designer stops trusting.
      if (label !== '') buildBtn.textContent = label
      else buildBtn.textContent = count === 0 ? 'Build' : `Build ${count} change${count === 1 ? '' : 's'}`
    },
    /**
     * The second footer control. A `see-build` with no URL yet is shown but disabled: the run
     * id arrives on the first poll after acceptance, and a link that opened the wrong page in
     * the meantime is worse than one that is briefly not ready.
     */
    footer(action) {
      const button = el('resetBtn') as HTMLButtonElement
      button.classList.toggle('go', action.kind !== 'clear')
      if (action.kind === 'see-pr') {
        button.textContent = 'See the pull request ↗'
        button.disabled = false
        button.title = action.url
        return
      }
      if (action.kind === 'see-build') {
        button.textContent = 'See the build ↗'
        button.disabled = action.url === null
        button.title = action.url ?? 'Varic is still starting this build.'
        return
      }
      button.textContent = 'Clear all changes'
      button.disabled = !action.enabled
      button.title = 'Remove every mark on this page'
    },
    /**
     * THE TWO HALVES OF "WHERE", each in its own slot: the header says which page is in
     * front of the designer, the card says which repository its build opens a PR in.
     *
     * A DISCRIMINATED UNION RATHER THAN A STRING, so the card structurally cannot render a
     * project name in a state that does not carry one — which is exactly how the mock's
     * `fernway / web-app` survived into the shipped panel and sat there on every tab, saying
     * a project that does not exist would receive the designer's marks.
     *
     * The header line is truncated to what 352px minus the mark and the account button can
     * hold; the untruncated URL goes to `title` and `aria-label`, so a long route is never
     * only available to somebody who can read 10.5px of monospace.
     */
    site(state, route, pick, ppick) {
      const line = whereLine(state, route)
      // The card no longer holds the list — only `aria-expanded` on its `change` button moves
      // with the picker, so this signature covers the card and the SHEET is painted below,
      // unguarded, from `pick` itself.
      const html = destCard(state, pick)
      const signature = `${state.kind}|${line.html}|${line.label}|${html}`
      if (signature !== lastSite) {
        lastSite = signature
        writeCard(state, line, html)
      }
      // THE SHEET IS PAINTED EVERY TIME, outside that guard. Everything it draws is in `pick`
      // — whether it is open, the branches, which one this build uses — and the card's own
      // markup stops moving the moment the list lands, because the card says `change` and
      // nothing else. Guarding this on the card's signature would be the same defect that
      // made the second open of the old inline picker flip a boolean and draw nothing.
      sheet.paint(pick, state.kind === 'connected' ? state.branch : '')
      // THE PROJECT SHEET, PAINTED UNGUARDED TOO, and for the same reason: everything it
      // draws is in `ppick`, and the header line it opens from stops moving the moment the
      // list lands (siteNotice's unconnected branch is deliberately constant).
      psheet.paint(ppick)
    },
    /**
     * The one control that is never disabled by being signed out — it is the way IN.
     * Disabled only while a sign-in is actually in flight, so a second click cannot start a
     * second login tab on top of the first.
     */
    auth({ signedIn, account, busy }) {
      const button = el('authBtn') as HTMLButtonElement
      button.textContent = busy ? 'Signing in…' : signedIn ? (account ?? 'Signed in') : 'Sign in'
      button.disabled = busy === true
      button.setAttribute('data-in', signedIn ? '1' : '0')
      button.title = signedIn ? 'Sign out' : 'Sign in to Varic to open pull requests'
    },
  }

  /**
   * The two `aria-live` slots. Called ONLY when their markup changed: `draw()` runs on every
   * repaint, including the 5s status poll, and rewriting identical markup would re-announce
   * the whole destination to a screen reader every tick — and would take focus off a control
   * in the card while a designer was reaching for it.
   */
  function writeCard(state: SiteState, line: WhereLine, html: string): void {
    const project = el('project')
    // innerHTML, because one state puts a CONTROL on this line. Guarded by the signature
    // above and by nothing else: this is the write that would tear the Connect button out
    // from under a designer mid-press, so `line.html` must not vary with anything the
    // state does not (siteNotice's unconnected branch ignores `route` for that reason).
    project.innerHTML = line.html
    project.setAttribute('data-site', state.kind)
    project.setAttribute('aria-label', line.label)
    project.title = line.label
    const dest = el('dest')
    dest.setAttribute('data-state', state.kind)
    // EMPTY MEANS GONE, not an empty bordered box. `.branch` carries a border, padding and
    // a margin, so an unconnected site would otherwise leave a hollow frame where the card
    // used to shout.
    dest.hidden = html === ''
    dest.innerHTML = html
  }
}
