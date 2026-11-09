import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

/**
 * The panel's wiring, pinned on the SOURCE — panel.ts registers chrome and window listeners
 * at module scope, so importing it under vitest is not an option (the same reason
 * contentScript.test.ts reads its file). The decisions themselves are pure and tested
 * elsewhere (panelShell, devtoolsMode); what lives here is that the wiring actually calls
 * them, in the order that makes them true.
 */
const source = readFileSync(
  join(dirname(dirname(fileURLToPath(import.meta.url))), 'panel.ts'),
  'utf8',
)

/**
 * ONE ACTIVE THING AT A TIME. The page enforces the invariant (contentScript.test.ts); the
 * panel must still SEQUENCE its own sends, because a page running an older content bundle
 * only gets the disarm as a separate message — and two fire-and-forget sends race.
 */
describe('the DevTools press', () => {
  const handler = source.slice(
    source.indexOf("target.closest('button[data-dev]')"),
    source.indexOf("button[data-mode]"),
  )

  it('awaits the disarm before the press — the old void send raced the start message', () => {
    expect(handler).toContain('await setMode(null)')
    expect(handler).not.toContain('void setMode(null)')
    expect(handler.indexOf('await setMode(null)')).toBeLessThan(handler.indexOf('devMode.press()'))
  })

  it('no longer routes through the passive-recorder seam', () => {
    // `modeAfterDevPress` let a stop press keep a picker armed beside a recording — the
    // round-2 rule that was overridden. The handler now clears armed outright on a start.
    expect(source).not.toContain('modeAfterDevPress')
  })
})

describe('a picker press while recording', () => {
  it('stops the recording first, and refuses to arm over one the page never confirmed dead', () => {
    const pick = source.slice(
      source.indexOf('async function pickMode'),
      source.indexOf("view.el('modes')"),
    )
    // The stop is the SAME path the deactivating press takes — flush included (devtoolsMode.test.ts
    // pins that) — and it gates the arm: false means the recording may still be live.
    expect(pick).toContain('devMode.recording() && !(await devMode.stopForArm())) return')
    expect(pick.indexOf('stopForArm')).toBeLessThan(pick.indexOf('await setMode(next)'))
  })
})
