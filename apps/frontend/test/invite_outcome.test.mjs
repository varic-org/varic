// Add people reports why each address was not sent (R79): one group per reason, in a
// fixed order, never the old blanket "already a member". Real component through the real
// @varic/ui, rendered to markup.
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
const SRC = join(here, '../src/pages/DevToolsPage/TeamTab/InviteOutcome.tsx')
const out = join(mkdtempSync(join(tmpdir(), 'invite-outcome-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { InviteOutcome } from '${SRC}'
      export const render = batch =>
        renderToStaticMarkup(h(UIProvider, null, h(InviteOutcome, { batch, emailEnabled: true })))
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
const { render } = createRequire(import.meta.url)(out)

const invite = email => ({
  id: email.length,
  email,
  invited_by: 'owner',
  created_at: '',
  expires_at: '',
  expired: false,
  invite_url: `https://varic.test/invite/${email}`,
})
const text = markup => markup.replace(/<style[^>]*>[\s\S]*?<\/style>/g, ' ').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')

test('a mixed batch counts what was sent and groups the rest by reason, in order', () => {
  const t = text(
    render({
      invited: [invite('ok@acme.com')],
      skipped: [
        { email: 'm@acme.com', reason: 'already_member' },
        { email: 'p@acme.com', reason: 'already_invited' },
        { email: 'bad', reason: 'invalid_email' },
        { email: 'q@acme.com', reason: 'daily_limit' },
        { email: 'r@acme.com', reason: 'recently_invited' },
        { email: 'x@acme.com', reason: 'something_new' },
      ],
    }),
  )
  assert.match(t, /Invited 1 person\. 6 not sent\./)
  const order = [
    'Not a valid email address (1) bad',
    'Daily invite limit reached — try again tomorrow (1) q@acme.com',
    'Invited recently — try again in an hour (1) r@acme.com',
    'Already invited — their earlier link still works (1) p@acme.com',
    'Already in this workspace (1) m@acme.com',
    'Not sent (1) x@acme.com',
  ].map(s => t.indexOf(s))
  assert.ok(order.every(i => i >= 0), t)
  assert.deepEqual([...order].sort((a, b) => a - b), order)
  assert.doesNotMatch(t, /already a member|Skipped:/)
})

test('nobody invited, only harmless skips: neutral tone', () => {
  const markup = render({
    invited: [],
    skipped: [{ email: 'm@acme.com', reason: 'already_member' }],
  })
  assert.match(text(markup), /Nobody was invited\. Already in this workspace \(1\) m@acme\.com/)
  assert.match(markup, /data-tone="neutral"/)
})

test('nobody invited because of a real problem: warning tone', () => {
  const markup = render({ invited: [], skipped: [{ email: 'q@acme.com', reason: 'daily_limit' }] })
  assert.match(markup, /data-tone="warning"/)
})

test('people invited: success tone and their copy links', () => {
  const markup = render({ invited: [invite('a@acme.com'), invite('b@acme.com')], skipped: [] })
  assert.match(markup, /data-tone="success"/)
  assert.match(text(markup), /Invited 2 people\./)
  assert.doesNotMatch(text(markup), /not sent/)
  assert.match(markup, /aria-label="Copy invite link for b@acme.com"/)
})
