// A fresh Transform / Only if… step is stored with the operation its inspector opens on, and
// Apply settles every step's button to "Applied" — the inspector never shows a choice the
// saved graph does not hold (WORKFLOWS-BUG-TRANSFORM-SHOWN-OP-NOT-SAVED).
// Run: node --test apps/frontend/test/workflow_step_defaults.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/WorkflowsTab/', import.meta.url))
const { presetNode } = await load(`${DIR}builderGraph.ts`)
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
  for (const [key, flag] of [['transform', 'isTransform'], ['condition', 'isCondition'], ['queuechanges', 'isQueueChanges']]) {
    const s = step(key)
    const applied = []
    let dirty = true
    applyStep({ ...opened(s), step: s, name: s.label, [flag]: true,
      onApply: (id, patch) => applied.push(patch), setDirty: v => { dirty = v } })
    assert.equal(applied.length, 1, key)
    assert.equal(dirty, false, `${key}: Apply must clear the unapplied state`)
  }
})
