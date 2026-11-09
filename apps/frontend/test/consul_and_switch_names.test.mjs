// Two findings from the testing agents' phase 6 trial (2026-11-01), as a user meets them:
//
//   A. "Ask the consul" right after a turn showed NOTHING — no consul card, no error. Its card
//      and its error went to the chat's local list, which is hidden while the just-finished
//      turn's buffer is what the screen shows. They now go to whichever list is on screen.
//   B. The New agent form's Permissions switches had no accessible name (the row's label sits
//      beside the switch, not inside it), so "Run commands" could not be found or toggled by
//      name. Switch now puts `aria-label` on its input.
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
const UI = join(here, '../../../packages/ui/src')
const CHAT = join(here, '../src/pages/DevToolsPage/ChatTab')
const out = join(mkdtempSync(join(tmpdir(), 'consul-switch-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { Switch } from '${UI}/components/Switch'
      import { useMessageActions } from '${CHAT}/sendPipeline'
      export const switchHtml = props => renderToStaticMarkup(h(UIProvider, null, h(Switch, props)))
      export function actions(args) {
        let got
        function Probe() { got = useMessageActions(args); return null }
        renderToStaticMarkup(h(Probe))
        return got
      }
    `,
    resolveDir: here,
    loader: 'tsx',
  },
  bundle: true,
  format: 'cjs',
  platform: 'node',
  outfile: out,
  jsx: 'automatic',
  loader: { '.css': 'empty', '.svg': 'empty', '.png': 'empty' },
  logLevel: 'silent',
  define: { 'process.env.NODE_ENV': '"production"' },
  alias: { '@varic/ui/icons': `${UI}/icons.ts`, '@varic/ui': `${UI}/index.ts` },
  plugins: [{
    // The consul's stream: one chunk, then the dead-key error the trial hit.
    name: 'stub-services',
    setup(b) {
      b.onResolve({ filter: /^\.\.\/\.\.\/\.\.\/services$/ }, () => ({ path: 'services', namespace: 'stub' }))
      b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: `export const devtoolsService = {
          streamDevConsul: (_c, _p, _m, cb) => { cb.onText('Thinking'); cb.onError('Google rejected the key') },
          createMessage: () => Promise.resolve(),
        }`,
        loader: 'js',
      }))
    },
  }],
})
const { switchHtml, actions } = createRequire(import.meta.url)(out)

function consul(bufferWins) {
  const buffer = { messages: [{ role: 'user', content: 'hi' }, { role: 'assistant', content: 'ok' }] }
  let local = [], bumps = 0
  const a = actions({
    projectId: 1, streamId: null, readOnly: false, isRecording: false, isTranscribing: false,
    loading: false, messagesLoading: false, extracting: false, displayMessages: buffer.messages,
    conversationId: 'c1', activeConvKey: 'c1', bufferWins,
    getBuffer: () => buffer, bumpBuffer: () => { bumps++ },
    startExtract: () => {}, onTicketsCreated: () => {}, refreshConversations: () => {},
    councilLoading: false, setCouncilLoading: () => {},
    setMessages: fn => { local = fn(local) }, sendMessage: () => {}, rePin: () => {},
  })
  a.handleInvokeDevConsul()
  return { onScreen: bufferWins ? buffer.messages : local, buffer: buffer.messages, local, bumps }
}

test('right after a turn (buffer on screen) the consul card and its error show', () => {
  const r = consul(true)
  assert.deepEqual(r.onScreen.slice(2), [
    { role: 'dev-consul', content: 'Thinking' },
    { role: 'error', content: 'Google rejected the key' },
  ])
  assert.equal(r.local.length, 0)
  assert.ok(r.bumps > 0, 'the buffer change repaints')
})

test('on a conversation loaded from the server the consul still writes to the local list', () => {
  const r = consul(false)
  assert.deepEqual(r.onScreen.map(m => m.role), ['dev-consul', 'error'])
  assert.equal(r.buffer.length, 2)
})

test('a Switch with aria-label is a named switch: the name is on the input', () => {
  const html = switchHtml({ 'aria-label': 'Run commands', checked: false })
  const input = html.match(/<input[^>]*>/)[0]
  assert.match(input, /role="switch"/)
  assert.match(input, /aria-label="Run commands"/)
})
