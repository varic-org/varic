import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import {
  MODES,
  MODE_HINT,
  MODE_ROW,
  SHELL_HTML,
  devFace,
  devHint,
  devPressed,
  modeForScreen,
  nextMode,
} from '../panelShell'
import { destCard, whereLine } from '../siteNotice'
import { DOCK_MODES } from '../../overlay/modeDock'
import { MOCK } from '../../ui/__tests__/tokens.test'
import { WASHES } from '../../ui/tokens'
import { PANEL_CSS } from '../panelStyles'

/**
 * The panel we shipped first was a 260px popup of unstyled buttons while the approved mock —
 * in the repo the whole time — was a 352px docked panel. Nothing caught it, because nothing
 * had ever compared the two. These read the mock.
 */
const mock = readFileSync(MOCK, 'utf8')
const HERE = dirname(dirname(fileURLToPath(import.meta.url)))

const CONNECTED = {
  kind: 'connected',
  repo: 'acme/web-app',
  project: 'Acme',
  branch: 'main',
  host: 'acme.com',
} as const

describe('the panel is the mock, structurally', () => {
  /**
   * Every class the mock's `aside.panel` is built from. A rename here is a redesign.
   *
   * `devcard` LEFT THIS LIST ON 2026-08-26, and it is the fourth deliberate departure from the
   * mock. The mock draws DevTools capture as a card — a heading, a paragraph and two buttons,
   * ~140px of a 352px column — and the shipped panel draws it as the fifth button in the mode
   * row. The mock still has the class, which is why this list, and not a scan of the mock, is
   * what says which classes we owe. See the `.modes` block below for what replaced it.
   */
  const CLASSES = ['ph', 'mk', 'nm', 'pj', 'modes', 'branch', 'listwrap', 'pf', 'build', 'reset']
  for (const cls of CLASSES) {
    it(`keeps .${cls}, and so does the mock`, () => {
      expect(mock).toContain(`.${cls}`)
      expect(SHELL_HTML).toContain(`class="${cls}"`)
    })
  }

  it('says what the mock says', () => {
    for (const copy of ['Varic Pointer', 'Clear all changes', 'Build']) {
      expect(mock).toContain(copy)
      expect(SHELL_HTML).toContain(copy)
    }
    // The destination line's copy left the frame with the line itself: it now names the
    // PROJECT, which the frame cannot know. The mock's phrasing survives where it is written.
    for (const copy of ['PR into', 'change']) {
      expect(mock).toContain(copy)
      expect(destCard(CONNECTED)).toContain(copy)
    }
  })

  it('names a branch only once the server has named one', () => {
    // A DELIBERATE DIVERGENCE FROM THE MOCK, and the second of two. The mock has a working
    // picker (it cycles `#branchName` and remembers per domain), so its `main` is a picker's
    // initial value; the shipped panel has no picker. The name has to be honest for the same
    // reason the packet's `branch` had to stop being the literal `main`: a panel that says
    // `main` to a project defaulting to `develop` tells the designer their PR lands somewhere
    // it will not, and `extension_resolve.branch_for` believed the claim. `main` may now be
    // printed — but only ever the project's own default, as the server reported it.
    expect(SHELL_HTML).not.toContain('branchName')
    expect(destCard({ kind: 'checking' })).not.toContain('branchName')
    expect(destCard(CONNECTED)).toMatch(/<code id="branchName"[^>]*>main<\/code>/)
    expect(destCard({ ...CONNECTED, branch: '' })).toMatch(
      /<code id="branchName"[^>]*>the default branch<\/code>/,
    )
  })

  /**
   * THIS TEST USED TO ASSERT THE OPPOSITE, and its old name — "shows the mock's project line
   * until a page has answered" — encoded the assumption being overturned. `fernway/web-app`
   * is not a project anybody has; it was on screen in the pre-mount frame, on every tab we
   * could not check, and beside marks that were about to be built into somewhere else
   * entirely. A name a designer cannot act on is worse than no name, because it answers the
   * question instead of asking it (R205).
   */
  it('names no project at all until a site has answered', () => {
    expect(mock).toContain('fernway / web-app')
    expect(SHELL_HTML).not.toContain('fernway')
    expect(SHELL_HTML).toContain('id="project" data-site="checking"')
    expect(SHELL_HTML).toContain('Checking this site…')
  })
})

/**
 * A DELIBERATE DEPARTURE FROM THE MOCK, and the third. The mock has no "this site has no
 * project" state at all — it draws one connected site — so nothing here can be compared
 * against it. What can be checked is that the markup and the stylesheet still agree: the card
 * builds its control in siteNotice.ts and the rules that size and tint it live two files
 * away, and a rename on either side is silent everywhere else.
 *
 * THE NAME OF THIS BLOCK IS NOW THE HEADER'S. The card was the loud one for a day —
 * red-washed, with a solid --danger-ink button at Build's size — and that was too tempting
 * to obey: an alarm that loud stops the user working. The header keeps the red; the card is
 * amber and quiet.
 */
describe('the site with no project says so twice, and shouts once', () => {
  const UNCONNECTED = { kind: 'unconnected', host: 'acme.com', origin: 'https://acme.com' } as const

  it('draws no card at all for an unconnected site, and can hide the empty one', () => {
    // The tone went quiet, then the card went away entirely ("we can remove this full").
    // `.branch` carries a border, padding and a margin, so an empty string alone would leave
    // a hollow frame — the view sets `hidden`, and this pins the rule that acts on it.
    expect(destCard(UNCONNECTED)).toBe('')
    expect(PANEL_CSS).toContain('.branch[hidden] { display: none; }')
    // The loud tone is GONE, not merely unused: leaving the rule behind is how a future
    // `danger` quietly comes back looking deliberate.
    expect(PANEL_CSS).not.toContain('.dc-btn.danger')
  })

  /**
   * THE LAST ASSERTION HERE IS INVERTED. It read `not.toContain('.ph .pj[data-site=')` — the
   * header carried the URL in one muted ink whatever the lookup said, and the card did all
   * the shouting. On an unclaimed origin the header has to say so, with a Connect button on
   * it, so exactly ONE state now tints and restyles this
   * slot. The `only there` in the name still holds: every other state is the muted rule.
   */
  it('is amber in both places now, and only two states tint at all', () => {
    // ONE RED SURFACE PER SCREEN. The header row is the one that never scrolls and shows on
    // both screens, so it keeps the alarm; the card carries the explanation in the palette's
    // advisory ink, the same --warn `moved` already uses. Two identical reds 12px apart do
    // not double the urgency — they make it impossible to tell which one is the error.
    expect(PANEL_CSS).toContain('.branch[data-state="unconnected"] { background: var(--warn-wash); }')
    expect(PANEL_CSS).toContain('.branch[data-state="unconnected"] .dc-h { color: var(--warn); }')
    expect(PANEL_CSS).not.toContain('var(--danger-wash)')
    expect(PANEL_CSS).toContain('.ph .pj[data-site="unconnected"]')
    // TWO states and no others, and each earns it. `unconnected` is amber and carries the
    // Connect control; `connected` is the only state we are SURE of, so it is the only one
    // that goes bright — bright means we know where this build goes. Everything else
    // (checking, unknown, signed out) stays --panel-soft. The guard is kept rather than
    // deleted: tint-by-state growing back one selector at a time is what this caught.
    const stateRules = PANEL_CSS.match(/\.ph \.pj\[data-site="([a-z-]+)"\]/g) ?? []
    const named = new Set(stateRules.map((r) => /"([a-z-]+)"/.exec(r)?.[1]))
    expect([...named].sort()).toEqual(['connected', 'unconnected'])
  })

  it('styles the header control the markup actually asks for, and keeps it off white', () => {
    // The button is built in siteNotice.ts and styled two files away; a rename on either
    // side is silent everywhere else, which is the same trap `.dc-btn danger` carries above.
    expect(whereLine(UNCONNECTED).html).toContain('class="cx"')
    expect(PANEL_CSS).toContain('.ph .pj .cx {')
    // AMBER, and it is the only copy of this message on the screen now. --warn is what
    // advisory means in this panel and reads 9.2:1 on --panel against --danger's 4.69:1;
    // an unconnected site blocks nothing, so red would be claiming a stop that is not there.
    expect(PANEL_CSS).toContain('background: transparent;\n  color: var(--warn); }')
    expect(PANEL_CSS).toContain('.ph .pj[data-site="unconnected"]')
    expect(PANEL_CSS).not.toContain('.ph .pj .cx:hover { background: var(--danger-ink)')
  })

  it('reaches white text through --danger-ink and never through --danger', () => {
    // #E5484D is 3.91:1 under white. ui/tokens.test.ts computes both ratios; this only pins
    // that the solid surface is spelled with the shade that passes.
    expect(PANEL_CSS).not.toContain('background: var(--danger); color: #fff')
  })
})

describe('the mode row', () => {
  /**
   * The mock draws three: Pick, Region, Draw. We ship two pickers: Draw was removed on
   * 2026-10-13, and Measure — built after the mock — merged into Pick the same day, because
   * a Shift-click measures and needs no mode of its own.
   */
  it('offers exactly Pick and Region', () => {
    expect(MODES.map((m) => m.id)).toEqual(['pick', 'region'])
    expect(MODES.map((m) => m.label)).toEqual(['Pick', 'Region'])
    expect(MODE_ROW.match(/data-mode="/g)).toHaveLength(2)
    expect(MODE_ROW).not.toContain('Draw')
    expect(MODE_ROW).not.toContain('Measure')
  })

  it('reads Pick, DevTools, Region — three controls, two of them pickers', () => {
    expect([...MODE_ROW.matchAll(/id="m-([a-z]+)"/g)].map((m) => m[1])).toEqual(['pick', 'dev', 'region'])
  })

  it('tells the designer both things Pick now does', () => {
    expect(Object.keys(MODE_HINT).sort()).toEqual(['pick', 'region'])
    expect(MODE_HINT.pick).toBe('Click an element to change it. Shift-click two to measure the space between.')
  })

  it('offers the same modes the page dock does, and a hint for each', () => {
    // Two rows, one in the panel and one over the page, arming the same overlay: a mode in
    // one and not the other is a button that arms nothing or a mode with no way back to it.
    expect(MODES.map((m) => m.id)).toEqual([...DOCK_MODES])
    expect(Object.keys(MODE_HINT).sort()).toEqual([...DOCK_MODES].sort())
  })

  it('uses the mock`s own icon paths for the two it drew and we still ship', () => {
    for (const id of ['pick', 'region']) {
      const icon = MODES.find((m) => m.id === id)?.icon ?? ''
      const path = /d="([^"]+)"/.exec(icon)?.[1] ?? /(<rect[^>]*)/.exec(icon)?.[1] ?? ''
      expect(path).not.toBe('')
      expect(mock.replace(/\s+/g, ' ')).toContain(path.slice(0, 24))
    }
  })

  it('starts with every mode unpressed and disabled until sign-in', () => {
    for (const mode of MODES) {
      expect(SHELL_HTML).toContain(`id="m-${mode.id}" data-mode="${mode.id}" aria-pressed="false" disabled`)
    }
  })

  it('styles a pressed mode the way the mock does — wash fill, accent border', () => {
    expect(PANEL_CSS).toContain(
      '.modes button[aria-pressed="true"] { background: var(--pick-soft); border-color: var(--pick); color: var(--panel-ink); }',
    )
  })

  /**
   * THREE BUTTONS SINCE 2026-10-13 (Draw removed, Measure merged into Pick); this is the
   * history of why they are stacked.
   * THE ROW HAD TO RESHAPE TO TAKE A FIFTH CONTROL, and the arithmetic is the argument: at
   * 352px the content box is 318px, so five buttons with 4/4/4/10px gaps get 59.2px each, and
   * the old horizontal shape spent 27px on icon + gap + padding before the first letter —
   * leaving 32px for a label where "Measure" is ~42px. Icon over label is what makes five fit.
   * Pinned because it is the kind of rule a later tidy-up reverts as "unnecessary", which would
   * silently clip two of the five labels at the panel's own minimum width.
   */
  it('stacks the icon over the label — the shape five across forced, kept for three', () => {
    expect(PANEL_CSS).toContain('flex: 1 1 0;')
    expect(PANEL_CSS).toContain('flex-direction: column;')
    expect(PANEL_CSS).toContain('font: 500 10.5px var(--font);')
    expect(PANEL_CSS).toContain('.modes svg { width: 14px; height: 14px; flex: none; }')
  })
})

/**
 * DEVTOOLS CAPTURE IS A BUTTON IN THE MODE ROW (2026-08-26), and it is not a mode.
 *
 * It was the mock's `.devcard`: a heading, a paragraph and two buttons. The card cost ~140px of
 * a 352px column for a feature most sessions never touch — and, worse, the panel took its
 * 107.6ms baseline on every open (782.6ms at 6x CPU) so the card could open on `Recording`,
 * freezing a customer's page for a press nobody had made.
 */
describe('the DevTools control', () => {
  it('is in the mode row, and is NOT one of the armable modes', () => {
    expect(MODES.map((m) => m.id)).not.toContain('devtools')
    expect(MODE_ROW).toContain('id="m-dev" data-dev')
    // `data-dev` and not `data-mode` is the whole mechanism: every loop that means "the armable
    // modes" — panel.ts's click handler, panelView's aria-pressed pass — selects on data-mode.
    expect(/id="m-dev"[^>]*data-mode/.test(MODE_ROW)).toBe(false)
    // THE ROW ORDER: pick, devtool, region. Second, not last — so the
    // assertion is its position between two named neighbours, not "after everything".
    expect(MODE_ROW.indexOf('id="m-dev"')).toBeGreaterThan(MODE_ROW.indexOf('data-mode="pick"'))
    expect(MODE_ROW.indexOf('id="m-dev"')).toBeLessThan(MODE_ROW.indexOf('data-mode="region"'))
  })

  /**
   * THE FACE NEVER CHANGES ITS NAME. The control is a toggle with the pickers' press grammar
   * — lit means active, clicking the lit one deactivates and auto-captures — and a toggle
   * that renames itself mid-press reads as a different control. `aria-pressed` carries the
   * state; the name stays `DevTools`. `Stop` and `Capture` are both gone as faces
   * — edits capture themselves, and deactivating flushes the last one, so neither press
   * needs a verb of its own.
   */
  it('wears the same DevTools face idle and recording — never Stop, never Capture', () => {
    expect(devFace(false)).toContain('DevTools')
    expect(devFace(false)).not.toContain('Stop')
    expect(devFace(false)).not.toContain('Capture')
  })

  /**
   * REQUIRED, NOT OPTIONAL (§6.6). The sweep blocks the customer's main thread for 107.6ms —
   * 782.6ms at 6x CPU — and the panel is a separate document, so its spinner genuinely animates
   * through the freeze. Both sweeps wear the same face: Capture takes the same baseline Start
   * does, so the button has nothing different to say and the status line carries the difference.
   */
  it('has a pending face, and it is the same one for both sweeps', () => {
    // One parameter now: with the name stable across idle and recording, busy is the only
    // thing the face can vary on — so one pending face for both sweeps is structural.
    expect(devFace(true)).toBe('<span class="spin q"></span>Reading…')
    // .spin alone is white-on-accent for the Build button and is invisible on --panel-2.
    expect(PANEL_CSS).toContain('.spin.q {')
    expect(PANEL_CSS).toContain('border-top-color: var(--pick); }')
  })

  it('ships idle, unpressed, and unlike the modes it is not gated on sign-in', () => {
    expect(MODE_ROW).toContain('id="m-dev" data-dev aria-pressed="false"')
    expect(/id="m-dev"[^>]*disabled/.test(MODE_ROW)).toBe(false)
    for (const mode of MODES) expect(MODE_ROW).toContain(`data-mode="${mode.id}" aria-pressed="false" disabled`)
  })

  /**
   * §6.4's supersede semantics, which the card said in its body copy and a 59px button has no
   * room for. The count is deliberately NOT a badge — it is already in the change rows and on
   * `Build n changes` — but it is what makes the sentence land, so it goes in the title.
   */
  it('keeps "it replaces, never stacks" reachable once there is a count to attach it to', () => {
    expect(devHint(false, 0)).toContain('baseline')
    expect(devHint(false, 0)).toContain('captured automatically')
    expect(devHint(true, 0)).toContain('captured automatically')
    expect(devHint(true, 3)).toContain('3 captured so far, and each one replaces the last')
    // The hint carries what the 59px label cannot: both ways out of a recording — the lit
    // control itself, or any other tool. The face never says "stop"; this is where it is taught.
    for (const recording of [devHint(true, 0), devHint(true, 3)]) {
      expect(recording).toContain('Click DevTools again, or any other tool, to finish')
    }
  })

  /**
   * ONE ACTIVE THING AT A TIME. Live testing found a recording running while the page still
   * floated Region pressed: if DevTools is selected, no other picker should be. This
   * OVERRIDES the round-2 "passive
   * recorder" rule that used to live here as `modeAfterDevPress` (a recording that survived
   * a picker arming and only ceded aria-pressed). Now the states are exclusive by
   * construction: starting a recording disarms the picker page-side in the same
   * `devtools-start` handler, and arming a picker stops the recording first (flush included
   * — `devtoolsMode.stopForArm`, `devtoolsControl.stopIfRecording`). With armed always null
   * during a recording, pressed collapses to exactly `recording`.
   */
  it('reads pressed exactly while recording — armed-while-recording is unrepresentable', () => {
    expect(devPressed(true)).toBe(true)
    expect(devPressed(false)).toBe(false)
  })

  it('no longer carries the passive-recorder seam the old rule needed', async () => {
    // `modeAfterDevPress` encoded "a stop press takes nothing from an armed picker" — a
    // sentence that no longer describes any reachable state. Its return would be `null` in
    // every case that can occur, and a seam that cannot vary is a seam that misleads.
    const shell = await import('../panelShell')
    expect('modeAfterDevPress' in shell).toBe(false)
  })

  /**
   * A FAMILY BREAK, NOT A SEPARATOR: 4px + 6px between the modes and the one control that
   * is not a mode. It never takes the pointer, so it must not read as one more member of a
   * radio group where pressing one releases the others.
   */
  it('sits in the row on the same 4px rhythm as the modes, with no gap of its own', () => {
    // It sat LAST with a 6px margin, so whitespace could say "not a pointer mode". The
    // row order puts it second, where a gap between Pick and Region would read as a
    // mistake rather than a signal. Nothing visual carries the distinction any more: it
    // presses and releases like the modes, and what sets it apart is only that it takes
    // no pointer.
    expect(PANEL_CSS).toContain('.modes { display: flex; gap: 4px;')
    expect(PANEL_CSS).not.toContain('[data-dev] { margin-left')
  })

  /**
   * The card's own CSS is GONE, but four of its shapes are not: `siteNotice.ts` builds the
   * destination card out of `.dc-h`, `.dc-p`, `.dc-row` and `.dc-btn`, so deleting them with
   * their original owner would have taken #dest's Connect control with it. And
   * `@keyframes pulse2` outlived `.rec-dot` because `.st-pill .live` animates a session.
   *
   * `.dc-p` WAS in the gone list, and that was the bug: `body()` still renders it for the
   * moved-site card, so the rule went and its markup stayed. A class name that outlives its
   * rule shows up as nothing louder than wrong margins, so both halves are pinned below.
   */
  it('took its card away without taking the destination card with it', () => {
    for (const gone of ['.devcard', '.rec-dot']) expect(PANEL_CSS).not.toContain(gone)
    expect(SHELL_HTML).not.toContain('devcard')
    for (const kept of ['.dc-h {', '.dc-p {', '.dc-row {', '.dc-btn {', '@keyframes pulse2']) {
      expect(PANEL_CSS).toContain(kept)
    }
  })

  /**
   * EVERY CLASS THE DESTINATION CARD RENDERS HAS A RULE. The pairing is what actually
   * matters, and it is what `.dc-p` broke: asserting the rules exist cannot catch markup
   * claiming a fifth class nobody styled, and asserting the markup cannot catch a deletion.
   */
  it('styles every class siteNotice renders', () => {
    const rendered = readFileSync(join(HERE, 'siteNotice.ts'), 'utf8')
    for (const [, name] of rendered.matchAll(/class="(dc-[a-z-]+)"/g)) {
      expect(PANEL_CSS, `${name} is rendered but has no rule`).toContain(`.${name} {`)
    }
  })
})

/**
 * THE STATUS LINE IS THE ONLY HOME A CAPTURE VERDICT HAS NOW. The card had a heading and a body
 * to put one in; a 59px button does not. `#status` had no `aria-live` at all, so every verdict
 * — including the two that are failures — reached a screen-reader user only if they went
 * looking for it.
 */
describe('the status line', () => {
  it('announces, now that it is the only place a verdict lands', () => {
    expect(SHELL_HTML).toContain('<div class="pstat" id="status" aria-live="polite">')
  })
})

/**
 * The branch sheet's HOST — the frame's only job for it, and the reason it is a slot at all.
 *
 * IT IS NOT IN #dest. The list used to render inside that card, which is `aria-live="polite"`:
 * pressing `change` read every branch out to a screen reader and left focus on the button.
 * Nothing in this frame decides what the sheet says — branchNotice.ts does — so what is pinned
 * here is only that the slot exists, starts empty, starts hidden, and can be hidden at all.
 */
describe('the branch sheet has a slot of its own', () => {
  it('ships empty and hidden, outside both screens', () => {
    expect(SHELL_HTML).toContain('<div class="bs-wrap" id="sheet" hidden></div>')
    // Outside #workScreen: a modal over the panel cannot live inside the thing it covers, and
    // the sheet must survive the screen switch that hides the marking side.
    expect(SHELL_HTML.indexOf('id="sheet"')).toBeGreaterThan(SHELL_HTML.indexOf('id="workScreen"'))
    // And not inside #dest itself, which is the aria-live slot the list used to be read from.
    const dest = /<div class="branch" id="dest"[^>]*>([\s\S]*?)<\/div>/.exec(SHELL_HTML)
    expect(dest).not.toBeNull()
    expect((dest as RegExpExecArray)[1]).not.toContain('bs-wrap')
  })

  it('has the rule that actually hides it, and dims with the wash we already had', () => {
    // .bs-wrap sets display:flex, which BEATS the user-agent's [hidden]{display:none} on
    // specificity — the same trap .mk[hidden] and .screen[hidden] already carry.
    expect(PANEL_CSS).toContain('.bs-wrap[hidden] { display: none; }')
    expect(PANEL_CSS).toContain('.bs-scrim { position: absolute; inset: 0; background: var(--scrim); }')
    // The scrim is the overlay's own wash, not a second value invented for the panel — read
    // from WASHES rather than restated, because a hand-copied literal here is the exact drift
    // this file exists to catch (it pinned rgba(18,16,26,.36) after the wash moved).
    expect(PANEL_CSS).toContain(`--scrim: ${WASHES.scrim};`)
  })
})

describe('no webfont ships', () => {
  /** The mock loads two families from Google. Asserted so this test cannot pass vacuously. */
  it('the mock does load Google Fonts — this is a deliberate departure', () => {
    expect(mock).toContain('fonts.googleapis.com')
  })

  it('the panel stylesheet names no remote font host', () => {
    expect(PANEL_CSS).not.toContain('fonts.googleapis.com')
    expect(PANEL_CSS).not.toContain('fonts.gstatic.com')
    expect(PANEL_CSS).not.toContain('@import')
    expect(PANEL_CSS).not.toContain('@font-face')
    expect(PANEL_CSS).toContain('-apple-system')
  })
})

describe('arming a mode', () => {
  it('arms the mode that was clicked', () => {
    expect(nextMode(null, 'pick')).toBe('pick')
    expect(nextMode('pick', 'region')).toBe('region')
  })

  it('disarms when the armed mode is clicked again', () => {
    expect(nextMode('pick', 'pick')).toBeNull()
  })
})

describe('what survives a screen change', () => {
  it('disarms whatever is armed on the way to the sessions screen', () => {
    // An overlay armed on the marking surface stayed active on the list screen. Markup
    // should only be active while it is being used.
    expect(modeForScreen('list', 'region')).toBeNull()
    expect(modeForScreen('list', 'pick')).toBeNull()
    expect(modeForScreen('list', null)).toBeNull()
  })

  it('never re-arms on the way back to the marking screen', () => {
    // Coming back arms NOTHING — the row starts unpressed and the press is the designer's.
    expect(modeForScreen('work', null)).toBeNull()
  })

  it('keeps a mode that is already armed on the screen it belongs to', () => {
    expect(modeForScreen('work', 'region')).toBe('region')
  })
})
