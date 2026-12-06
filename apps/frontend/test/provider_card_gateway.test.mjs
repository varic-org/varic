// Run: node --test apps/frontend/test/provider_card_gateway.test.mjs
// A gateway on Settings › AI providers is the SAME card as every provider: its key's ending, Check,
// Replace, Remove, and "Refused by <provider>" on a line whose key its vendor's last check refused
// -- on a workspace's lines as on a project's. And its dot is a colour of its own.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'
import { loadTs } from '../test-support/ts_bundle.mjs'

globalThis.window ??= globalThis
const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const R = await loadTs('../src/providers/registry.ts')
const GW = R.REGISTRY.find(p => p.live_models)
assert.equal(GW.hidden, false, 'the gateway ships shown')
const mods = { '../../providers/registry': R }
const { HoldersRow } = await load(`${SRC}components/ConnectProvider/HoldersRow.tsx`, mods)
const { HeldLine } = await load(`${SRC}components/ConnectProvider/holderParts.tsx`, mods)

test('every provider’s dot is a colour the design system defines, in both palettes and modes, and no two share one', () => {
  const colors = readFileSync(new URL('../../../packages/ui/src/theme/tokens/colors.ts', import.meta.url), 'utf8')
  const dots = R.REGISTRY.map(p => p.dot)
  assert.equal(new Set(dots).size, dots.length, 'a provider painted in another’s colour says the wrong thing')
  for (const dot of dots) {
    const [family, tone, shade] = dot.split('.')
    assert.equal(`${family}.${shade}`, 'type.solid', dot)
    const field = `type${tone[0].toUpperCase()}${tone.slice(1)}`
    assert.match(colors, new RegExp(`${tone}: \\{\\s+solid: quad\\('${field}'\\)`), `${dot} is emitted`)
    assert.equal(colors.match(new RegExp(`^  ${field}: '#[0-9A-F]{6}',$`, 'gm'))?.length, 4, `${field}: classic + iris, light + dark`)
  }
  assert.equal(GW.dot, 'type.gateway.solid')
})

const calls = []
let VIEW = { scope: 'team', providers: [{ id: GW.id, label: GW.label, methods: ['api_key'], connected: true, key: { whose: 'team', tail: 'sk-or-…k4Tz', refused: false } },
  { id: 'openai', label: 'OpenAI', methods: ['api_key'], connected: true, key: { whose: 'team', tail: null, refused: false } }] }
let CHECK = { ok: false, at: 'now', error: '401' }
const { useSavedTarget } = await load(`${SRC}components/ConnectProvider/target.ts`, {
  '../../providers/registry': R,
  '../../services/devtoolsService': { devtoolsService: {
    getWorkspaceKeys: async () => ({ workspace: 'Acme', can_edit: true, keys: [{ provider: GW.id, label: GW.label }, { provider: 'openai', label: 'OpenAI' }] }),
    checkWorkspaceKey: async (id, provider) => { calls.push([id, provider]); return CHECK },
  } },
  '../../services/providersService': { providersService: { list: async scope => { calls.push(scope); if (!VIEW) throw new Error('down'); return VIEW } } },
  '../../services/endpointService': { endpointService: { get: async () => null } },
  '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
})
const Probe = p => ({ type: 'probe', props: { t: useSavedTarget(p.scope) } })

test('a workspace’s line shows its own key’s ending, and Check asks the vendor and marks a refusal', async () => {
  const h = mount(Probe, { scope: { workspaceId: 4 } })
  await h.settle()
  const t = () => h.tree.props.t
  assert.deepEqual(calls, [{ workspaceId: 4 }])
  assert.equal(t().held(GW.id).tail, 'k4Tz')
  assert.equal(t().held(GW.id).check, undefined)
  assert.equal(t().held('openai').tail, '', 'a key spent on a pass has no ending to show')
  await t().check(GW.id)
  h.flush()
  assert.deepEqual(calls.at(-1), [4, GW.id])
  assert.equal(t().held(GW.id).check.ok, false)
  assert.equal(t().held('openai').check, undefined, 'a check speaks for the key it checked')
  CHECK = { ok: true, at: 'now', error: '' }
  await t().check(GW.id)
  h.flush()
  assert.equal(t().held(GW.id).check.ok, true)
})

test('a key the last check refused reads so from the first read; the acting keys unread costs the endings, never the card', async () => {
  VIEW = { scope: 'team', providers: [{ id: GW.id, label: GW.label, methods: ['api_key'], connected: true, key: { whose: 'mine', tail: 'sk-or-…9aQz', refused: true } }] }
  const h = mount(Probe, { scope: { workspaceId: 5 } })
  await h.settle()
  assert.deepEqual([h.tree.props.t.held(GW.id).tail, h.tree.props.t.held(GW.id).check.ok], ['9aQz', false])
  VIEW = null
  const down = mount(Probe, { scope: { workspaceId: 6 } })
  await down.settle()
  assert.equal(down.tree.props.t.error, '')
  assert.deepEqual([down.tree.props.t.held(GW.id).key, down.tree.props.t.held(GW.id).tail], [true, ''])
})

const NONE = { key: false, tail: '', plan: false, account: '', server: '' }
const target = (held = {}, extra = {}) => ({ ready: true, canEdit: true, scope: { workspaceId: 4 }, reload: async () => [],
  held: id => ({ ...NONE, ...(held[id] ?? {}) }), removeKey: async () => {}, signOut: async () => {}, check: async () => {}, ...extra })
const holder = (who, t) => ({ who, target: t, personal: who === 'mine', server: { workspaceId: 4 }, locked: '', stale: '', unknown: false })
const lines = tree => [...walk(tree)].filter(n => n.props.role === 'listitem')
const line = (h, held) => text(mount(HeldLine, { def: R.providerDef(GW.id), holder: h, held: { ...NONE, ...held }, inUse: false }).tree)

test('the gateway’s card is the one card: connect with its key, then its ending, Check, Replace, Remove, and its refusal by name', () => {
  const none = mount(HoldersRow, { def: R.providerDef(GW.id), methods: ['api_key'], holders: [holder('team', target())], workspace: 'Acme', onChange() {} })
  assert.deepEqual(all(lines(none.tree)[0], 'Button').map(text), ['Add'])
  all(lines(none.tree)[0], 'Button', /^Add$/)[0].props.onClick()
  const el = [...walk(none.flush())].find(n => kind(n) === 'ConnectDialog')
  assert.deepEqual([el.props.def.id, el.props.start.how], [GW.id, 'api_key'], 'opens on its key: the registry’s placeholder, pattern and where to make one')
  const method = R.providerMethod(GW.id, 'api_key')
  assert.match(R.keyRejection(GW.id, 'sk-proj-abcdefghijklmnop'), new RegExp(`Paste an ${GW.vendor} API key here`))
  assert.equal(R.keyRejection(GW.id, method.placeholder.replace('…', 'abcdefgh1234')), null)

  const held = { [GW.id]: { key: true, tail: 'k4Tz', check: { ok: false, at: '', error: '' } } }
  const on = mount(HoldersRow, { def: R.providerDef(GW.id), methods: ['api_key'], holders: [holder('team', target(held))], workspace: 'Acme', onChange() {} })
  assert.deepEqual(all(lines(on.tree)[0], 'Button').map(text), ['Check', 'Replace', 'Remove'])
  assert.equal(all(on.tree, 'MarkTile')[0].props.muted, true, 'a refused key’s mark stays ink')
  assert.equal(line(holder('team', target(held)), held[GW.id]), `API key ··k4Tz · Refused by ${GW.vendor}`)
  assert.equal(line(holder('team', target()), { key: true, tail: 'k4Tz' }), 'API key ··k4Tz')
})

test('the decision model card reads from the registry: the gateway’s option when it is shown, and a refused key said so', async () => {
  // None is hidden today: the mechanism, on a copy of the registry with the gateway switched off.
  const copy = await loadTs('../src/providers/registry.ts')
  copy.REGISTRY.find(p => p.live_models).hidden = true
  const hiddenR = { ...copy, PROVIDERS: copy.REGISTRY.filter(p => !p.hidden) }
  const card = async (registry, props) => {
    const { DecisionModelCard } = await load(`${SRC}pages/DevToolsPage/AIProviders/DecisionModelCard.tsx`, {
      '../../../providers/registry': registry,
      '../../../services': { devtoolsService: { getProject: async () => ({ decision_model: '' }) } },
      '../../../services/agentsLocalService': { agentsLocalService: { workspaceKeys: async () => ({ keys: [] }) } },
    })
    const h = mount(DecisionModelCard, { projectId: 3, ...props })
    await h.settle()
    return h.tree
  }
  const label = GW.decides.label
  const off = await card(hiddenR, { holds: () => true })
  assert.ok(!all(off, 'option').some(o => text(o).includes(label)), 'hidden: not an option')
  const on = await card(R, { holds: p => p === GW.id })
  assert.ok(all(on, 'option').some(o => text(o) === `${label} · ${GW.decides.name}`))
  assert.match(text(on), new RegExp(`Now: ${label} \\(${GW.decides.name.replace('.', '\\.')}\\) on this project’s ${GW.label} key\\.`))
  const bad = await card(R, { holds: p => p === GW.id, refused: p => p === GW.id })
  assert.match(text(bad), new RegExp(`on this project’s ${GW.label} key, which ${GW.vendor} refused — replace it above\\.`))
})

test('a key’s line says what its vendor’s last check said, for any provider: accepted, refused, or not reached', () => {
  const of = (id, check) => text(mount(HeldLine, { def: R.providerDef(id), holder: holder('team', target()), inUse: false,
    held: { ...NONE, key: true, tail: 'k4Tz', check } }).tree)
  for (const p of R.REGISTRY.filter(d => d.methods.some(m => m.kind === 'api_key'))) {
    assert.equal(of(p.id, { ok: true, at: 'now', error: '' }), `API key ··k4Tz · Key accepted by ${p.vendor}`)
    assert.equal(of(p.id, { ok: false, at: 'now', error: '401' }), `API key ··k4Tz · Refused by ${p.vendor}`)
    assert.equal(of(p.id, { ok: null, at: 'now', error: 'timeout' }), `API key ··k4Tz · Couldn’t reach ${p.vendor} to check`)
    assert.equal(of(p.id, undefined), 'API key ··k4Tz', 'never checked: nothing claimed')
  }
  const said = mount(HeldLine, { def: R.providerDef(GW.id), holder: holder('team', target()), inUse: false,
    held: { ...NONE, key: true, tail: 'k4Tz', check: { ok: true, at: 'now', error: '' } } }).tree
  assert.equal(all(said, 'Text', /Key accepted/).at(-1).props.color, 'success.solid', 'quiet, in the success colour')
})

test('the connect dialog says what a provider’s key is in the registry’s one line, for every provider that takes one', async () => {
  const { ConnectDialog } = await load(`${SRC}components/ConnectProvider/ConnectDialog.tsx`, mods)
  for (const p of R.REGISTRY.filter(d => d.methods.some(m => m.kind === 'api_key'))) {
    const h = mount(ConnectDialog, { def: p, workspace: 'Acme', start: { who: 'team', how: 'api_key', replace: false },
      lines: [{ h: holder('team', target()), ways: ['api_key'], server: '' }], onClose() {}, onDone() {} })
    assert.ok(text(h.tree).includes(R.providerMethod(p.id, 'api_key').blurb), p.id)
  }
  assert.equal(R.providerMethod(GW.id, 'api_key').blurb, `One key for models from many vendors, billed by ${GW.vendor}.`)
})

test('a project’s own key shows its last four characters too, whatever mask the server sends it under', async () => {
  const { useSavedTarget: projectTarget } = await load(`${SRC}components/ConnectProvider/target.ts`, {
    '../../providers/registry': R,
    '../../services/devtoolsService': { devtoolsService: { getCredentialStatus: async () => ({ key_tails: { [GW.id]: 'sk-or-…84d1' }, provider_checks: {} }) } },
    '../../services/endpointService': { endpointService: { get: async () => null } },
    '../../hooks/useCloudEpoch': { useCloudEpoch: () => 0 },
    '../ModelPicker/catalog': { projectConnected: () => [] },
  })
  const h = mount(p => ({ type: 'probe', props: { t: projectTarget(p.scope) } }), { scope: { projectId: 1 } })
  await h.settle()
  assert.deepEqual([h.tree.props.t.held(GW.id).key, h.tree.props.t.held(GW.id).tail], [true, '84d1'])
})
