// The "Workstream name" field starts EMPTY with the suggested name as its placeholder. It used to
// start with the suggestion as its value plus a select-on-focus; autoFocus spent that select at
// open, the user's click into the focused field moved the caret, and typing appended:
// "Untitled Workstream 1Add subtract". An empty Create still names it "Untitled Workstream N".
// The real modal, rendered to markup with @varic/ui stubbed to plain elements so the props and
// the Create handler can be read back without a DOM.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { build } = createRequire(import.meta.url)('esbuild')
const SRC = join(here, '../src/pages/DevToolsPage/Home/CreateStreamModal.tsx')
const out = join(mkdtempSync(join(tmpdir(), 'create-stream-')), 'bundle.cjs')

const STUBS = {
  ui: `
    import { createElement as h } from 'react'
    export const seen = { input: null, buttons: [] }
    const pass = ({ children }) => h('div', null, children)
    export const Box = pass, Flex = pass, Text = pass
    export const toaster = { create() {} }
    export const Radio = () => null, Select = () => null, Skeleton = () => null, Switch = () => null
    export const Modal = Object.assign(pass, { Body: pass })
    export const Input = props => { seen.input = props; return h('input', { value: props.value, placeholder: props.placeholder, readOnly: true }) }
    export const Button = props => { seen.buttons.push(props); return h('button', null, props.children) }`,
  icons: 'export const GitBranch = () => null, GitMerge = () => null, GitPullRequest = () => null',
  branch: 'export const TargetBranchSelect = () => null',
  services: `export const created = []
    export const devtoolsService = { createStream: (...a) => { created.push(a); return Promise.resolve({ id: 9 }) } }`,
}

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { CreateStreamModal } from '${SRC}'
      export { seen } from '@varic/ui'
      export { created } from 'services-stub'
      export const render = streams => renderToStaticMarkup(h(CreateStreamModal, { projectId: 3, streams, onClose() {}, onCreated() {} }))
    `,
    resolveDir: here,
    loader: 'tsx',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"' },
  plugins: [{
    name: 'stubs',
    setup(b) {
      const to = key => () => ({ path: key, namespace: 'stub' })
      b.onResolve({ filter: /^@varic\/ui$/ }, to('ui'))
      b.onResolve({ filter: /^@varic\/ui\/icons$/ }, to('icons'))
      b.onResolve({ filter: /TargetBranchSelect$/ }, to('branch'))
      b.onResolve({ filter: /^(\.\.\/\.\.\/\.\.\/services|services-stub)$/ }, to('services'))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, a => ({ contents: STUBS[a.path], loader: 'js', resolveDir: here }))
    },
  }],
})
const { render, seen, created } = createRequire(import.meta.url)(out)
const streams = [{ name: 'Untitled Workstream 1' }, { name: 'Checkout' }]

test('the name field starts empty with the next untitled name as its placeholder', () => {
  const markup = render(streams)
  assert.match(markup, /<input placeholder="Untitled Workstream 2"[^>]* value=""/)
  assert.equal(seen.input.value, '')
  assert.equal(seen.input.onFocus, undefined, 'a select-on-focus is what lost the selection')
})

test('an empty Create still names the workstream Untitled Workstream N', async () => {
  seen.buttons = []
  render(streams)
  seen.buttons.find(b => b.children === 'Create workstream').onClick()
  await new Promise(r => setImmediate(r))
  assert.equal(created.length, 1)
  assert.deepEqual(created[0].slice(0, 2), ['Untitled Workstream 2', 3])
})

test('every workstream is created to be built by chatting, with no choice to make', () => {
  assert.equal(created[0][6], true)
  assert.doesNotMatch(render(streams), /Build by chatting|preview\)/)
})
