import { beforeEach, describe, expect, it } from 'vitest'
import { MiniElement } from '../miniDom'
import { createSessions, footerFor } from '../sessionController'
import type { SessionsController } from '../sessionController'
import type { BuildStatusResult, DraftSession } from '../../types/messages'
import type { PanelSession } from '../sessions'

/**
 * The session list's CLICK WIRING, driven end to end: real markup out of the renderers,
 * the real controller, and a repaint wired EXACTLY the way panel.ts wires it — including
 * the rename guard (`if (!editing()) draw()`). That guard is the whole point: renaming
 * from the listing page did nothing, because the controller's own "open the input"
 * repaint was swallowed by it, and no test that stubbed the repaint honestly could see
 * that. The miniDom (see miniDom.ts) exists so this seam is executable under Node.
 */

type Asked = { kind: string; build_id: string }

let stored: Record<string, unknown>
let saved: unknown[][]
let asked: Asked[]
let opened: string[]
let answers: BuildStatusResult[]

beforeEach(() => {
  stored = {}
  saved = []
  asked = []
  opened = []
  answers = []
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    storage: {
      session: {
        get: async () => stored,
        set: async (kv: Record<string, unknown[]>) => {
          for (const value of Object.values(kv)) saved.push(value)
        },
      },
    },
    runtime: {
      sendMessage: async (message: Asked) => {
        asked.push(message)
        return answers.shift() ?? { ok: false, error: 'unqueued', detail: 'no answer queued' }
      },
    },
    tabs: { create: (opts: { url: string }) => opened.push(opts.url) },
  }
})

const row = (over: Partial<PanelSession> = {}): PanelSession => ({
  id: 'bld_1',
  name: 'Pricing — Test Co',
  named: false,
  created_at: '2026-08-24T10:00:00.000Z',
  sent_at: '',
  marks: 2,
  pages: ['/'],
  status: '',
  failure_reason: '',
  ...over,
})

/** A COMPLETED row: done, delivered, settled — openable even so. */
const built = (over: Partial<PanelSession> = {}): PanelSession =>
  row({
    sent_at: '2026-08-24T10:05:00.000Z',
    status: 'done',
    project_id: 7,
    run_id: 41,
    changed: 1,
    pr_url: 'https://github.com/x/pull/9',
    ...over,
  })

const LEDGER = [
  { key: 'm1', mode: 'pick', label: 'the title', outcome: 'placed', reason: '', commit: 'abc1234' },
  { key: 'm2', mode: 'draw', label: 'wider card', outcome: 'could_not_place', reason: 'two candidates', commit: '' },
]

interface Wired {
  ctrl: SessionsController
  list: MiniElement
  /** panel.ts's own repaint, guard included — what every async callback calls. */
  repaint(): void
  click(el: MiniElement): boolean
  flush(): Promise<void>
}

/** The list screen: rows in storage, the controller synced to tab 1, `#sessions` painted. */
async function wire(rows: PanelSession[]): Promise<Wired> {
  stored = { varic_sessions_1: rows }
  const list = new MiniElement('div', { class: 'listwrap', id: 'sessions' })
  let ctrl: SessionsController | null = null
  const draw = () => list.setHtml(ctrl?.all().html ?? '')
  // VERBATIM panel.ts: a repaint never draws over an open rename input.
  const repaint = () => {
    if (!(ctrl?.editing() ?? false)) draw()
  }
  ctrl = createSessions(repaint)
  ctrl.wireRename(list as unknown as HTMLElement)
  await ctrl.sync(null, 0, '', 1)
  draw()
  return {
    ctrl,
    list,
    repaint,
    click: (el) => ctrl.click(el as unknown as Element),
    flush: () => new Promise((resolve) => setTimeout(resolve, 0)),
  }
}

const must = (el: MiniElement | null): MiniElement => {
  expect(el).not.toBeNull()
  return el as MiniElement
}

describe('renaming from the list screen — it did nothing at all', () => {
  it('opens the input when the name is pressed — the guarded repaint must still paint it', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    expect(w.click(must(w.list.querySelector('button[data-rename]')))).toBe(true)
    // THE REPRODUCED BUG: click set `renaming` and then called panel's repaint, whose
    // editing() guard was already true — so the input was never rendered and the focus
    // below no-opped into nothing. The press did nothing a designer could see.
    const input = must(w.list.querySelector('input[data-rename-input]'))
    expect(input.focused).toBe(true)
    expect(input.selected).toBe(true)
  })

  it('renames a COMPLETED row, locally — no server call', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    w.click(must(w.list.querySelector('button[data-rename]')))
    const input = must(w.list.querySelector('input[data-rename-input]'))
    input.value = 'Hero polish'
    w.list.fire('keydown', input, 'Enter')
    await w.flush()
    expect(w.list.allText()).toContain('Hero polish')
    expect(must(w.list.querySelector('button[data-rename]')).attrs['data-rename']).toBe('bld_1')
    // Renaming stays in the client session store: persisted, never messaged anywhere.
    expect(asked).toEqual([])
    expect(saved.length).toBeGreaterThan(0)
  })

  it('renames a live draft row the same way', async () => {
    const w = await wire([row()])
    w.click(must(w.list.querySelector('button[data-rename]')))
    const input = must(w.list.querySelector('input[data-rename-input]'))
    input.value = 'Before lunch'
    w.list.fire('focusout', input)
    await w.flush()
    expect(w.list.allText()).toContain('Before lunch')
  })

  it('still suppresses the 5s repaint while the input is open — the guard the fix must keep', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    w.click(must(w.list.querySelector('button[data-rename]')))
    const input = must(w.list.querySelector('input[data-rename-input]'))
    input.value = 'half-typ'
    // A poll/site/branch callback lands mid-typing: panel's guarded repaint must not
    // replace the list and take the input with it.
    w.repaint()
    expect(w.list.querySelector('input[data-rename-input]')).toBe(input)
    // Escape closes the edit and keeps the old name.
    w.list.fire('keydown', input, 'Escape')
    await w.flush()
    expect(w.list.allText()).toContain('Pricing — Test Co')
  })
})

/**
 * THE SENT ROW, three rounds in. Round one: only the ↗ buttons navigated. Round two ("if
 * list is built.. i can not open and see inside"): the whole row toggled the ledger in
 * place. Round three ("on click of row .. i should go inside"): the row OPENS the session
 * on the marking screen — panel.ts does that, so the controller must NOT claim the row;
 * the disclosure line is the in-place toggle again.
 */
describe('the sent row on the list screen', () => {
  it('is NOT claimed — it falls through to panel.ts, which opens the session', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    expect(w.click(must(w.list.querySelector('.t2')))).toBe(false)
    expect(w.click(must(w.list.querySelector('.item.ses')))).toBe(false)
    expect(must(w.list.querySelector('button[data-ledger]')).attrs['aria-expanded']).toBe('false')
  })

  it('the disclosure line still toggles the ledger open and closed in place', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    expect(w.click(must(w.list.querySelector('button[data-ledger]')))).toBe(true)
    expect(must(w.list.querySelector('button[data-ledger]')).attrs['aria-expanded']).toBe('true')
    expect(w.list.allText()).toContain('two candidates')
    expect(w.click(must(w.list.querySelector('button[data-ledger]')))).toBe(true)
    expect(must(w.list.querySelector('button[data-ledger]')).attrs['aria-expanded']).toBe('false')
  })

  it('keeps the disclosure button, so the toggle stays keyboard-operable', async () => {
    const w = await wire([built({ ledger: LEDGER }), built({ id: 'bld_2', pr_url: '' })])
    // One per sent row — with a ledger and without one (the on-demand case).
    expect(w.list.querySelectorAll('button[data-ledger]').length).toBe(2)
  })

  it('the rename press and the PR press are claimed, and open no ledger', async () => {
    const w = await wire([built({ ledger: LEDGER })])
    expect(w.click(must(w.list.querySelector('button[data-rename]')))).toBe(true)
    expect(w.list.querySelector('input[data-rename-input]')).not.toBeNull()
    expect(must(w.list.querySelector('button[data-ledger]')).attrs['aria-expanded']).toBe('false')
    const w2 = await wire([built({ ledger: LEDGER })])
    expect(w2.click(must(w2.list.querySelector('button[data-open]')))).toBe(true)
    expect(opened).toEqual(['https://github.com/x/pull/9'])
    expect(must(w2.list.querySelector('button[data-ledger]')).attrs['aria-expanded']).toBe('false')
  })

  it('does not claim a draft row either — the list screen navigates it to the work screen', async () => {
    const w = await wire([row()])
    expect(w.click(must(w.list.querySelector('.t2')))).toBe(false)
    expect(w.click(must(w.list.querySelector('.item.ses')))).toBe(false)
  })
})

const draft = (over: Partial<DraftSession> = {}): DraftSession => ({
  build_id: 'bld_1',
  title: 'Pricing — Test Co',
  created_at: '2026-08-24T10:00:00.000Z',
  sent_at: '',
  pages: ['/'],
  ...over,
})

/**
 * VIEWING A PAST SESSION — round three: clicking a row goes inside it and shows exactly what
 * is shown after a Build. The list row hands
 * the controller an id; from then on `current()` is that session — so the marking screen's
 * "This session" row, the footer and the Build button all follow it — until the live draft
 * moves or the designer goes back to it.
 */
describe('viewing a sent session from the list', () => {
  const both = () => [row(), built({ id: 'bld_2', ledger: LEDGER })]

  it('view(id) makes current() that session, and chunk() draws it with its ledger OPEN', async () => {
    const w = await wire(both())
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    expect(w.ctrl.viewing()).toBe(false)
    expect(w.ctrl.current()?.id).toBe('bld_1')
    expect(w.ctrl.chunk()).not.toContain('two candidates')
    w.ctrl.view('bld_2')
    expect(w.ctrl.viewing()).toBe(true)
    expect(w.ctrl.current()?.id).toBe('bld_2')
    const chunk = w.ctrl.chunk()
    expect(chunk).toContain('This session')
    expect(chunk).toContain('data-session="bld_2"')
    expect(chunk).toContain('aria-expanded="true"')
    expect(chunk).toContain('two candidates')
  })

  it('opening the live draft from the list ends it', async () => {
    const w = await wire(both())
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    w.ctrl.view('bld_2')
    w.ctrl.view('bld_1')
    expect(w.ctrl.viewing()).toBe(false)
    expect(w.ctrl.current()?.id).toBe('bld_1')
  })

  it('a sync carrying a different draft id ends it — Mark up this page renewed the draft', async () => {
    const w = await wire(both())
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    w.ctrl.view('bld_2')
    await w.ctrl.sync(draft({ build_id: 'bld_3' }), 0, 'test.co/', 1)
    expect(w.ctrl.viewing()).toBe(false)
    expect(w.ctrl.current()?.id).toBe('bld_3')
  })

  it('a sync carrying more marks ends it — the designer is marking again', async () => {
    const w = await wire(both())
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    w.ctrl.view('bld_2')
    await w.ctrl.sync(draft(), 3, 'test.co/', 1)
    expect(w.ctrl.viewing()).toBe(false)
    expect(w.ctrl.current()?.id).toBe('bld_1')
  })

  it('a sync with the same draft, unmoved, keeps it — a focus refresh is not a change', async () => {
    const w = await wire(both())
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    w.ctrl.view('bld_2')
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    expect(w.ctrl.viewing()).toBe(true)
    expect(w.ctrl.current()?.id).toBe('bld_2')
  })

  it('the footer of a viewed LOCAL session is See the build, keyed twin', async () => {
    const w = await wire([row(), built({ id: 'bld_2', local: true, pr_url: '', ledger: LEDGER })])
    await w.ctrl.sync(draft(), 2, 'test.co/', 1)
    w.ctrl.view('bld_2')
    expect(footerFor(w.ctrl.current(), true, 0)).toEqual({
      kind: 'see-build',
      url: expect.stringContaining('/open?twin=7&tab=workflows&run=41'),
    })
  })
})

describe('the ledger fetched on demand (a built row whose poll never carried one)', () => {
  it('expanding fetches ONCE, folds the marks in, and renders them', async () => {
    answers = [
      {
        ok: true,
        build_id: 'bld_1',
        status: 'done',
        failure_reason: '',
        changed: 1,
        pr_url: 'https://github.com/x/pull/9',
        marks: LEDGER,
      },
    ]
    const w = await wire([built()])
    expect(w.click(must(w.list.querySelector('button[data-ledger]')))).toBe(true)
    // In flight: a quiet line, and exactly one build-status ask — the poll's own message.
    expect(w.list.allText()).toContain('Loading mark outcomes')
    expect(asked).toEqual([{ kind: 'build-status', build_id: 'bld_1' }])
    await w.flush()
    expect(w.list.allText()).toContain('1 of 2 changed')
    expect(w.list.allText()).toContain('two candidates')
    // Close and reopen: the ledger is held now, nothing is asked again.
    w.click(must(w.list.querySelector('button[data-ledger]')))
    w.click(must(w.list.querySelector('button[data-ledger]')))
    expect(asked.length).toBe(1)
  })

  it('says it could not load, and the failure line is itself the retry', async () => {
    answers = [{ ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }]
    const w = await wire([built()])
    w.click(must(w.list.querySelector('button[data-ledger]')))
    await w.flush()
    expect(w.list.allText()).toContain('Could not load')
    answers = [
      { ok: true, build_id: 'bld_1', status: 'done', failure_reason: '', changed: 1,
        pr_url: 'https://github.com/x/pull/9', marks: LEDGER },
    ]
    expect(w.click(must(w.list.querySelector('button[data-ledger-retry]')))).toBe(true)
    await w.flush()
    expect(w.list.allText()).toContain('1 of 2 changed')
    expect(asked.length).toBe(2)
  })

  it('closing a failed row forgets the failure, so the next open retries too', async () => {
    answers = [{ ok: false, error: 'network_unreachable', detail: 'Could not reach Varic.' }]
    const w = await wire([built()])
    w.click(must(w.list.querySelector('button[data-ledger]')))
    await w.flush()
    w.click(must(w.list.querySelector('button[data-ledger]')))
    answers = [
      { ok: true, build_id: 'bld_1', status: 'done', failure_reason: '', changed: 1,
        pr_url: 'https://github.com/x/pull/9', marks: LEDGER },
    ]
    w.click(must(w.list.querySelector('button[data-ledger]')))
    await w.flush()
    expect(w.list.allText()).toContain('1 of 2 changed')
  })

  it('an answer with no ledger field says the build predates per-mark outcomes — once', async () => {
    answers = [
      { ok: true, build_id: 'bld_1', status: 'done', failure_reason: '', changed: 1,
        pr_url: 'https://github.com/x/pull/9' },
    ]
    const w = await wire([built()])
    w.click(must(w.list.querySelector('button[data-ledger]')))
    await w.flush()
    expect(w.list.allText()).toContain('predates per-mark outcomes')
    // An older backend cannot grow a ledger by being asked again: close, reopen, no ask.
    w.click(must(w.list.querySelector('button[data-ledger]')))
    w.click(must(w.list.querySelector('button[data-ledger]')))
    expect(asked.length).toBe(1)
    expect(w.list.allText()).toContain('predates per-mark outcomes')
  })
})

/**
 * THE FOOTER AND THE LOCAL PLANE. A sent LOCAL build gets the same go-button as a cloud
 * one, keyed `twin` — the web hand-off fires `varic://` at the desktop app, so the door is
 * right on either plane. (It used to be a static caption, from the days the web app was
 * the wrong door.) The pull request still outranks everything: it is what Build was
 * pressed for.
 */
describe('footerFor on the local plane', () => {
  const base: PanelSession = {
    id: 'bld_1', name: 'Pricing', named: false, created_at: 'x', sent_at: 'y',
    marks: 1, pages: ['/'], status: 'done', failure_reason: '', project_id: 1,
  }

  it('a sent local session gets the go-button, keyed twin', () => {
    expect(footerFor({ ...base, local: true }, true, 0)).toEqual({
      kind: 'see-build', url: expect.stringContaining('/open?twin=1&tab=workflows'),
    })
  })

  it('the pull request still outranks the build link', () => {
    expect(footerFor({ ...base, local: true, pr_url: 'u' }, true, 0)).toEqual({
      kind: 'see-pr', url: 'u',
    })
  })

  it('a cloud session keeps the go-button', () => {
    expect(footerFor(base, true, 0)).toEqual({
      kind: 'see-build', url: expect.stringContaining('project_id=1'),
    })
  })
})
