import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { DOCK_MODES, dockVisible, isMode } from '../modeDock'
import { CSS_TEXT } from '../overlayStyles'

/**
 * THE DOCK EXISTS ONLY FOR MARKING. Live testing found a DevTools recording on, no picker
 * armed, and the page still floating the mode dock, with
 * Region reading pressed. Two defects fed that frame, and this file pins the fix for the
 * second (the first — the recording and the picker coexisting at all — is exclusivity,
 * pinned in panelShell/devtoolsMode/devtoolsControl tests):
 *
 * The dock used to survive a disarm as a dimmed "puck", so its VISIBILITY rode the overlay
 * host's EXISTENCE — and the host is shared chrome that toasts and capture reports mount
 * too. Any page that had ever armed a mode kept a floating dock through states that have
 * nothing to do with marking. The rule now: the dock is on screen IFF a picker mode is
 * armed on that page. Chrome mounting never brings it; setMode(null) tears it down even
 * while capture chrome stays; stopping a recording touches it not at all.
 *
 * `dockVisible` is the pure rule; the render/source assertions are the wiring seam, in the
 * same style as contentScript.test.ts — modeDock's render needs a real DOM this node-env
 * suite does not have.
 */
const HERE = dirname(dirname(fileURLToPath(import.meta.url)))
const dockSource = readFileSync(join(HERE, 'modeDock.ts'), 'utf8')
const controllerSource = readFileSync(join(HERE, 'captureController.ts'), 'utf8')

describe('the visibility rule', () => {
  it('is armed IFF visible — no mode, no dock', () => {
    expect(dockVisible(null)).toBe(false)
    for (const mode of DOCK_MODES) {
      expect(dockVisible(mode)).toBe(true)
    }
  })

  it('is what render actually hangs the hidden attribute on', () => {
    expect(dockSource).toContain('node.hidden = !dockVisible(armed)')
  })

  it('has the CSS rule that makes hidden real over display:flex', () => {
    // .dock sets display:flex, an author rule, so the UA's [hidden]{display:none} loses
    // to it without this — the dock would stay painted while claiming to be hidden.
    expect(CSS_TEXT).toContain('.dock[hidden] { display: none; }')
  })

  it('took the puck state with it — hidden, never dimmed', () => {
    // The puck was the old rule ("the dock never disappears while armed-capable") made
    // flesh; a class that survives in the stylesheet is how it quietly comes back.
    expect(dockSource).not.toContain('dock--puck')
    expect(CSS_TEXT).not.toContain('dock--puck')
  })
})

describe('what the dock offers', () => {
  it('is Pick and Region — and nothing else', () => {
    // Draw was removed on 2026-10-13, and Measure merged into Pick: a Shift-click measures.
    expect(DOCK_MODES).toEqual(['pick', 'region'])
  })

  it('knows a mode it can arm from one it cannot', () => {
    for (const mode of DOCK_MODES) expect(isMode(mode)).toBe(true)
    // What a sender older than this build can still put in an arm message.
    for (const stale of ['measure', 'draw', 'devtools_capture', '', null, undefined, 3]) {
      expect(isMode(stale)).toBe(false)
    }
  })

  it('a measurement is still a thing the overlay SUBMITS, though no longer a thing it arms', () => {
    // The wire did not change: Shift-click in Pick ends in `mode: 'measure'`, exactly as the
    // Measure mode's second click did.
    const context = readFileSync(join(HERE, 'modeContext.ts'), 'utf8')
    expect(context).toContain("| { mode: 'measure'; measure: MeasureSubmission }")
    expect(readFileSync(join(HERE, 'pickMeasure.ts'), 'utf8')).toContain("mode: 'measure',")
    expect(controllerSource).not.toContain('measure:')
  })

  it('the controller asks before it reaches for a factory, so a stale arm cannot throw', () => {
    const arm = controllerSource.slice(controllerSource.indexOf('function arm('))
    expect(arm.indexOf('!isMode(mode)')).toBeGreaterThan(-1)
    expect(arm.indexOf('!isMode(mode)')).toBeLessThan(arm.indexOf('FACTORIES[mode]'))
  })
})

describe('nothing but arming moves it', () => {
  it('the controller touches dock state from exactly two places: arm and disarm', () => {
    // Capture chrome (toasts, a DevTools recording's reports) shares
    // this host; if any of those paths gained a dock.setArmed call, the dock would ride
    // states that are not marking. Stopping a recording is not on this list — which is
    // the "does not resurrect it" half of the rule.
    const calls = controllerSource.match(/dock\.setArmed\(/g) ?? []
    expect(calls).toHaveLength(2)
    expect(controllerSource).toContain('dock.setArmed(mode)')
    expect(controllerSource).toContain('dock.setArmed(null)')
  })

  it('the host mounts the dock node but never decides its visibility', () => {
    // The append is unconditional (the node lives in the chrome layer from creation);
    // what is on screen is dockVisible's answer alone.
    expect(controllerSource).toContain('host.layers.chrome.append(dock.node)')
    expect(controllerSource).not.toContain('dock.node.hidden')
  })
})
