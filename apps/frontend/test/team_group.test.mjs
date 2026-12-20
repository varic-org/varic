// The switcher's team group on the desktop app (components/WorkspaceSwitcher/teamGroup.tsx): what
// it draws for each answer the shell gives about the team server.
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, text, walk } from '../test-support/hook_runtime.mjs'

const { teamGroupKind } = await load(fileURLToPath(new URL('../src/components/WorkspaceSwitcher/teamGroup.tsx', import.meta.url)))
const list = (state, ever = false, workspaces = []) => ({ origin: 'https://app.varic.ai', host: 'app.varic.ai', state, ever, email: '', workspaces })

test('still asking: a placeholder; no server, or never signed in to it: one way in', () => {
  assert.equal(teamGroupKind(undefined), 'loading')
  assert.equal(teamGroupKind(list('none', true)), 'join')
  assert.equal(teamGroupKind(list('out')), 'join')
  assert.equal(teamGroupKind(list('unreachable')), 'join')
})

test('signed in: the rows, even none; signed in before: sign in again, or unreachable', () => {
  assert.equal(teamGroupKind(list('in')), 'rows')
  assert.equal(teamGroupKind(list('in', false, [{ id: 1, name: 'Acme', slug: 'acme', active: true, invited: false }])), 'rows')
  assert.equal(teamGroupKind(list('out', true)), 'signed-out')
  assert.equal(teamGroupKind(list('unreachable', true)), 'unreachable')
})

const { TeamGroup } = await load(fileURLToPath(new URL('../src/components/WorkspaceSwitcher/teamGroup.tsx', import.meta.url)), {
  '../WorkspaceKind': { Place: function Place() {}, placeText: (kind, host) => (host ? `Cloud · ${host}` : 'Cloud') } })
const group = (l, more = {}) => TeamGroup({ list: l, onOpen() {}, onSignIn() {}, onRetry() {}, onSetUp() {}, ...more })

test('the group is named Cloud, with its server once there is one to name', () => {
  assert.equal(group(undefined).props['aria-label'], 'Cloud')
  assert.equal(group(list('out')).props['aria-label'], 'Cloud', 'never signed in: no server named')
  assert.equal(group(list('in')).props['aria-label'], 'Cloud · app.varic.ai')
  assert.equal(group(list('out', true)).props['aria-label'], 'Cloud · app.varic.ai')
})

test('never signed in: "Set up or join…"; signed out: sign in again', () => {
  let opened = 0
  const item = (tree, value) => [...walk(tree)].find(n => n.props.value === value)
  const row = item(group(list('out'), { onSetUp: () => { opened += 1 } }), 'team-set-up')
  assert.equal(text(row), 'Set up or join…')
  row.props.onSelect()
  assert.equal(opened, 1)
  assert.equal(text(item(group(list('out', true)), 'team-sign-in')), 'Sign in to see your workspaces')
})
