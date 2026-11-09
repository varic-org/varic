// A "Connect Claude" button that does nothing is never drawn. A Claude-plan connect whose machine
// has no one-click sign-in (`ConnTransport.start` absent — no desktop shell, or one too old for
// the workspace's sign-in) offers its token field alone (`ConnectDialog`).
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const src = (rel) => fileURLToPath(new URL(`../src/${rel}`, import.meta.url))

const registry = await loadTs('../src/providers/registry.ts')
const { ConnectDialog } = await load(src('components/ConnectProvider/ConnectDialog.tsx'), { '../../providers/registry': registry })
const { useSavedTarget } = await load(src('components/ConnectProvider/target.ts'), {
  '../../providers/registry': registry,
  '../../utils/apiError': await loadTs('../src/utils/apiError.ts'),
})


// The REAL seam (`useSavedTarget`), not a hand-built transport: on this computer the shell signs
// in for a project and for the workspace (just me), each on its own IPC; on hosted there is no
// shell, so no sign-in at all.
const target = (scope) => mount(s => useSavedTarget(s, { enabled: false }), scope).tree
const noop = () => {}
// The dialog at Claude's plan, on this machine's line, over `t`.
const plan = (t) => mount(ConnectDialog, { def: registry.providerDef('anthropic'), workspace: 'Acme', onClose: noop, onDone: noop,
  start: { who: 'mine', how: 'subscription', replace: false },
  lines: [{ h: { who: 'mine', label: 'Only me', target: t, personal: true, server: { workspaceId: 3 }, locked: '', stale: '', unknown: false },
    ways: ['api_key', 'subscription'], server: '' }] }).tree
const oneClick = (scope) => all(plan(target(scope)), 'Button', /^Sign in|Connect|Log in/).length > 0 && all(plan(target(scope)), 'PasswordInput').length === 0

test("the saved target's plan lane: one click for a project and for the workspace on this computer", async () => {
  const calls = []
  window.varic = {
    generateSubscriptionToken: (id) => { calls.push(['project', id]); return Promise.resolve({ ok: true }) },
    cancelSubscriptionToken: (id) => { calls.push(['cancel project', id]) },
    generateWorkspaceSubscriptionToken: (id) => { calls.push(['workspace', id]); return Promise.resolve({ ok: true }) },
    cancelWorkspaceSubscriptionToken: (id) => { calls.push(['cancel workspace', id]) },
  }
  try {
    assert.equal(oneClick({ workspaceId: 3 }), true)
    assert.equal(oneClick({ projectId: 7 }), true)
    const lane = target({ workspaceId: 3 }).transport('subscription')
    assert.deepEqual(await lane.start(), { ok: true })
    lane.clear()
    assert.deepEqual(calls, [['workspace', 3], ['cancel workspace', 3]])
  } finally { delete window.varic }
})

test("the workspace's plan lane has no sign-in without the shell (hosted), nor on a shell without the IPC", () => {
  assert.equal(target({ workspaceId: 3 }).transport('subscription').start, undefined)
  assert.equal(oneClick({ workspaceId: 3 }), false)
  window.varic = { generateSubscriptionToken: () => Promise.resolve({ ok: true }), cancelSubscriptionToken: noop }
  try {
    assert.equal(oneClick({ workspaceId: 3 }), false)
  } finally { delete window.varic }
})

test('without one-click the dialog offers the token field and no sign-in button', () => {
  const tree = plan({ transport: () => ({ reject: () => null }) })
  assert.equal(all(tree, 'PasswordInput').length, 1)
  assert.equal(all(tree, 'Button', /^Sign in|Connect|Log in/).length, 0)
})

test('with one-click the sign-in button is there, and no token field', () => {
  const tree = plan({ transport: () => ({ reject: () => null, start: () => Promise.resolve({ ok: true }) }) })
  assert.equal(all(tree, 'PasswordInput').length, 0)
  assert.equal(all(tree, 'Button').filter(b => !/^(Cancel|Back)$/.test(b.props.children)).length, 1)
})
