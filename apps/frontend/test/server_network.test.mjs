// Settings › About for workspace admins (R797 §8, §9): the public IPs to give IT and the private
// network allowlist the operator set in each server's config. Real components through the real @varic/ui, rendered to markup.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { build } = createRequire(import.meta.url)('esbuild')
const UI = join(here, '../../../packages/ui/src')
const SRC = join(here, '../src')
const SETTINGS = join(SRC, 'pages/DevToolsPage/WorkspaceSettings')
const out = join(mkdtempSync(join(tmpdir(), 'server-network-')), 'bundle.cjs')

await build({
  stdin: {
    contents: `
      import { renderToStaticMarkup } from 'react-dom/server'
      import { createElement as h } from 'react'
      import { UIProvider } from '${UI}/provider'
      import { ServerNetworkView } from '${SETTINGS}/ServerNetwork.tsx'
      import { CopyValueView, copyText } from '${SRC}/components/CopyValue.tsx'
      const render = el => renderToStaticMarkup(h(UIProvider, null, el))
      export const network = state => render(h(ServerNetworkView, { state, onRetry() {} }))
      export const copy = props => render(h(CopyValueView, { onCopy() {}, announce: '', copied: false, failed: false, ...props }))
      export const empty = () => render(null)
      export { copyText }
      export * from '${SETTINGS}/networkState.ts'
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
const N = createRequire(import.meta.url)(out)

const APP_LINE = 'VARIC_PUBLIC_IP=<public IP> in /etc/varic/varic.env'
const HOST_LINE = 'VARIC_PUBLIC_IP=<public IP> in /etc/varic-host/host.env'
const worker = (name, ip, extra = {}) => ({ name, ip, source: ip ? 'observed' : null, seen_at: null, config_line: HOST_LINE, ...extra })
const data = (over = {}) => ({
  allowlist: { set: true, entries: [{ cidr: '10.20.0.0/16', except: [] }, { cidr: '100.64.0.0/10', except: ['100.100.100.100', '100.100.100.200'] }], config_key: 'VARIC_PRIVATE_ALLOW' },
  app_server: { ip: '203.0.113.7', source: 'config', config_line: APP_LINE },
  workers: [worker('alpha', '198.51.100.4'), worker('beta', '198.51.100.4'), worker('gamma', '198.51.100.9')],
  ...over,
})
const ready = over => N.network({ kind: 'ready', data: data(over) })
const text = html => html.replace(/<style[^>]*>[\s\S]*?<\/style>/g, '').replace(/<[^>]+>/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&#x27;/g, "'").replace(/\s+/g, ' ')

test('set: both groups, entries with their carve-outs, how to change it, and each IP with a Copy', () => {
  const t = text(ready())
  assert.match(t, /Public IPs \(give these to IT to allowlist\)/)
  assert.match(t, /Private network allowlist/)
  assert.match(t, /App server 203\.0\.113\.7/)
  assert.match(t, /10\.20\.0\.0\/16/)
  assert.match(t, /100\.64\.0\.0\/10 except 100\.100\.100\.100, 100\.100\.100\.200/)
  assert.match(t, /Set in the server's config\. Change it there and restart both servers\./)
  assert.doesNotMatch(t, /None set/)
  const html = ready()
  assert.match(html, /aria-label="Copy App server IP"/)
  assert.match(html, /aria-label="Copy Workers · alpha, beta IP"/)
})

test('workers sharing an IP share one row; the names are in its tooltip-able label', () => {
  const t = text(ready())
  assert.match(t, /Workers · alpha, beta 198\.51\.100\.4/)
  assert.match(t, /Worker · gamma 198\.51\.100\.9/)
  assert.equal((t.match(/198\.51\.100\.4/g) ?? []).length, 1)
  assert.deepEqual(N.workerRows([worker('a', '1.1.1.1'), worker('b', null), worker('c', '1.1.1.1'), worker('d', null)]).map(r => [r.ip, r.names]),
    [['1.1.1.1', ['a', 'c']], [null, ['b', 'd']]])
})

test('not set: "Not set" and the one config line to add, with a Copy for it', () => {
  const html = ready({ app_server: { ip: null, source: null, config_line: APP_LINE }, workers: [worker('alpha', null)] })
  const t = text(html)
  assert.match(t, /App server Not set VARIC_PUBLIC_IP=<public IP> in \/etc\/varic\/varic\.env/)
  assert.match(t, /Worker · alpha Not set VARIC_PUBLIC_IP=<public IP> in \/etc\/varic-host\/host\.env/)
  assert.match(html, /aria-label="Copy App server config line"/)
  assert.deepEqual(N.splitConfigLine(APP_LINE), { line: 'VARIC_PUBLIC_IP=<public IP>', where: '/etc/varic/varic.env' })
})

test('a worker whose list differs is named, with what to do; unknown (null) or matching is not a mismatch', () => {
  const t = text(ready({ workers: [worker('alpha', null, { list_matches: false }), worker('beta', null, { list_matches: null }), worker('gamma', null, { list_matches: true })] }))
  assert.match(t, /alpha has a different list\. Set the same one on every server\./)
  assert.doesNotMatch(t, /beta has a different list/)
  assert.doesNotMatch(t, /gamma has a different list/)
})

test('no worker yet says so', () => {
  assert.match(text(ready({ workers: [] })), /No worker connected yet\./)
})

test('empty: None set, the config line and the docs page', () => {
  const html = ready({ allowlist: { set: false, entries: [], config_key: 'VARIC_PRIVATE_ALLOW' } })
  const t = text(html)
  assert.match(t, /None set\. Cloud projects reach public addresses only\./)
  assert.match(t, /VARIC_PRIVATE_ALLOW=/)
  assert.match(html, /href="https:\/\/docs\.varic\.ai\/self-host\/reach-private-tools"/)
  assert.doesNotMatch(t, /Set in the server's config/)
})

test('loading is a busy skeleton; an error says so with Try again', () => {
  assert.match(N.network({ kind: 'loading' }), /aria-busy="true"/)
  const t = text(N.network({ kind: 'error', message: "Couldn't read this server's network settings." }))
  assert.match(t, /Couldn't read this server's network settings\./)
  assert.match(t, /Try again/)
})

test('a non-admin (404) or a refusal (403) sees nothing; any other failure is an error', () => {
  assert.equal(N.network({ kind: 'hidden' }), N.empty())
  assert.deepEqual(N.failedState(404, 'x'), { kind: 'hidden' })
  assert.deepEqual(N.failedState(403, 'x'), { kind: 'hidden' })
  assert.deepEqual(N.failedState(500, 'x'), { kind: 'error', message: 'x' })
  assert.deepEqual(N.failedState(undefined, 'x'), { kind: 'error', message: 'x' })
})

test('About is offered on the web to workspace admins only, and the desktop page keeps it', () => {
  const settings = readFileSync(join(SETTINGS, 'index.tsx'), 'utf8')
  assert.match(settings, /const admin = workspace\?\.status === 'active' && \(workspace\.role === 'owner' \|\| workspace\.role === 'admin'\)/)
  assert.match(settings, /groups\.mine\s*\? \['providers', 'intelligence', 'computer', 'naming', 'about'\] : \['providers', 'intelligence', 'naming', \.\.\.\(admin \? \['about' as const\] : \[\]\)\]/)
  const about = readFileSync(join(SETTINGS, 'AboutApp.tsx'), 'utf8')
  assert.match(about, /read\('serverNetwork'\)/)
  assert.match(about, /devtoolsService\.serverNetwork\(workspaceId\)/)
})

test('CopyValue: plain http has no clipboard, so the value is shown in a read-only field to copy by hand', async () => {
  const words = { label: 'Copy App server IP', field: 'App server IP', copied: 'App server IP copied.' }
  const html = N.copy({ value: '203.0.113.7', words, failed: true })
  const input = html.match(/<input[^>]*>/)?.[0] ?? ''
  assert.match(input, /readonly=""/)
  assert.match(input, /value="203\.0\.113\.7"/)
  assert.match(input, /aria-label="App server IP"/)
  assert.match(html, /Copy this manually/)
  assert.doesNotMatch(N.copy({ value: '203.0.113.7', words }), /<input/)
  assert.match(N.copy({ value: '203.0.113.7', words, copied: true, announce: 'App server IP copied.' }), />Copied<[\s\S]*App server IP copied\./)
  assert.equal(await N.copyText('x', undefined), false)
  assert.equal(await N.copyText('x', { writeText: () => Promise.reject(new Error('denied')) }), false)
  assert.equal(await N.copyText('x', { writeText: () => Promise.resolve() }), true)
})

test('the plain-http note is the server\'s word on an address it accepted, never guessed from the URL', () => {
  const form = readFileSync(join(SRC, 'components/ConnectProvider/server/ConnectForm.tsx'), 'utf8')
  assert.match(form, /\{run\?\.http_note && <Text textStyle="caption" color="fg\.muted" mt="4px">\{run\.http_note\}<\/Text>\}/)
  assert.doesNotMatch(form, /Plain http/)
  assert.match(readFileSync(join(SRC, 'services/endpointService.ts'), 'utf8'), /http_note: res\.http_note \?\? ''/)
  assert.match(readFileSync(join(SRC, 'services/endpointTypes.ts'), 'utf8'), /^\s*http_note: string$/m)
  const tab = readFileSync(join(SRC, 'pages/DevToolsPage/IntegrationsTab/index.tsx'), 'utf8')
  assert.match(tab, /notify\(\[`\$\{saved\.name\} saved\. \$\{savedNote\(recordState\(saved\)\)\}`, saved\.note\]\.filter\(Boolean\)\.join\(' '\)\)/)
  assert.doesNotMatch(readFileSync(join(SRC, 'pages/DevToolsPage/IntegrationsTab/ByAddressForm.tsx'), 'utf8'), /Plain http/)
})
