// A server's model reads short where it is shown; the stored and sent id never changes, and the
// full id stays in the picker's detail and tooltip. Same vectors as the backend's
// (`devtools/tests/test_harness_autopick.py` ShortName).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { readFileSync } from 'node:fs'
import { all, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const S = await loadTs('../src/components/ModelPicker/shortName.ts')
const SRC = fileURLToPath(new URL('../src/', import.meta.url))

// THE rule's one file, which the backend reads too (`devtools/harness/autopick.py`).
const RULE = JSON.parse(readFileSync(fileURLToPath(new URL('../../../services/backend/devtools/shared_rules/short_names.json', import.meta.url)), 'utf8'))

test('the page says the one rule the backend reads, and both run its vectors', () => {
  assert.equal(S.TAG.source, RULE.tag, 'shortName.ts and shared_rules/short_names.json say one pattern')
  for (const [full, short] of RULE.vectors) assert.equal(S.shortModelName(full), short, full)
  for (const [ids, shown] of RULE.collisions) assert.deepEqual(ids.map(i => S.shortNames(ids)[i]), shown)
})

test('two that shorten alike on one server show their full ids; another server’s do not count', () => {
  const rows = S.withShortNames([
    { id: 'endpoint/a/Qwen3-8B-4bit', name: 'a/Qwen3-8B-4bit' },
    { id: 'endpoint/b/Qwen3-8B-8bit', name: 'b/Qwen3-8B-8bit', source: 'team' },
    { id: 'gpt-x', name: 'GPT X' },
  ])
  assert.deepEqual(rows.map(r => r.name), ['Qwen3-8B', 'Qwen3-8B', 'GPT X'], 'a catalog name is its own')
  assert.deepEqual(rows.map(r => r.id), ['endpoint/a/Qwen3-8B-4bit', 'endpoint/b/Qwen3-8B-8bit', 'gpt-x'], 'ids untouched')
})

test('the picker shows the short name, keeps the id it sends, and the full id in its tooltip and detail', async () => {
  const registry = await loadTs('../src/providers/registry.ts')
  const { ModelPicker } = await load(`${SRC}components/ModelPicker/index.tsx`, { '../../providers/registry': registry })
  const id = 'endpoint/mlx-community/Qwen3.6-35B-A3B-6bit'
  const picks = []
  const h = mount(ModelPicker, { models: [{ id, name: 'mlx-community/Qwen3.6-35B-A3B-6bit', provider: 'endpoint', runtime: 'endpoint', capabilities: [] }],
    value: { model: id }, onChange: v => picks.push(v), connectedProviders: ['endpoint'] })
  const trigger = [...walk(h.tree)].find(n => n.type?.name === 'Button' && /^Model: /.test(n.props['aria-label'] ?? ''))
  assert.match(trigger.props['aria-label'], /^Model: Qwen3\.6-35B\b/)
  trigger.props.onClick?.()
  const open = h.flush()
  const row = all(open, 'Text').find(t => t.props.truncate && t.props.title === 'mlx-community/Qwen3.6-35B-A3B-6bit')
  assert.equal(text(row), 'Qwen3.6-35B')
  assert.ok(all(open, 'Text').some(t => t.props.fontFamily === 'mono' && text(t) === 'mlx-community/Qwen3.6-35B-A3B-6bit'), 'the full id in the detail')
  const opt = [...walk(open)].find(n => n.props?.onPick)
  opt.props.onPick()
  assert.equal(picks[0].model, id, 'the id sent is the full one')
})

test('a first connect that chose the harness is said once, decoded as the server sent it', async () => {
  const told = []
  const note = await load(`${SRC}utils/harnessNote.ts`, { '@varic/ui': { toaster: { create: t => told.push(t) } } })
  note.noteFromHeader('Llama%203%208B')
  note.noteFromHeader(undefined)
  note.noteFromHeader('100%E0')  // not an escape the server sends: shown as it came
  assert.deepEqual(told.map(t => t.description), ['Harness set to Llama 3 8B. Change it in Settings › Harness.',
    'Harness set to 100%E0. Change it in Settings › Harness.'])
})
