// The desktop app's cloud window, before first paint (`index.html`'s inline script).
//
// The hosted page is laid over the app's own window, so two things must be true before
// anything is painted: it is in the look the local page was in (`vt` / `vp`, kept in the
// hosted origin's storage and stripped from the URL), and under the create wizard
// (`?new=1`) the document is transparent so the app's list shows through.
//
// THE REAL SCRIPT RUNS HERE: it is cut out of index.html and executed against a stand-in
// window. This is not a source assertion.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'

const here = dirname(fileURLToPath(import.meta.url))
const read = (rel) => readFileSync(join(here, rel), 'utf8')
const html = read('../index.html')
const SCRIPT = html.match(/<script>([\s\S]*?)<\/script>/)[1]

function boot(href, { marker = true, stored = {}, storage = true, classes = [] } = {}) {
  const url = new URL(href, 'https://app.example.invalid')
  const set = new Set(classes)
  const attrs = {}
  const store = { ...stored }
  const replaced = []
  const root = {
    classList: { add: (...c) => c.forEach(x => set.add(x)), remove: (...c) => c.forEach(x => set.delete(x)) },
    setAttribute: (k, v) => { attrs[k] = v },
    style: {},
  }
  const localStorage = storage
    ? { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v } }
    : { getItem: () => { throw new Error('denied') }, setItem: () => { throw new Error('denied') } }
  const window = marker ? { varicCloudWindow: true } : {}
  vm.runInNewContext(SCRIPT, {
    window, document: { documentElement: root }, URL, localStorage,
    location: { href: url.href },
    history: { state: { k: 1 }, replaceState: (state, _t, to) => replaced.push([state, to]) },
  })
  return { classes: [...set].sort(), attrs, store, replaced, scheme: root.style.colorScheme }
}

test('it runs before anything is painted: inline, in <head>, ahead of the app', () => {
  const head = html.slice(0, html.indexOf('</head>'))
  assert.ok(head.includes('<script>'), 'the check left <head>: the first frame is painted without it')
  assert.ok(html.indexOf('<script>') < html.indexOf('<script type="module"'))
})

test('outside the cloud window nothing is read, applied or stripped', () => {
  const r = boot('/devtools/projects?new=1&vt=dark&vp=iris', { marker: false })
  assert.deepEqual(r, { classes: [], attrs: {}, store: {}, replaced: [], scheme: undefined })
})

test('vt and vp set the look, are kept in this origin\'s storage, and leave the URL', () => {
  const r = boot('/devtools?project_id=41&vt=dark&vp=iris#x', { classes: ['light'] })
  assert.deepEqual(r.classes, ['dark'])
  assert.equal(r.scheme, 'dark')
  assert.deepEqual(r.attrs, { 'data-palette': 'iris' })
  assert.deepEqual(r.store, { 'varic-theme': 'dark', 'varic-palette': 'iris' })
  // Stripped in place, keeping the rest of the address and the history entry's state.
  assert.deepEqual(r.replaced, [[{ k: 1 }, '/devtools?project_id=41#x']])
})

test('light and classic are asked for the same way', () => {
  const r = boot('/login?vt=light&vp=classic', { stored: { 'varic-theme': 'dark', 'varic-palette': 'iris' }, classes: ['dark'] })
  assert.deepEqual(r.classes, ['light'])
  assert.deepEqual(r.attrs, { 'data-palette': 'classic' })
  assert.deepEqual(r.store, { 'varic-theme': 'light', 'varic-palette': 'classic' })
  assert.deepEqual(r.replaced, [[{ k: 1 }, '/login']])
})

test('a page opened without them keeps the look it was last handed', () => {
  // A full reload on the hosted side (its own sign-in redirect) carries no parameters.
  const r = boot('/devtools?project_id=41', { stored: { 'varic-theme': 'dark', 'varic-palette': 'iris' } })
  assert.deepEqual(r.classes, ['dark'])
  assert.deepEqual(r.attrs, { 'data-palette': 'iris' })
  assert.deepEqual(r.replaced, [], 'nothing to strip, so the address is not rewritten')
})

test('a value it does not know is ignored and still stripped; the palette stays the page\'s own', () => {
  const r = boot('/devtools/projects?vt=neon&vp=%22%3E', { stored: { 'varic-theme': 'light' } })
  assert.deepEqual(r.classes, ['light'])
  assert.deepEqual(r.attrs, {}, 'nothing asked or stored: the markup\'s palette is left alone')
  assert.deepEqual(r.store, { 'varic-theme': 'light' })
  assert.deepEqual(r.replaced, [[{ k: 1 }, '/devtools/projects']])
})

test('a plain browser is Iris from the markup alone; the cloud window still gets the palette it asked for', () => {
  // On the element itself, not from a script: no flash, and it holds with storage refused.
  assert.match(html, /<html\b[^>]*\sdata-palette="iris"/)
  assert.deepEqual(boot('/login?vp=classic', { marker: false, storage: false }).attrs, {}, 'no script is involved in a browser')
  assert.deepEqual(boot('/login?vt=light&vp=classic').attrs, { 'data-palette': 'classic' })
  assert.deepEqual(boot('/login', { stored: { 'varic-palette': 'classic' } }).attrs, { 'data-palette': 'classic' })
})

test('storage that refuses does not stop the asked look applying', () => {
  const r = boot('/devtools/projects?new=1&vt=dark&vp=iris', { storage: false })
  assert.deepEqual(r.classes, ['dark', 'varic-wizard-only'])
  assert.deepEqual(r.attrs, { 'data-palette': 'iris' })
})

test('only the create wizard is transparent; every other hosted page stays opaque', () => {
  assert.ok(boot('/devtools/projects?new=1&vt=light').classes.includes('varic-wizard-only'))
  assert.deepEqual(boot('/devtools/projects?new=1&vt=light').replaced, [[{ k: 1 }, '/devtools/projects?new=1']])
  for (const path of ['/devtools/projects', '/devtools/projects?new=0', '/devtools?project_id=41&new=1', '/login?next=%2Fdevtools%2Fprojects%3Fnew%3D1']) {
    assert.ok(!boot(path).classes.includes('varic-wizard-only'), path)
  }
})

test('the class is what makes the document transparent, and the page holds it only while the wizard is the page', () => {
  const css = read('../src/styles/globals.css')
  assert.match(css, /html\.varic-wizard-only,\s*html\.varic-wizard-only body,\s*html\.varic-wizard-only #root \{\s*background: transparent !important;/)
  const page = read('../src/pages/ProjectsPage.tsx')
  assert.match(page, /classList\.toggle\(WIZARD_ONLY_CLASS, cloudCreate\)\s*return \(\) => document\.documentElement\.classList\.remove\(WIZARD_ONLY_CLASS\)/)
  // No nav and no page shell of its own behind the wizard.
  assert.match(page, /if \(cloudCreate\) return wizard\n\n\s*const Frame = embedded \? EmbeddedFrame : PageShellSimple\n\s*return \(\s*<Frame>/)
  // …and the route hands the wizard ask to the page alone, not to the workspace shell.
  assert.match(read('../src/App.tsx'), /isCloudCreateAsk\(search, isCloudWindowHost\(\)\) \? <ProjectsPage \/> : <DevToolsPage \/>/)
  assert.match(read('../src/utils/cloudProjects.ts'), /WIZARD_ONLY_CLASS = 'varic-wizard-only'/)
})
