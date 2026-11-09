import { CANCEL_ACT, CONFIRM_ACT, CREATE_ACT, RELEASE_ACT, projectInAct } from './projectNotice'
import {
  connectedLine,
  connectedUnconfirmedLine,
  connectingLine,
} from './projectNotice'
import type { AttachState, ProjectList, ProjectPick, ProjectRow } from './projectNotice'
import type { AttachOriginResult, ProjectsResult } from '../types/messagesProjects'
import type { ContentToWorker } from '../types/messages'
import type { SiteState } from './siteNotice'

/**
 * The project picker's state machine — which project this SITE gets connected to.
 *
 * Shaped like branchAction.ts and siteAction.ts: it touches `chrome` and nothing else, so a
 * Node test can drive the whole thing. What it deliberately does not hold is the ANSWER —
 * whether the site is connected is the server's to say, and `deps.recheck()` is how it is
 * asked. A panel that wrote "connected" from its own optimism would be R205 all over again:
 * a name nobody checked.
 *
 * NO DEBOUNCE, NO SERVER SEARCH, NO GENERATION COUNTER FOR THE FILTER. branchAction.ts needs
 * all three because a repo has thousands of branches and the picker loads 300; an account has
 * tens of projects and the loaded list IS the answer, so the filter is local and complete.
 * The one generation counter here belongs to the LIST LOAD, which a tab switch can still
 * supersede.
 *
 * KEYED ON THE ORIGIN ALONE — deliberately no `identityOf`. branchAction.ts folds the account
 * into its key because its list can outlive an account swap; this one structurally cannot. An
 * account change flips siteAction's own key, which sets `base = { kind: 'checking' }`, and a
 * sign-out sets `signed-out` — neither is `unconnected`, so `at()` below shuts the sheet and
 * drops everything with it. A second key would be a second thing to keep in step with that.
 */
export interface ProjectPicker {
  /**
   * Point at the tab in front of the panel and hand back what the sheet should draw.
   *
   * Called from `draw()`, so it must be cheap and must not repaint by itself.
   */
  at(state: SiteState): ProjectPick
  /** A control in the sheet or the header. The line to show, or `null` when not ours. */
  act(kind: string): Promise<string | null>
}

export interface ProjectPickerDeps {
  /** Ask the server again whether this site resolves. `siteAction.recheck`. */
  recheck(): Promise<SiteState>
  /** The status line, for the half of a message that must survive the sheet closing. */
  status(line: string, tone?: 'bad'): void
  /** Open the web app. Returns the line to show. `siteAction` owns the url and the clipboard. */
  leave(kind: typeof CREATE_ACT | typeof RELEASE_ACT): Promise<string>
}

const CLOSED: ProjectList = { kind: 'closed' }
const IDLE: AttachState = { kind: 'idle' }

function settle(reply: ProjectsResult | undefined): ProjectList {
  if (reply?.ok === true) return { kind: 'ready', projects: reply.projects }
  // NEVER AN EMPTY `ready`. A non-200, a dead network, a worker that was asleep: none of them
  // is the account telling us it has no projects, and rendering them as one would send a
  // designer who has twelve off to create a thirteenth.
  return { kind: 'failed', detail: reply?.detail || 'Varic could not be reached.' }
}

export function createProjectPicker(
  repaint: () => void,
  deps: ProjectPickerDeps,
): ProjectPicker {
  let open = false
  let origin = ''
  /** The origin the cached list and the open sheet belong to. */
  let key = ''
  let list: ProjectList | null = null
  let attach: AttachState = IDLE
  let filter = ''
  /** What the confirm's input holds — the origin, or the pattern it was edited into. */
  let confirmOrigin = ''
  /** WHICH LOAD IS THE LIVE ONE, so a superseded reply cannot fill this origin's sheet. */
  let gen = 0
  /** The project a `sending` is for, so a late reply can tell whether it is still wanted. */
  let sendGen = 0

  function shut(): void {
    open = false
    filter = ''
    attach = IDLE
  }

  function showing(): ProjectList {
    if (!open) return CLOSED
    return list ?? { kind: 'loading' }
  }

  async function load(want: string): Promise<void> {
    const mine = ++gen
    let reply: ProjectsResult | undefined
    try {
      reply = await chrome.runtime.sendMessage<ContentToWorker, ProjectsResult>({
        kind: 'projects',
      })
    } catch {
      reply = undefined
    }
    // A SUPERSEDED REPLY CHANGES NOTHING. Two loads can be in flight across a fast tab
    // switch, and the slower is not the older — ordering by arrival is how a sheet ends up
    // holding the list it was told to drop.
    if (mine !== gen || want !== key) return
    list = settle(reply)
    repaint()
  }

  /**
   * Put the confirm step up for `project`. Nothing is sent, and nothing is written down
   * anywhere but this module's own state.
   *
   * IT RETURNS '' RATHER THAN A STATUS LINE. The question is in the dropdown, where the
   * answer has to be given; repeating it on `#status` would put the same sentence on screen
   * twice and leave the copy behind after the dropdown closes.
   */
  function ask(project: ProjectRow): string {
    attach = { kind: 'confirming', project }
    // THE EXACT ORIGIN IS THE DEFAULT. Widening to a wildcard is an edit the designer makes
    // on purpose; nothing here guesses a pattern for them.
    confirmOrigin = origin
    repaint()
    return ''
  }

  function onConfirmOrigin(text: string): void {
    // NO REPAINT. The modal is written once per opening and never redrawn (projectSheet
    // returns early in modal mode), so the input IS the display — repainting here would be
    // the one thing that could take the caret away mid-edit.
    confirmOrigin = text
  }

  /**
   * Attach the origin to a project, and then ASK THE SERVER whether it took.
   *
   * THE SHEET CLOSES ON 201 AND NOT BEFORE. A press that leaves the list open over a card
   * that now says something else reads as a press that did not land — the same reasoning
   * `branchAction.choose` gives for shutting first. The difference is that this one is a
   * write that can be refused, so it shuts only once the server has accepted it.
   *
   * A REPLY THAT LANDS AFTER THE SHEET WAS CLOSED STILL RETURNS ITS LINE. Escape mid-request
   * is allowed and the request is not cancelled; without the returned line reaching `#status`
   * that would be a silent failure.
   */
  async function send(
    projectId: number,
    host: string,
    name: string,
    /** The pattern to claim — the confirm's input, which may be a wildcard. */
    wanted: string,
  ): Promise<string> {
    const mine = ++sendGen
    const forKey = key
    attach = { kind: 'sending', projectId }
    repaint()
    deps.status(connectingLine(host, name))
    let reply: AttachOriginResult | undefined
    try {
      reply = await chrome.runtime.sendMessage<ContentToWorker, AttachOriginResult>({
        kind: 'attach-origin',
        project_id: projectId,
        origin: wanted,
      })
    } catch {
      reply = undefined
    }
    const current = mine === sendGen && forKey === key
    if (reply?.ok === true) {
      if (current) {
        shut()
        repaint()
      }
      // THE SERVER IS AUTHORITATIVE, so the panel asks rather than asserting. `unconnected` is
      // deliberately uncached (siteAction.remember), so this re-ask actually goes out.
      const now = await deps.recheck()
      return now.kind === 'connected'
        ? connectedLine(host, name)
        : connectedUnconfirmedLine(host, name)
    }
    const detail = reply?.detail || 'Varic could not be reached.'
    if (current) {
      attach =
        reply?.ok === false && reply.taken === true
          ? { kind: 'claimed', detail, mine: reply.mine }
          : { kind: 'failed', detail }
      repaint()
    }
    return detail
  }

  return {
    at(state) {
      // ONLY AN UNCONNECTED SITE HAS THIS QUESTION. Every other state — including signed-out
      // and the `checking` an account swap lands in — shuts the sheet and drops the list with
      // it, which is what makes a separate account key unnecessary (see the header).
      if (state.kind !== 'unconnected') {
        if (open) shut()
        key = ''
        origin = ''
        list = null
        return { list: CLOSED, attach: IDLE, origin: '', confirmOrigin, onConfirmOrigin, filter, onFilter }
      }
      if (state.origin !== key) {
        // A LIST LOADED FOR ONE ORIGIN IS NOT WRONG FOR ANOTHER — every project is still the
        // caller's. What IS wrong is an open sheet whose title names the previous site while
        // its rows post an attach for this one, so the sheet shuts and the list is re-read.
        key = state.origin
        origin = state.origin
        list = null
        shut()
        gen += 1
      }
      return { list: showing(), attach, origin, confirmOrigin, onConfirmOrigin, filter, onFilter }
    },

    async act(kind) {
      if (kind === CREATE_ACT || kind === RELEASE_ACT) {
        // NOT OURS TO OPEN. `siteAction` holds `appBase` and the clipboard best-effort, so
        // the tab is opened there and this module only decides that it should be.
        return deps.leave(kind)
      }
      // BACKING OUT SENDS NOTHING, and says nothing either — the list coming back IS the
      // feedback, and a status line about a cancelled action is noise about a non-event.
      if (kind === CANCEL_ACT) {
        if (attach.kind === 'confirming') {
          attach = IDLE
          repaint()
        }
        return ''
      }
      // THE ONLY PLACE A WRITE IS STARTED. Reachable only from `confirming`, which is
      // reachable only from a row press — so an act arriving out of order (a stale DOM, a
      // keyboard event mid-repaint) finds no project to send and does nothing.
      if (kind === CONFIRM_ACT) {
        if (attach.kind !== 'confirming') return ''
        const project = attach.project
        // WHAT THE INPUT HOLDS, not the origin we opened with. Trimmed only — the server
        // normalizes and screens it, and a client that also rewrote it would be a second
        // spelling rule beside the one the unique constraint is built on.
        const wanted = confirmOrigin.trim() || origin
        return send(project.id, hostOf(wanted), project.name, wanted)
      }
      const id = projectInAct(kind)
      if (id !== null) {
        if (!open || list?.kind !== 'ready') return ''
        const project = list.projects.find((p) => p.id === id)
        // A ROW FOR A PROJECT THE LIST NO LONGER HOLDS is a repaint that landed between the
        // press and this handler. Nothing to attach to, and nothing worth saying.
        if (project === undefined) return ''
        // A 409 KILLED EVERY ROW, and a press that got through anyway (a stale DOM, a
        // keyboard event mid-repaint) must not re-post the write the list is already dead
        // because of.
        if (attach.kind === 'claimed' || attach.kind === 'sending') return ''
        // A ROW PRESS NO LONGER WRITES ANYTHING. It asks. The send is one more deliberate
        // press away — see AttachState.confirming for why this act got a second step when
        // none of the panel's other picks have one.
        return ask(project)
      }
      if (kind !== 'connect') return null
      if (key === '') return ''
      if (open) {
        shut()
      } else {
        open = true
        attach = IDLE
        // DROPPED ON EVERY OPEN, unconditionally — the same rule branchAction.act states, and
        // it matters more here: the Create control is a button that MAKES a project, so a
        // picker that could not see one made a minute ago would be broken by its own feature.
        list = null
        void load(key)
      }
      // AND REPAINT, WHICH IS NOT OPTIONAL. Nothing else redraws on a press — panel.ts only
      // writes the status line — so without this, pressing Connect with a list already in
      // hand would toggle a boolean and put nothing on screen.
      repaint()
      return ''
    },
  }

  function onFilter(text: string): void {
    // REPAINTS SYNCHRONOUSLY, WHICH IS NOT OPTIONAL: the sheet keeps no filter state, so the
    // letter reaches the screen only once `at()` has handed it a pick carrying the new text.
    filter = text
    repaint()
  }
}

function hostOf(value: string): string {
  return value.replace(/^https?:\/\//, '')
}
