// Run: node --test apps/frontend/test/model_id_label.test.mjs
// A gateway's stored id (`<gateway>/<vendor>/<model>`) is never shown raw: wherever a model id is
// text -- a chat reply's line, a harness's summary, a workflow step, a run's trace -- it reads as
// the closed picker says it, `<model> · via <gateway>`, through ONE label.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { load } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const R = await loadTs('../src/providers/registry.ts')
const gateway = await loadTs('../src/components/ModelPicker/gateway.ts')
const GW = R.REGISTRY.find(p => p.live_models)
const STORED = `${GW.id}/meta-llama/llama-3.3-70b-instruct:free`
const SAID = `llama-3.3-70b-instruct:free · via ${GW.label}`

test('the label: a gateway’s stored id or an agent’s pair as the closed picker says it, any other id as it is', () => {
  assert.equal(gateway.modelIdLabel(STORED), SAID)
  assert.equal(gateway.modelIdLabel('meta-llama/llama-3.3-70b-instruct:free', GW.id), SAID)
  assert.equal(gateway.modelIdLabel(STORED), gateway.gatewayLabel(GW.id, 'meta-llama/llama-3.3-70b-instruct:free'), 'the closed picker’s own words')
  for (const id of ['claude-opus-4-8', 'openai/gpt-5.7', 'endpoint/qwen', '', 'tier:cheap', `${GW.id}/auto`]) assert.equal(gateway.modelIdLabel(id), id)
  assert.equal(gateway.modelIdLabel('glm-5', GW.id), 'glm-5', 'no vendor, no gateway id: as it is')
})

const MODS = { '../../../components/ModelPicker/gateway': gateway, '../../../providers/registry': R,
  '../../../components/ModelPicker/shortName': await loadTs('../src/components/ModelPicker/shortName.ts') }
const MODELS = [{ id: 'claude-opus-4-8', name: 'Opus 4.8', provider: 'anthropic' }]

test('a harness’s summary and its "Default ·" name a gateway’s model through it; a catalog model keeps its name', async () => {
  const { modelName } = await load(`${SRC}pages/DevToolsPage/Harness/harnessDefs.ts`, MODS)
  assert.equal(modelName(MODELS, STORED), SAID)
  assert.equal(modelName(MODELS, 'claude-opus-4-8'), 'Opus 4.8')
  assert.equal(modelName(MODELS, 'endpoint/mlx-community/Qwen3.6-35B-A3B-6bit'), 'mlx-community/Qwen3.6-35B-A3B-6bit')
})

test('a workflow step on the canvas names it the same way; a tier and a catalog model keep theirs', async () => {
  const { modelLabel } = await load(`${SRC}pages/DevToolsPage/WorkflowsTab/inspectorMeta.tsx`, MODS)
  assert.equal(modelLabel(MODELS, STORED), SAID)
  assert.equal(modelLabel(MODELS, 'claude-opus-4-8'), 'Opus 4.8')
  assert.equal(modelLabel(MODELS, 'tier:cheap'), 'Project default · fast')
})

test('every surface that writes a stored id as text goes through the label', () => {
  const src = f => readFileSync(`${SRC}pages/DevToolsPage/${f}`, 'utf8')
  assert.match(src('ChatTab/MessageBubble.tsx'), /msg\.model_used \? modelIdLabel\(msg\.model_used\) : null/)
  assert.match(src('ChatTab/ShapeMissNotice.tsx'), /model: modelIdLabel\(miss\.model\)/)
  assert.match(src('WorkflowsTab/nodeLogRows.ts'), /modelIdLabel\(str\(ev\.model\)\)/)
  assert.match(src('AgentsLocalTab/ChatThread.tsx'), /modelIdLabel\(current\.usage\?\.model \|\| current\.settings\.model \|\| 'default model', ranOn\)/)
  assert.match(src('Harness/HarnessLibrary.tsx'), /modelName\(models, h\.worker_model\)/)
  assert.match(src('Harness/HarnessEditor.tsx'), /`Default · \$\{modelName\(models, draft\.review_model\)\}`/)
  assert.match(src('WorkflowsTab/builderEdits.ts'), /`agent · \$\{modelLabel\(models, id\)\}`/)
})
