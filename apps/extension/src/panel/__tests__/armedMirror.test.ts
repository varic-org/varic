import { describe, expect, it } from 'vitest'
import { ARMED_KIND, DISARMED_STATUS, armedStatus, reportedMode } from '../armedMirror'
import { MODE_HINT } from '../panelShell'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * THE MODE ROW FOLLOWS THE PAGE. A mode can end on the page itself — Esc down the ladder, the
 * dock's ✕, the dock's own buttons — and the panel was never told: its button stayed pressed
 * over a disarmed page, and the next press, meant to re-arm, was read as "disarm" and did
 * nothing a designer could see. A tester needed a second press fourteen times in one run.
 */
const TAB = 7
const said = (mode: unknown): unknown => ({ kind: ARMED_KIND, mode })

describe('what the page reports', () => {
  it('a page-side disarm unpresses the row', () => {
    expect(reportedMode(said(null), TAB, TAB, 'pick')).toBeNull()
  })

  it('a dock-side switch moves the pressed button', () => {
    expect(reportedMode(said('region'), TAB, TAB, 'pick')).toBe('region')
  })

  it('an arm the panel did not make lights the button', () => {
    expect(reportedMode(said('pick'), TAB, TAB, null)).toBe('pick')
  })

  it('says nothing when the row already agrees — the echo of the panel`s own press', () => {
    expect(reportedMode(said('pick'), TAB, TAB, 'pick')).toBeUndefined()
    expect(reportedMode(said(null), TAB, TAB, null)).toBeUndefined()
  })

  it('ignores a page that is not the tab this panel is looking at', () => {
    expect(reportedMode(said(null), 99, TAB, 'pick')).toBeUndefined()
    expect(reportedMode(said(null), undefined, TAB, 'pick')).toBeUndefined()
    expect(reportedMode(said(null), TAB, null, 'pick')).toBeUndefined()
  })

  it('never lights a button for a mode this build cannot arm', () => {
    for (const stale of ['measure', 'draw', 'devtools_capture', 3, undefined]) {
      expect(reportedMode(said(stale), TAB, TAB, null)).toBeUndefined()
    }
  })

  it('ignores every other message', () => {
    expect(reportedMode({ kind: 'draft-changed' }, TAB, TAB, 'pick')).toBeUndefined()
    expect(reportedMode(null, TAB, TAB, 'pick')).toBeUndefined()
  })
})

describe('the status line follows too', () => {
  it('says what to do with the mode, or that the marks are kept', () => {
    expect(armedStatus('pick')).toBe(MODE_HINT.pick)
    expect(armedStatus('region')).toBe(MODE_HINT.region)
    expect(armedStatus(null)).toBe(DISARMED_STATUS)
  })
})

describe('the wiring', () => {
  const src = (...parts: string[]): string =>
    readFileSync(join(dirname(dirname(dirname(fileURLToPath(import.meta.url)))), ...parts), 'utf8')

  it('the page announces every change of armed mode, from the one place it changes', () => {
    const controller = src('overlay', 'captureController.ts')
    expect(controller).toContain('init.onArmed?.(mode)')
    expect(controller).toContain('init.onArmed?.(null)')
    expect(src('content', 'contentScript.ts')).toContain("{ kind: 'overlay-armed', mode }")
  })

  it('the panel listens, and moves the row through the same function a press does', () => {
    const panel = src('panel', 'panel.ts')
    expect(panel).toContain('void followPage(message, sender.tab?.id, () => armed, setArmed)')
    expect(panel.match(/view\.modes\(armed, true\)/g)?.length).toBeGreaterThanOrEqual(1)
  })

  it('an arm the page cannot honour is refused, and the panel lights nothing', () => {
    const content = src('content', 'contentScript.ts')
    const handler = content.slice(content.indexOf("msg?.kind === 'overlay-mode'"), content.indexOf("msg?.kind === 'overlay-close'"))
    expect(handler.indexOf('!isMode(msg.mode)')).toBeGreaterThan(-1)
    expect(handler.indexOf('ok: false')).toBeLessThan(handler.indexOf('overlay.arm(msg.mode)'))
    const action = src('panel', 'tabAction.ts')
    expect(action).toContain('?.ok === false) return NOT_ARMED')
  })
})
