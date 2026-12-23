// A fresh Transform / Only if… step is stored with the operation its inspector opens on, and
// Apply settles every step's button to "Applied" — the inspector never shows a choice the
// saved graph does not hold (WORKFLOWS-BUG-TRANSFORM-SHOWN-OP-NOT-SAVED).
// Run: node --test apps/frontend/test/workflow_step_defaults.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { load, mount } from '../test-support/hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkflowsTab/', import.meta.url))
// The real layout library: a template is laid out as it is built.
const dagre = createRequire(import.meta.url)('dagre')
const { presetNode, buildTemplate } = await load(`${DIR}builderGraph.ts`, { dagre })
const { useInspectorForm } = await load(`${DIR}inspectorState.ts`)
const { applyStep } = await load(`${DIR}inspectorApply.ts`)

const step = key => { const n = presetNode(key); return { id: n.id, type: n.data.kind, label: n.data.label, cfg: n.data.cfg } }
const opened = s => mount(() => useInspectorForm(s, 1, '')).tree

test('a new Transform is stored with the operation its inspector shows, unapplied changes none', () => {
  const s = step('transform')
  const form = opened(s)
  assert.equal(s.cfg.op, 'dedupe')
  assert.equal(form.op, s.cfg.op)
  assert.equal(form.dirty, false)
})

test('a new Only if… is stored with the comparison its inspector shows', () => {
  const s = step('condition')
  const form = opened(s)
  assert.equal(s.cfg.is, 'not_empty')
  assert.equal(form.condIs, s.cfg.is)
})

test('Apply on a Transform and on an Only if… leaves the button reading Applied, as on a trigger', () => {
  for (const [key, flag] of [['transform', 'isTransform'], ['condition', 'isCondition']]) {
    const s = step(key)
    const applied = []
    let dirty = true
    applyStep({ ...opened(s), step: s, name: s.label, [flag]: true,
      onApply: (id, patch) => applied.push(patch), setDirty: v => { dirty = v } })
    assert.equal(applied.length, 1, key)
    assert.equal(dirty, false, `${key}: Apply must clear the unapplied state`)
  }
})

test('a GitHub read or action is stored with what it reads or does, never opened', () => {
  const want = { prdiff: 'pr.diff', fetchprcomments: 'pr.comments', repofile: 'repo', postcomment: 'post_comment', reply: 'reply_comment' }
  for (const [key, capability] of Object.entries(want)) {
    assert.deepEqual(step(key).cfg, { integration: 'github', capability }, key)
  }
})

test('the PR review template asks a person before it posts, and every step in it can run', () => {
  const { nodes, edges } = buildTemplate('pr')
  assert.deepEqual(nodes.map(n => n.data.kind), ['trigger', 'read', 'agent', 'gate', 'action'])
  assert.deepEqual(edges.map(e => [e.source, e.target]), nodes.slice(1).map((n, i) => [nodes[i].id, n.id]))
  assert.equal(nodes[0].data.cfg.trigger, 'pr.opened')
  assert.deepEqual(nodes[1].data.cfg, { integration: 'github', capability: 'pr.diff' })
  assert.deepEqual(nodes[4].data.cfg, { integration: 'github', capability: 'post_comment' })
})
