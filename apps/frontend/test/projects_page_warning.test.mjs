// FIX B: a durability CAVEAT is not an ERROR, and must not blank the page.
//
// THE DEFECT, at src/pages/ProjectsPage.tsx:77 —
//
//     if (res.warning) { setError(res.warning); return { ok: true } }
//
// `res.warning` is what `addProject` returns when the project WAS created and the
// token could not be sealed for next boot (safeStorage unavailable). Everything
// worked; one thing about tomorrow did not. Three consequences, each verified in the
// source:
//   1. The grid (:198) and the empty state (:196) are BOTH gated on `!error`, so a
//      SUCCESSFUL create renders a page holding one red sentence and nothing else —
//      the user's other projects included.
//   2. `return { ok: true }` fires before `navigate(openProjectUrl(...))` at :78, so
//      the one create that most needs explaining is the only one that strands the
//      user on the list instead of landing them in the project they just made.
//   3. Nothing ever clears it. There is no `setError(null)` anywhere in the file, so
//      the sentence outlives the action that produced it.
//
// STRUCTURAL, AND THAT IS A LIMITATION RATHER THAN A CHOICE — SAY SO WHEN QUOTING IT.
// The decision lives inside `handleModalSubmit`'s closure and the damage shows up in
// JSX gating. This app has NO React test runner: vitest is scoped to apps/extension
// and the rulebook is explicit that it is not a precedent, and the sibling suite's
// esbuild loader strips types only — it cannot resolve `@varic/ui` or mount a tree.
// So this asserts over the SOURCE. It cannot prove what renders; it can prove that
// the caveat no longer travels down the channel the page blanks itself on, which is
// the defect. A renderer arriving later should replace this file, not extend it.
//
// FIX B, SECOND HALF: a caveat nobody can see is not a caveat.
//
// Routing it out of the error channel (above) fixed the blanked page but left the
// annotation unreachable on the ordinary path: `setCaveat` and `navigate` fire in the
// SAME commit, `/devtools` is a different route from `/devtools/projects`, so
// ProjectsPage unmounts and its box never paints — on screen or to a screen reader.
// The caveat now rides the navigation as react-router state and is rendered, cleared
// and dismissed at the destination.
//
// THE SAME LIMITATION APPLIES, AND HARDER — SAY SO WHEN QUOTING THIS. Three of the
// four claims below are still source assertions, because the mechanism is a hook, a
// route change and a live region and this app can mount none of them. What IS proved
// properly is the seam both ends share: utils/routeCaveat.ts is import-free, so the
// esbuild loader executes it and the state contract is tested as code, not as text.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const SRC = read('../src/pages/ProjectsPage.tsx')
const HOOK = read('../src/pages/DevToolsPage/useRouteCaveat.ts')
const SHELL = read('../src/pages/DevToolsPage/shell.tsx')
// The toast moved out of shell.tsx when the credential consolidation added its "Open
// Integrations" button and pushed that file over the 500-line ceiling. The MECHANISM is
// unchanged — this test follows the file rather than loosening the assertion, which is
// what `test_source_path_refs.py` exists to make possible. Both are read: the shell must
// still MOUNT it, and the toast must still be the thing that announces politely.
const TOAST = read('../src/pages/DevToolsPage/CredentialCaveatToast.tsx')
const LIVE = read('../src/components/WarningBox.tsx')

// The state contract is a leaf with no runtime imports, so unlike everything else in
// this file it can actually be run (see credential_live.test.mjs for the pattern).
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'route-caveat-test-'))
const file = join(outDir, 'routeCaveat.mjs')
writeFileSync(file, transformSync(read('../src/utils/routeCaveat.ts'), { loader: 'ts', format: 'esm' }).code)
const {
  CAVEAT_DOORS, credentialCaveatState, extrasCaveat, githubCaveat, mergeCaveats, readCredentialCaveat, shellCaveat,
} = await import(file)

// The shell's warning becomes a caveat (`shellCaveat(res.warning, …)`), merged with whatever
// else the create left unsaved into one local. Strict about the SINK: what matters is which
// setter that local reaches, not how it is spelled on the way there.
const CAVEAT_LOCAL = (SRC.match(/const (\w+) = mergeCaveats\(\s*shellCaveat\(res\.warning\b/) || [])[1]
const WARNING_SINKS = new RegExp(`(set[A-Za-z0-9_]*)\\s*\\(\\s*[^)]*\\b(?:res\\.warning|${CAVEAT_LOCAL})\\b`, 'g')
const sinks = () => [...SRC.matchAll(WARNING_SINKS)].map((m) => m[1])
const caveatLines = () => SRC.split('\n').filter((l) => new RegExp(`\\b(?:res\\.warning|${CAVEAT_LOCAL})\\b`).test(l))

test('the shell warning is read into the caveat the create carries', () => {
  assert.ok(CAVEAT_LOCAL, '`res.warning` no longer becomes a caveat — a token that will not survive a restart is silent')
})

test('the durability caveat never enters the ERROR channel', () => {
  assert.ok(
    !/\bsetError\s*\(\s*[^)]*\bres\.warning\b/.test(SRC),
    'a SUCCESSFUL create writes its caveat into `error`, and the grid and the empty '
    + 'state are both gated on `!error` — so the page renders one red sentence and '
    + 'nothing else. The create worked; only next boot is at risk.',
  )
})

test('the caveat has a channel of its own, it is clearable, and the grid ignores it', () => {
  const found = sinks()
  assert.ok(found.length > 0,
    '`res.warning` is not handled at all — a token that will not survive a restart '
    + 'is now silent, which is the opposite failure and no better')
  const setter = found.find((s) => s !== 'setError')
  assert.ok(setter, `the caveat still goes to the error channel: ${found.join(', ')}`)

  // Consequence 3. `error` was never reset anywhere in this file; the replacement
  // channel must not inherit that.
  assert.ok(
    new RegExp(`\\b${setter}\\s*\\(\\s*(null|''|\`\`|"")\\s*\\)`).test(SRC),
    `${setter} is never reset — the caveat outlives the create that caused it, exactly `
    + 'as the error channel did',
  )

  // Consequence 1. Whatever the new channel is called, the listing may not be gated
  // on it: a caveat is an annotation, never a reason to withhold the user's projects.
  const state = setter.replace(/^set/, '')
  const varName = state.charAt(0).toLowerCase() + state.slice(1)
  for (const line of SRC.split('\n').filter((l) => l.includes('projects.length'))) {
    assert.ok(!line.includes(varName),
      `the grid/empty-state gating reads \`${varName}\` — the caveat can still hide the `
      + `projects: ${line.trim()}`)
  }
})

test('a create that carries a caveat still lands the user in the project', () => {
  // Consequence 2. The caveat branch returns before `navigate`, so the user is left on
  // the list with a red sentence and no project open. Asserting on the BRANCH rather
  // than on navigate's position: any handling that still short-circuits fails here,
  // however it is rearranged.
  const lines = caveatLines()
  assert.ok(lines.length > 1, '`res.warning` is not handled at all')
  for (const line of lines) {
    assert.ok(!/\breturn\b/.test(line),
      `the caveat branch returns before navigate — the user never reaches the project `
      + `they just created: ${line.trim()}`)
  }
})

// ---------------------------------------------------------------------------
// The hop. A create that navigates away must hand the caveat to where the user
// lands, and that surface must clear it once it has been taken.
// ---------------------------------------------------------------------------

test('the state contract round-trips, and nothing else is a caveat', () => {
  const caveat = { parts: ['token not sealed'], doors: ['providers'] }
  assert.deepEqual(readCredentialCaveat(credentialCaveatState(caveat)), caveat)

  // A clean create must REPLACE the entry's state, not leave the previous one in
  // place — `undefined` is react-router's "keep what is there".
  assert.equal(credentialCaveatState(undefined), null)
  assert.equal(credentialCaveatState(null), null)
  assert.equal(credentialCaveatState({ parts: [], doors: ['providers'] }), null)
  assert.equal(credentialCaveatState({ parts: [' '], doors: [] }), null)

  for (const notACaveat of [
    null, undefined, 'a string', 42, {}, { credentialCaveat: 7 }, { credentialCaveat: ' ' }, { other: 'x' },
    { credentialCaveat: {} }, { credentialCaveat: { parts: 'x', doors: ['providers'] } },
    { credentialCaveat: { parts: [], doors: ['providers'] } }, { credentialCaveat: { parts: [7, ''], doors: [] } },
  ]) {
    assert.equal(readCredentialCaveat(notACaveat), null,
      `${JSON.stringify(notACaveat)} is not a caveat, but was read as one`)
  }
})

test('a bare string in the state is still a caveat, with no door', () => {
  // What the entry held before a caveat carried doors: the sentence is shown, and no button
  // claims to know where it is fixed.
  assert.deepEqual(readCredentialCaveat({ credentialCaveat: 'token not sealed' }),
    { parts: ['token not sealed'], doors: [] })
})

test('a door the page does not know is dropped, a repeated one is offered once', () => {
  const read = readCredentialCaveat({ credentialCaveat: {
    parts: ['x'], doors: ['integrations', 'billing', 'providers', 'integrations', 7, 'providers'],
  } })
  assert.deepEqual(read, { parts: ['x'], doors: ['providers', 'integrations'] })
  assert.deepEqual(readCredentialCaveat({ credentialCaveat: { parts: ['x'] } }), { parts: ['x'], doors: [] })
})

test('two caveats from one create keep both sentences, in order, and each door once', () => {
  const token = shellCaveat('Token not saved.', 'credential', true)
  const merged = mergeCaveats(token, extrasCaveat(true, true))
  assert.deepEqual(merged.parts, [
    'Token not saved.',
    'The project was created, but its environment variables and provider keys were not saved. Add them in Settings.',
  ])
  assert.deepEqual(merged.doors, ['providers', 'environment'])

  // The buttons are drawn in one fixed order, whichever caveat came first.
  assert.deepEqual(mergeCaveats(githubCaveat('g'), extrasCaveat(true, false), extrasCaveat(false, true)).doors,
    ['providers', 'environment', 'integrations'])

  assert.deepEqual(mergeCaveats(null, token, undefined), token)
  assert.equal(mergeCaveats(null, undefined), null)
  assert.equal(mergeCaveats(), null)
})

test('each thing a create can leave unfinished opens the page that fixes it', () => {
  assert.deepEqual(githubCaveat('GitHub wasn’t linked.'), { parts: ['GitHub wasn’t linked.'], doors: ['integrations'] })

  assert.deepEqual(extrasCaveat(true, false), {
    parts: ['The project was created, but its environment variables were not saved. Add them in Settings → Environment.'],
    doors: ['environment'],
  })
  assert.deepEqual(extrasCaveat(false, true), {
    parts: ['The project was created, but its provider keys were not saved. Add them in Settings → AI providers.'],
    doors: ['providers'],
  })
  assert.deepEqual(extrasCaveat(true, true), {
    parts: ['The project was created, but its environment variables and provider keys were not saved. Add them in Settings.'],
    doors: ['providers', 'environment'],
  })
  assert.equal(extrasCaveat(false, false), null)

  // The desktop shell says which it was. A runner that did not start is fixed nowhere in the
  // app (its sentence says "Restart Varic"), so it gets no button.
  assert.deepEqual(shellCaveat('w', 'credential', false), { parts: ['w'], doors: ['providers'] })
  assert.deepEqual(shellCaveat('w', 'runner', true), { parts: ['w'], doors: [] })
  // A shell older than the field: only a create that sent a credential can have lost one.
  assert.deepEqual(shellCaveat('w', undefined, true), { parts: ['w'], doors: ['providers'] })
  assert.deepEqual(shellCaveat('w', undefined, false), { parts: ['w'], doors: [] })
  assert.equal(shellCaveat(undefined, 'credential', true), null)
  assert.equal(shellCaveat('', undefined, true), null)
})

test('every door names its button and the page it opens', () => {
  assert.deepEqual(CAVEAT_DOORS, {
    providers: { label: 'Open AI providers', tab: 'settings', section: 'providers' },
    environment: { label: 'Open Environment', tab: 'settings', section: 'environment' },
    integrations: { label: 'Open Integrations', tab: 'integrations', section: 'github' },
  })
  // The sections are real: a door onto a section Settings does not have lands on its first one.
  const settings = read('../src/pages/DevToolsPage/SettingsTab/index.tsx')
  for (const door of ['providers', 'environment']) {
    assert.ok(settings.includes(`section === '${CAVEAT_DOORS[door].section}'`), `Settings has no ${door} section`)
  }
})

test('the producers hand their caveat on with its door', () => {
  assert.match(SRC, /\.catch\(e => githubCaveat\(/, 'a GitHub repo that was not linked no longer opens Integrations')
  // The post-create writes moved to createExtras.ts (R616); the distinction lives there now.
  assert.match(read('../src/pages/ProjectsPage/createExtras.ts'), /extrasCaveat\(envLost !== null, landed\.keysLost\)/,
    'the unsaved variables and keys are no longer told apart')
  assert.match(SRC, /shellCaveat\(res\.warning, res\.warning_kind, /, 'the shell\'s warning kind is not read')
  // The list page's own box takes sentences, not the object.
  assert.match(SRC, new RegExp(`setCaveat\\(${CAVEAT_LOCAL}\\.parts\\.join\\(' '\\)\\)`))
  assert.ok(SRC.includes('<WarningBox title="Created — one thing didn’t save to disk" body={caveat} />'))
})

test('the navigate that leaves this page carries the caveat with it', () => {
  const nav = SRC.split('\n').filter((l) => l.includes('navigate(openProjectUrl'))
  assert.ok(nav.length > 0, 'the create no longer navigates at all')
  const carrying = nav.filter((l) => /\bstate:/.test(l) && l.includes(`credentialCaveatState(${CAVEAT_LOCAL})`))
  assert.equal(carrying.length, 1,
    'the create navigates without passing the caveat as router state — this page '
    + 'unmounts on that route change, so a caveat left behind in local state is never '
    + `seen by anyone: ${nav.map((l) => l.trim()).join(' | ')}`)
})

test('the destination reads the caveat and clears the history entry', () => {
  assert.ok(/readCredentialCaveat\s*\(\s*state\s*\)/.test(HOOK),
    'the hook does not read the caveat off the location state')

  // The bug the error channel had, one layer up: nothing cleared it. Un-cleared here,
  // a refresh, a back-nav or any remount resurrects a caveat whose moment has passed.
  const clearing = HOOK.split('\n').filter((l) => /\bnavigate\s*\(/.test(l))
  assert.equal(clearing.length, 1, 'expected exactly one navigate in the hook')
  assert.match(clearing[0], /replace:\s*true/, 'clearing the caveat pushes a history entry instead of replacing one')
  assert.match(clearing[0], /state:\s*null/, 'the entry keeps its state, so the caveat comes back on a reload or a back-nav')

  // Durable and actionable: it waits for the user, it does not expire.
  assert.ok(!/setTimeout/.test(HOOK),
    'the caveat is on a timer — "your credential will not survive a restart" is not a '
    + 'transient toast, and a user who looks away loses it')
})

test('the destination renders it through the shared box, politely, region mounted empty', () => {
  // The shell still owns WHEN it appears and hands the caveat down.
  assert.match(SHELL, /<CredentialCaveatToast/,
    'the destination no longer mounts the caveat at all — the create that most needs '
    + 'explaining says nothing')
  assert.match(SHELL, /caveat=\{credentialCaveat\}/, 'the caveat is not handed to the toast')
  assert.match(SHELL, /onDismiss=\{dismissCredentialCaveat\}/, 'the caveat cannot be dismissed')

  const region = TOAST.indexOf('<WarningLive announce="status">')
  assert.ok(region > 0, 'the caveat is not announced through a polite WarningLive region')
  const content = TOAST.indexOf('{caveat &&')
  assert.ok(content > region,
    'the live region is mounted together with its words — a region that arrives with '
    + 'its text inside it is a new region rather than a change, and `role="status"` is '
    + 'routinely never announced at all')

  assert.ok(TOAST.includes('<WarningBox'), 'the caveat draws its own look instead of the shared warning box')
})

test('the toast offers one button per door, then Dismiss, and the shell opens what was pressed', () => {
  assert.match(SHELL, /onOpen=\{\(tab, section\) => selectCapability\(tab, section\)\}/,
    'a pressed door does not reach the page and section it names')
  assert.ok(!/onOpenIntegrations/.test(TOAST), 'the toast still has one fixed door')

  assert.ok(TOAST.includes("caveat.parts.length === 1 ? 'Created — one thing didn’t finish' : 'Created — some things didn’t finish'"),
    'the title does not say whether one thing or several did not finish')
  assert.ok(TOAST.includes("body={caveat.parts.join(' ')}"), 'the body is not the caveat\'s sentences')

  const doors = TOAST.indexOf('{doors.map(door => (')
  const dismiss = TOAST.indexOf('<Button variant="outline" size="sm" onClick={onDismiss}>Dismiss</Button>')
  assert.ok(doors > 0 && dismiss > doors, 'the door buttons do not come before Dismiss')
  assert.ok(TOAST.includes('{CAVEAT_DOORS[door].label}'), 'a door button is not labelled by its door')
  assert.ok(TOAST.includes('wrap="wrap"'), 'three buttons no longer wrap inside a 380px toast')
  // The last door opened dismisses the toast; an earlier one only removes its own button.
  assert.match(TOAST, /if \(doors\.length === 1\) onDismiss\(\)\s+else setOpened\(/)
})

// A PAGE-LEVEL NOTICE REGION MAY NOT CLAIM THE ALERT ROLE.
//
// These regions are mounted for the LIFETIME of the DevTools shell so that a caveat
// arriving later is a change inside a watched subtree rather than a brand-new region.
// That is correct and must stay. But `role="alert"` on a permanently-present node is
// not a transient alert — it is a second, always-there alert on every screen in the
// app, i.e. a local feature adding a global landmark.
//
// It shipped exactly once and a real browser caught it the same day: R140's
// plan-conflict conformance does `get_by_role('alert')` (strict mode violation —
// resolved to 2 elements, ours the empty one) and `to_have_count(0)` after dismissal
// (which saw 1). Five failures, one cause, and all four unit suites were green.
//
// ARIA defines role="alert" as aria-live="assertive" + aria-atomic="true", and
// role="status" as the polite twin, so the attributes below are spec-identical for
// announcement. Nothing about how this is SPOKEN depends on the role; only the tree
// does. Keep the attributes, keep the roles off.
test('the live regions announce without claiming a role', () => {
  assert.match(LIVE, /aria-live="assertive"/, 'the assertive region lost its aria-live')
  assert.match(LIVE, /aria-live="polite"/, 'the polite region lost its aria-live')

  // Match the ATTRIBUTE PAIR as it appears on the element, not the bare string —
  // the prose above says "aria-atomic" too, and a comment must never satisfy a gate.
  const atomic = LIVE.match(/aria-live="(?:assertive|polite)" aria-atomic="true"/g) || []
  assert.equal(atomic.length, 2,
    'both regions need aria-atomic="true" — it is half of what role="alert"/"status" '
    + 'meant, so dropping the role without it changes title+body from one announcement '
    + 'into two')

  const code = LIVE.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
  assert.ok(!/role="(alert|status)"/.test(code),
    'a page-lifetime notice region is claiming role="alert"/"status" again. That is a '
    + 'permanent extra alert in the accessibility tree of every screen, and it breaks '
    + 'any get_by_role("alert") — it took out five R140 browser tests the first time.')
})
