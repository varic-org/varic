// The two hosts this SPA is served on: the hosted web (incl. the desktop app's cloud window)
// and the desktop app on its own backend. `isAppBackendHost` is THE desktop check;
// `isLocalProject` is the project fact; the web placeholder is `local && !desktop`.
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
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'host-mode-test-'))

// `webOperator` is what Vite bakes for import.meta.env.VITE_VARIC_WEB_OPERATOR: `undefined`
// when the build arg is unset (every build today), else the literal string it was given.
const load = async (src, name, webOperator) => {
  const file = join(out, name)
  const define = { 'import.meta.env.VITE_VARIC_WEB_OPERATOR': webOperator === undefined ? 'undefined' : JSON.stringify(webOperator) }
  writeFileSync(file, transformSync(readFileSync(join(here, src), 'utf8'), { loader: 'ts', format: 'esm', define }).code)
  return import(file)
}

const { isLocalProject, isLocalDesktopRunner, isDistributionOnlyHost, isWebOperatorHost,
  isCloudWindowHost, isAppBackendHost, isFixedUserHost } =
  await load('../src/utils/runnerStatus.ts', 'runnerStatus.mjs')

// The three shapes a page can be loaded in. The backend inside the desktop app marks every
// page it serves (core/desktop_spa.py), bridge or not; the shell names its backend.
const HOSTED = {}
const CLOUD_WINDOW = { varicCloudWindow: true }
const DESKTOP = { varic: { backend: 'django' }, __VARIC_API_BASE__: '', __VARIC_FIXED_USER__: true }
const DESKTOP_BROWSER = { __VARIC_API_BASE__: '', __VARIC_FIXED_USER__: true }

// node --test has no `window`; these install/remove a minimal one so the two
// host-facts can be asked about a real browser-shaped global.
const withWindow = (props, fn) => {
  const had = 'window' in globalThis
  const prev = globalThis.window
  globalThis.window = props
  try { return fn() } finally { if (had) globalThis.window = prev; else delete globalThis.window }
}

test('isLocalProject is a pure project-fact', () => {
  assert.equal(isLocalProject('local'), true)
  assert.equal(isLocalProject('cloud'), false)
  assert.equal(isLocalProject(undefined), false)
})

test('isAppBackendHost: the desktop app, with or without the Electron bridge', () => {
  assert.equal(isAppBackendHost(), false, 'no window at all')
  withWindow(HOSTED, () => assert.equal(isAppBackendHost(), false))
  withWindow(CLOUD_WINDOW, () => assert.equal(isAppBackendHost(), false))
  withWindow(DESKTOP, () => assert.equal(isAppBackendHost(), true))
  // What the browser E2E harness drives: the app's backend serving an ordinary browser.
  withWindow(DESKTOP_BROWSER, () => assert.equal(isAppBackendHost(), true))
})

test('the web placeholder fires for a local project on the hosted web, and only there', () => {
  const placeholder = () => isLocalProject('local') && !isAppBackendHost()
  withWindow(HOSTED, () => assert.equal(placeholder(), true))
  withWindow(CLOUD_WINDOW, () => assert.equal(placeholder(), true))
  withWindow(DESKTOP, () => assert.equal(placeholder(), false))
  withWindow(DESKTOP_BROWSER, () => assert.equal(placeholder(), false, 'placeholder must NOT fire'))
})

test('isLocalDesktopRunner needs the real Electron bridge', () => {
  assert.equal(isLocalDesktopRunner('local'), false, 'no window at all')
  withWindow(HOSTED, () => assert.equal(isLocalDesktopRunner('local'), false))
  withWindow(DESKTOP_BROWSER, () => assert.equal(isLocalDesktopRunner('local'), false))
  withWindow(DESKTOP, () => {
    assert.equal(isLocalDesktopRunner('local'), true)
    assert.equal(isLocalDesktopRunner('cloud'), false)
    assert.equal(isLocalDesktopRunner(undefined), false)
  })
})

// ─── the desktop-only pivot: who gets sent to the download page ─────────────────
// isDistributionOnlyHost is the gate the whole web deployment hangs on (RequireDesktopApp).

test('the cloud web build is distribution-only', () => {
  // No Electron bridge and no injected API base: nginx served this bundle.
  withWindow({}, () => {
    assert.equal(isDistributionOnlyHost(), true)
  })
})

test('the desktop app operates projects, so it is never distribution-only', () => {
  withWindow(DESKTOP, () => {
    assert.equal(isDistributionOnlyHost(), false)
  })
})

test('a plain browser on the desktop app\'s backend is NOT distribution-only', () => {
  // The E2E harnesses drive exactly this shape — no window.varic anywhere — so keying the
  // gate on the Electron bridge would send every one of them to /get-varic.
  withWindow(DESKTOP_BROWSER, () => {
    assert.equal(isDistributionOnlyHost(), false)
  })
})

// ─── R445: the web-operator build flag ──────────────────────────────────────────
// A self-hosted server has no desktop app in front of it, so the browser IS the operator.
// VITE_VARIC_WEB_OPERATOR=1 at build time lifts the distribution-only gate — and nothing
// else: it is not the desktop app, so a LOCAL project still gets the web placeholder.

const operator = await load('../src/utils/runnerStatus.ts', 'runnerStatus.operator.mjs', '1')
const blankArg = await load('../src/utils/runnerStatus.ts', 'runnerStatus.blank.mjs', '')

test('R445: a web-operator build is not distribution-only', () => {
  withWindow({}, () => {
    assert.equal(operator.isDistributionOnlyHost(), false)
  })
})

test('R445: the flag does not make the web build the desktop app', () => {
  withWindow({}, () => {
    assert.equal(operator.isAppBackendHost(), false)
    assert.equal(operator.isLocalProject('local') && !operator.isAppBackendHost(), true, 'local placeholder still fires')
    assert.equal(operator.isLocalDesktopRunner('local'), false)
  })
})

test('R445: an unset or empty flag behaves exactly as today', () => {
  // A dev server started with the variable empty sees ''; only the exact string '1' turns
  // the operator on.
  for (const mod of [blankArg, { isDistributionOnlyHost }]) {
    withWindow({}, () => assert.equal(mod.isDistributionOnlyHost(), true))
    withWindow(DESKTOP_BROWSER, () => assert.equal(mod.isDistributionOnlyHost(), false))
    withWindow(DESKTOP, () => assert.equal(mod.isDistributionOnlyHost(), false))
  }
})

test('R445: isWebOperatorHost answers the build flag (the cloud window, below, is the one other way in)', () => {
  withWindow({}, () => {
    assert.equal(operator.isWebOperatorHost(), true)
    assert.equal(blankArg.isWebOperatorHost(), false)
  })
  // The desktop app is not a web-operator build: /get-varic keeps its page there.
  withWindow(DESKTOP, () => assert.equal(blankArg.isWebOperatorHost(), false))
})

// ─── R450: the same switch at run time ───────────────────────────────────────────
// varic.ai and a self-host run ONE web image, so the flag is read from /config.js, which the
// image's nginx entrypoint writes from VARIC_WEB_OPERATOR. It moves exactly what the build
// flag moves.

test('R450: /config.js webOperator lifts the gate on an ordinary build, and only the exact boolean', () => {
  withWindow({ __VARIC_CONFIG__: { webOperator: true } }, () => {
    assert.equal(isWebOperatorHost(), true)
    assert.equal(isDistributionOnlyHost(), false)
    assert.equal(isAppBackendHost(), false, 'not the desktop app')
  })
  for (const cfg of [undefined, {}, { webOperator: false }, { webOperator: 'true' }, { webOperator: 1 }, null]) {
    withWindow({ __VARIC_CONFIG__: cfg }, () => {
      assert.equal(isWebOperatorHost(), false, JSON.stringify(cfg))
      assert.equal(isDistributionOnlyHost(), true, JSON.stringify(cfg))
    })
  }
})

test('R450: the default /config.js every dist ships says varic.ai, not self-host', () => {
  const win = {}
  new Function('window', readFileSync(join(here, '../public/config.js'), 'utf8'))(win)
  assert.deepEqual(win.__VARIC_CONFIG__, { webOperator: false })
  const html = readFileSync(join(here, '../index.html'), 'utf8')
  // A plain classic script (no async, defer or type=module) runs while the page parses, so before
  // the app's module bundle, which is deferred, wherever the tag sits.
  assert.ok(html.includes('<script src="/config.js"></script>'), 'config is a blocking classic script')
})

test('R445: /get-varic redirects into the app on a web-operator build', async () => {
  const { readFileSync } = await import('node:fs')
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  assert.match(app, /path="\/get-varic"[\s\S]*?isWebOperatorHost\(\) \? <Navigate to="\/devtools" replace \/> : <GetVaricPage \/>/)
})

// ─── the desktop app's cloud window ──────────────────────────────────────────────
// The desktop app shows cloud projects in a second window that loads THIS hosted
// bundle (apps/desktop/lib/cloudwindow.js). Its preload sets one inert marker,
// `window.varicCloudWindow === true`, and nothing else: no bridge, no API base. A page carrying
// it is treated EXACTLY as a web-operator build is — the browser is the operator — and as
// nothing more. The marker decides what the page offers; it is not a security boundary (any
// page script can set it, and all it unlocks is screens the signed-in user's own session
// already answers for).

test('cloud window: the marker lifts the distribution-only gate on an ordinary hosted build', () => {
  for (const mod of [blankArg, { isDistributionOnlyHost, isWebOperatorHost }]) {
    withWindow({ varicCloudWindow: true }, () => {
      assert.equal(mod.isDistributionOnlyHost(), false)
      assert.equal(mod.isWebOperatorHost(), true, '/get-varic folds into the app, as on a web-operator build')
    })
  }
})

test('cloud window: only the exact boolean counts', () => {
  for (const marker of [undefined, false, 'true', 1, {}, null]) {
    withWindow({ varicCloudWindow: marker }, () => {
      assert.equal(isCloudWindowHost(), false, String(marker))
      assert.equal(isDistributionOnlyHost(), true, String(marker))
    })
  }
  withWindow({ varicCloudWindow: true }, () => assert.equal(isCloudWindowHost(), true))
})

test('cloud window: the marker does NOT make the hosted page the desktop app', () => {
  withWindow(CLOUD_WINDOW, () => {
    assert.equal(isAppBackendHost(), false)
    assert.equal(isFixedUserHost(), false, 'sign-out stays a real act')
    assert.equal(isLocalDesktopRunner('local'), false, 'no bridge: nothing may call window.varic')
    assert.equal(isLocalProject('local') && !isAppBackendHost(), true, 'a project on someone\'s computer keeps the web placeholder')
  })
})

test('the host-2 predicates are gone, not left as constants', () => {
  const src = readFileSync(join(here, '../src/utils/runnerStatus.ts'), 'utf8')
  for (const gone of ['isDesktopStack', 'isDesktopHost', 'isOrchestratorServed', 'isCloudProject', 'CLOUD_ID_OFFSET']) {
    assert.equal(src.includes(gone), false, gone)
  }
})

test('cloud window: the marker and the build flag are the same switch, so they unlock the same routes', () => {
  // ONE clause, in isWebOperatorHost — the two things that read it are the two the flag moves.
  const src = readFileSync(join(here, '../src/utils/runnerStatus.ts'), 'utf8')
  assert.match(src, /export function isWebOperatorHost\(\): boolean \{\s*return import\.meta\.env\.VITE_VARIC_WEB_OPERATOR === '1' \|\| isWebOperatorConfig\(\) \|\| isCloudWindowHost\(\)\s*\}/)
  assert.equal(src.match(/isCloudWindowHost\(\)/g).length, 2, 'declared once, read once')
  withWindow({}, () => assert.equal(isCloudWindowHost(), false))
})
