// Copy link on a pending invite (R444): an admin copies it; a non-admin's roster carries no
// url, so nothing renders. On plain-http self-host there is no navigator.clipboard at all,
// so the fallback (a selected read-only field) is the expected path, not an edge case.
// Real component through the real @varic/ui, rendered to markup.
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
const SRC = join(here, '../src/pages/DevToolsPage/TeamTab/CopyInviteLink.tsx')
const out = join(mkdtempSync(join(tmpdir(), 'copy-invite-link-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h, Fragment } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { CopyInviteLink, CopyInviteLinkView, copyLink } from '${SRC}'
      const both = (button, fallback) => h(Fragment, null, button, fallback)
      const render = el => renderToStaticMarkup(h(UIProvider, null, el))
      export const live = props => render(h(CopyInviteLink, props, both))
      export const view = props => render(h(CopyInviteLinkView, { onCopy() {}, announce: '', ...props }, both))
      export const empty = () => render(null)
      export const row = props => render(h(CopyInviteLink, props, (b, f) => h('p', null, 'row', b, f)))
      export { copyLink }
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
})
const { live, view, empty, row, copyLink } = createRequire(import.meta.url)(out)

const URL_ = 'https://varic.test/invite/tok-123'
const EMAIL = 'ana@acme.com'

test('an admin sees one Copy link button, labelled for the row, and never the raw url', () => {
  const markup = live({ url: URL_, email: EMAIL })
  assert.match(markup, /<button[^>]*aria-label="Copy invite link for ana@acme.com"/)
  assert.match(markup, />Copy link</)
  assert.doesNotMatch(markup, /tok-123/)
  assert.match(markup, /role="status"[^>]*aria-live="polite"|aria-live="polite"[^>]*role="status"/)
})

test('a non-admin (no url on the wire) gets nothing at all', () => {
  assert.equal(live({ url: null, email: EMAIL }), empty())
  assert.equal(live({ url: undefined, email: EMAIL }), empty())
  assert.doesNotMatch(live({ url: null, email: EMAIL }), /Copy link|<button/)
})

test('without a url the row itself still renders — only the copy affordance is withheld', () => {
  assert.match(row({ url: null, email: EMAIL }), /<p>row<\/p>/)
})

test('after a copy the button says Copied and the live region announces it', () => {
  const markup = view({ url: URL_, email: EMAIL, copied: true, failed: false, announce: `Invite link for ${EMAIL} copied.` })
  assert.match(markup, />Copied</)
  assert.doesNotMatch(markup, />Copy link</)
  assert.match(markup, /Invite link for ana@acme.com copied\./)
  assert.doesNotMatch(markup, /<input/)
})

test('when the clipboard is blocked the link is shown in a read-only field to copy by hand', () => {
  const markup = view({ url: URL_, email: EMAIL, copied: false, failed: true })
  assert.match(markup, />Copy link</)
  const input = markup.match(/<input[^>]*>/)?.[0] ?? ''
  assert.match(input, /readonly=""/)
  assert.match(input, /value="https:\/\/varic\.test\/invite\/tok-123"/)
  assert.match(input, /aria-label="Invite link for ana@acme.com"/)
  assert.match(markup, /Copy this link manually/)
})

test('copyLink: no clipboard (plain http) and a rejected write both fall back; a write copies', async () => {
  assert.equal(await copyLink(URL_, undefined), false)
  assert.equal(await copyLink(URL_, { writeText: () => Promise.reject(new Error('denied')) }), false)
  const wrote = []
  assert.equal(await copyLink(URL_, { writeText: t => { wrote.push(t); return Promise.resolve() } }), true)
  assert.deepEqual(wrote, [URL_])
})
