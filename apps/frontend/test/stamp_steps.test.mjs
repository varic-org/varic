// "ADD ITS STEPS" — the transform, and the five ways it can be silently wrong.
//
// Every answer here is invisible in a screenshot. A binding that was not rewritten resolves
// to a step that is not there; a trigger binding that was not remapped points at a step that
// was dropped; an id that collided re-points somebody else's edges and the old node vanishes.
// The canvas looks fine in all three cases, and the cost shows up a whole run later.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const require_ = createRequire(import.meta.url)
const { transformSync } = require_('esbuild')
const out = mkdtempSync(join(tmpdir(), 'stamp-'))

// `builderGraph` drags React in, so `edge()` is stubbed with the same shape it returns.
const src = readFileSync(
  join(here, '../src/pages/DevToolsPage/WorkflowsTab/stampSteps.ts'), 'utf8',
).replace(
  "import { edge } from './builderGraph'",
  'const edge = (source, target, label) => ({ id: `e${source}-${target}-${label ?? ""}`, source, target, type: "insertable", label })',
)
const file = join(out, 'stampSteps.mjs')
writeFileSync(file, transformSync(src, { loader: 'ts', format: 'esm' }).code)
const S = await import(file)

/** The standalone "Debug a report" default, as `listDefinitions` serves it. */
const CHILD = {
  id: 53,
  name: 'Debug a report',
  nodes: [
    { id: 'incident', type: 'trigger', config: { label: 'Something broke', cfg: { trigger: 'manual' } } },
    { id: 'investigate', type: 'agent', config: { label: 'Investigate', cfg: { input: '{{ incident }}', tools: '["read_file"]' } } },
    { id: 'diagreply', type: 'action', config: { label: 'Reply with the diagnosis', cfg: { channel: '{{ incident.channel }}', thread_ts: '{{ incident.thread_ts }}', body: "Here's what I found: {{ investigate.output }}" } } },
    { id: 'debuggate', type: 'gate', config: { label: 'Approve the fix', cfg: { input: '{{ investigate.output }}' } } },
    { id: 'debugfix', type: 'launch_run', config: { label: 'Fix it', cfg: { objective: 'Fix {{ investigate.output }}' } } },
    { id: 'debugreply', type: 'action', config: { label: 'Post the PR link', cfg: { channel: '{{ incident.channel }}', body: '{{ debugfix.pr_url }}' } } },
  ],
  edges: [
    { source: 'incident', target: 'investigate', branch: null },
    { source: 'investigate', target: 'diagreply', branch: null },
    { source: 'diagreply', target: 'debuggate', branch: null },
    { source: 'debuggate', target: 'debugfix', branch: null },
    { source: 'debugfix', target: 'debugreply', branch: null },
    { source: 'debugfix', target: 'debugreply', branch: 'failure' },
  ],
}

/** The parent: a Slack graph with its own trigger and an ack step to hang the copy off. */
const PARENT = {
  nodes: [
    { id: 'start', type: 'stage', position: { x: 0, y: 0 }, data: { kind: 'trigger', label: '@varic in Slack', cfg: {} } },
    { id: 'classify', type: 'stage', position: { x: 0, y: 0 }, data: { kind: 'llm', label: 'What are they asking?', cfg: {} } },
    { id: 'ackdebug', type: 'stage', position: { x: 0, y: 0 }, data: { kind: 'action', label: 'Ack in thread', cfg: {} } },
  ],
  edges: [],
}

const stamp = (opts = {}) => S.stampSteps(CHILD, { from: 'ackdebug', ...PARENT, ...opts })

test('the child’s trigger is DROPPED — two triggers in one graph is two workflows', () => {
  const { nodes, report } = stamp()
  assert.equal(nodes.length, 5)
  assert.equal(nodes.filter(n => n.data.kind === 'trigger').length, 0)
  assert.equal(report.droppedTrigger, 'Something broke')
})

test('the ＋ source is wired to what the dropped trigger fed, so nothing dangles', () => {
  const { edges, report } = stamp()
  const entry = edges.filter(e => e.source === 'ackdebug')
  assert.equal(entry.length, 1)
  assert.equal(entry[0].target, 'dar_investigate')
  assert.equal(report.rewired, 1)
})

test('ids are prefixed so nothing collides', () => {
  const { nodes, report } = stamp()
  assert.equal(report.prefix, 'dar_')
  assert.deepEqual(nodes.map(n => n.id), [
    'dar_investigate', 'dar_diagreply', 'dar_debuggate', 'dar_debugfix', 'dar_debugreply',
  ])
})

test('a prefix that WOULD collide gets a counter — the worst failure this file can have', () => {
  // An id that collides silently re-points the existing node's edges and the old node is
  // gone. Stamping the same default twice must not do that.
  const parent = { ...PARENT, nodes: [...PARENT.nodes, { id: 'dar_investigate', type: 'stage', position: { x: 0, y: 0 }, data: { kind: 'agent', label: 'x', cfg: {} } }] }
  const { nodes, report } = S.stampSteps(CHILD, { from: 'ackdebug', ...parent })
  assert.equal(report.prefix, 'dar2_')
  assert.ok(!nodes.some(n => n.id === 'dar_investigate'))
})

test('every {{ }} naming a copied step is rewritten with the prefix', () => {
  const { nodes, report } = stamp()
  const gate = nodes.find(n => n.id === 'dar_debuggate')
  assert.equal(gate.data.cfg.input, '{{ dar_investigate.output }}')
  const fix = nodes.find(n => n.id === 'dar_debugfix')
  assert.equal(fix.data.cfg.objective, 'Fix {{ dar_investigate.output }}')
  const pr = nodes.find(n => n.id === 'dar_debugreply')
  assert.equal(pr.data.cfg.body, '{{ dar_debugfix.pr_url }}')
  assert.equal(report.bindings, 4)  // gate, fix, diagreply body, debugreply pr_url
})

test('bindings that named the CHILD’S TRIGGER are remapped onto the parent’s', () => {
  // The remap that makes the copy work at all: the reply steps say
  // `{{ incident.channel }}`, and after the copy `incident` does not exist. This is why
  // the child's trigger is deliberately NOT called `start` — a rename to the same name
  // would prove nothing and would hide a broken transform.
  const { nodes, report } = stamp()
  const diag = nodes.find(n => n.id === 'dar_diagreply')
  assert.equal(diag.data.cfg.channel, '{{ start.channel }}')
  assert.equal(diag.data.cfg.thread_ts, '{{ start.thread_ts }}')
  assert.equal(nodes.find(n => n.id === 'dar_debugreply').data.cfg.channel, '{{ start.channel }}')
  // FOUR, not three: `investigate` binds the trigger as a BARE ROOT (`{{ incident }}`,
  // the whole payload rather than one field) and that is remapped too. It has to be —
  // the whole reason the standalone default binds the payload without naming a field is
  // that a field binding is a bet on which trigger fired.
  assert.equal(nodes.find(n => n.id === 'dar_investigate').data.cfg.input, '{{ start }}')
  assert.equal(report.triggerBindings, 4)
})

test('a trigger binding with nothing to remap onto is LEFT INTACT, never dropped', () => {
  // Left intact, it names a step that does not exist — which is check (1) of the canvas's
  // existing "this link won't resolve" badge, so the graph reports it loudly. Blanked, it
  // renders as an empty field and costs a whole run to discover.
  const triggerless = { nodes: PARENT.nodes.filter(n => n.data.kind !== 'trigger'), edges: [] }
  const { nodes, report } = S.stampSteps(CHILD, { from: 'ackdebug', ...triggerless })
  const diag = nodes.find(n => n.id === 'dar_diagreply')
  assert.equal(diag.data.cfg.channel, '{{ incident.channel }}')
  assert.ok(report.unresolved.includes('{{ incident.channel }}'))
  assert.equal(report.triggerBindings, 0)
})

test('the engine’s own roots are never rewritten', () => {
  const child = { ...CHILD, nodes: CHILD.nodes.map(n => n.id === 'investigate'
    ? { ...n, config: { ...n.config, cfg: { input: '{{ trigger.text }} {{ item.id }}' } } } : n) }
  const { nodes, report } = S.stampSteps(child, { from: 'ackdebug', ...PARENT })
  assert.equal(nodes.find(n => n.id === 'dar_investigate').data.cfg.input, '{{ trigger.text }} {{ item.id }}')
  assert.deepEqual(report.unresolved, [])
})

test('every copied step records where it came from, and the stamp is a CONTENT hash', () => {
  const { nodes, report } = stamp()
  for (const n of nodes) assert.equal(n.data.cfg[S.INHERITED_FROM], report.stamp)
  assert.match(report.stamp, /^Debug a report@[0-9a-f]{8}$/)
})

test('the hash changes when the steps change, and only then', () => {
  // The whole reason it is a hash and not a version number nobody remembers to bump.
  const same = { ...CHILD, name: 'Renamed', id: 99 }
  assert.equal(S.contentHash(CHILD.nodes), S.contentHash(same.nodes))
  const edited = CHILD.nodes.map(n => n.id === 'investigate'
    ? { ...n, config: { ...n.config, cfg: { ...n.config.cfg, tools: '[]' } } } : n)
  assert.notEqual(S.contentHash(CHILD.nodes), S.contentHash(edited))
})

test('the hash does not care about key order — a re-serialized definition is the same graph', () => {
  const reordered = CHILD.nodes.map(n => ({ config: n.config, type: n.type, id: n.id }))
  assert.equal(S.contentHash(CHILD.nodes), S.contentHash(reordered))
})

test('the copied edges keep their branches, including the failure twin', () => {
  const { edges } = stamp()
  const pair = edges.filter(e => e.source === 'dar_debugfix' && e.target === 'dar_debugreply')
  assert.equal(pair.length, 2)
  assert.deepEqual(new Set(pair.map(e => e.label ?? null)), new Set([null, 'failure']))
})

test('the dropped trigger’s own edges do not come along', () => {
  const { edges } = stamp()
  assert.ok(!edges.some(e => e.source === 'incident' || e.target === 'incident'))
})

test('with no ＋ source the steps still copy — they just hang off nothing yet', () => {
  const { nodes, edges, report } = S.stampSteps(CHILD, { from: null, ...PARENT })
  assert.equal(nodes.length, 5)
  assert.equal(report.rewired, 0)
  assert.ok(!edges.some(e => e.source === 'ackdebug'))
})

test('a _meta node in the source is not copied', () => {
  const child = { ...CHILD, nodes: [...CHILD.nodes, { id: 'm1', type: '_meta', config: { cfg: {} } }] }
  const { nodes } = S.stampSteps(child, { from: 'ackdebug', ...PARENT })
  assert.ok(!nodes.some(n => n.data.kind === '_meta'))
  assert.equal(nodes.length, 5)
})
