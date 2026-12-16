// Ticket keys in the UI, mounted without a DOM (test-support/hook_runtime): a workstream with no
// ticket shows no chip and no strip, one with a ticket shows its key, and a project's Branches &
// PRs is read-only — every value "From workspace", no input to override it.
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, load, mount, text } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/pages/DevToolsPage/', import.meta.url))
const { useIssueLink } = await load(`${SRC}Room/IssueLink.tsx`)
const { NamingInherited } = await load(`${SRC}SettingsTab/NamingInherited.tsx`, {
  'react-router-dom': { useNavigate: () => () => {} },
})

const stream = issue => ({ id: 5, name: 'Login fix', issue })
const parts = (s, canModify = true) => {
  let out
  mount(() => { out = useIssueLink({ projectId: 1, stream: s, canModify, onStreamsChanged() {}, onError() {} }); return null })
  return out
}

test('no ticket: no chip, no strip — only "Link a ticket…" in the menu', () => {
  const p = parts(stream(null))
  assert.ok(!p.chip)
  assert.ok(!p.strip)
  assert.match(text(p.linkItem), /Link a ticket…/)
})

test('a key in the branch: the chip names it, no strip, nothing to link', () => {
  const p = parts(stream({ key: 'UF-1394', url: '', title: '', in_branch: true }))
  assert.match(text(p.chip), /UF-1394/)
  assert.ok(!p.strip)
  assert.ok(!p.linkItem)
  assert.doesNotMatch(text(p.chip), /Open UF/, 'no link without a URL')
})

test('linked after creation: the strip says the branch keeps its name', () => {
  const p = parts(stream({ key: 'UF-7', url: 'https://t.example/browse/UF-7', title: '', in_branch: false }))
  assert.match(text(p.strip), /Branch already named — key will be in the PR title\./)
  assert.match(text(p.chip), /Open UF-7/)
})

test('a project\'s Branches & PRs is read-only and says where it comes from', () => {
  const tree = mount(NamingInherited, { branch: '{type}/{ticket}-{slug}', prTitle: '', commit: '{ticket}:' }).tree
  assert.equal(all(tree, 'Input').length, 0)
  assert.equal(all(tree, 'Badge', /From workspace/).length, 3)
  assert.match(text(tree), /\{ticket\}:/)
  assert.match(text(tree), /\{type\}\/\{ticket\}-\{slug\}/)
  assert.match(text(tree), /Edit in workspace settings/)
})

const { IssueKeyRule } = await load(`${SRC}WorkspaceSettings/IssueKeyRule.tsx`, {
  '../SettingsTab/namingState': await load(`${SRC}SettingsTab/namingState.ts`),
})
const rule = (over = {}) => mount(IssueKeyRule, {
  require_issue_key: false, issue_key_pattern: '', issue_key_required_in: [], suggestion: null,
  disabled: false, patternError: null, placesError: null, focus: false, onChange() {}, ...over,
}).tree

test('Require a ticket key: a switch, off and collapsed until it is turned on', () => {
  const tree = rule()
  const [sw] = all(tree, 'Switch')
  assert.match(text(sw), /Require a ticket key/)
  assert.equal(sw.props.checked, false)
  assert.equal(all(tree, 'Input').length, 0)
  assert.doesNotMatch(text(tree), /UF/)
})

test('turning it on opens the details and puts the caret in the pattern', () => {
  const changes = []
  let focused = 0
  const props = { require_issue_key: false, issue_key_pattern: '', issue_key_required_in: [], suggestion: null,
    disabled: false, patternError: 'x', placesError: null, focus: false, onChange: f => changes.push(f) }
  const m = mount(IssueKeyRule, props)
  const [input] = all(m.tree, 'Input')
  input.props.ref.current = { focus: () => { focused++ } }
  assert.equal(input.props.placeholder, '[A-Z]+-\\d+')
  assert.match(all(m.tree, 'Field')[0].props.helperText, /e\.g\. PROJ-123 → pattern \[A-Z\]\+-\\d\+/)
  all(m.tree, 'Switch')[0].props.onChange(true)
  assert.deepEqual(changes, [{ require_issue_key: true }])
  props.require_issue_key = true
  props.patternError = null
  m.render()
  assert.equal(focused, 1)
  assert.equal(all(m.tree, 'Input').length, 1)
})

test('arriving from a refused delivery opens it with the suggestion to use', () => {
  const changes = []
  const tree = rule({ focus: true, suggestion: { pattern: 'UF-\\d+', required_in: ['commits'] }, onChange: f => changes.push(f) })
  assert.match(text(tree), /missing ticket key in the commit messages/)
  all(tree, 'Button', /Use suggestion/)[0].props.onClick()
  assert.deepEqual(changes, [{ require_issue_key: true, issue_key_pattern: 'UF-\\d+', issue_key_required_in: ['commits'] }])
})

test('a workstream the rule holds says why, and offers to link a ticket', () => {
  const p = parts({ ...stream(null), held_reason: 'Held before running: the branch name needs a ticket key matching UF-\\d+. Link a ticket to its workstream.' })
  assert.match(text(p.strip), /Held before running/)
  assert.match(text(p.strip), /Link a ticket…/)
})

test('a branch named before its key, with a refused delivery, offers it under the keyed name', () => {
  const held = { ...stream({ key: 'UF-12', url: '', title: '', in_branch: false }),
    held_reason: 'Held before running: … push it under a name with the key.',
    keyed_push: { ticket_id: 'S1-001', branch: 'feat/UF-12-checkout' } }
  let out
  const m = mount(() => { out = useIssueLink({ projectId: 1, stream: held, canModify: true, onStreamsChanged() {}, onError() {} }); return null })
  all(out.strip, 'Button', /Push under a name with the key/)[0].props.onClick()
  m.flush()
  const editor = all(out.modal, 'RenameDeliveryEditor')[0]
  assert.equal(editor.props.startName, 'feat/UF-12-checkout')
  assert.equal(editor.props.ticketId, 'S1-001')
  assert.ok(!all(parts({ ...held, keyed_push: null }).strip, 'Button', /Push under/).length)
})

// ── Phase 3: a connected tracker ─────────────────────────────────────────────

test('the chip shows the title the tracker gave', () => {
  const p = parts(stream({ key: 'UF-5', url: '', title: 'Login breaks on Safari', in_branch: true }))
  assert.match(text(p.chip), /UF-5/)
  assert.match(text(p.chip), /Login breaks on Safari/)
})

const { IssueTracker } = await load(`${SRC}WorkspaceSettings/IssueTracker.tsx`)
const JIRA = { id: 'jira', name: 'Jira', scope_label: 'Jira project key', scope_help: 'Like UF.', ops: ['get', 'create', 'scopes'] }
const picker = (over = {}) => mount(IssueTracker, {
  issue_tracker: '', issue_tracker_scope: '', trackers: [JIRA], disabled: false,
  trackerError: null, scopeError: null, onChange() {}, ...over,
}).tree

test('Branches & PRs offers only connected trackers, and asks where new tickets go once one is picked', () => {
  assert.deepEqual(all(picker(), 'option').map(text), ['Automatic', 'Jira'])
  assert.equal(all(picker(), 'Input').length, 0)
  const tree = picker({ issue_tracker: 'jira', issue_tracker_scope: 'UF' })
  const [tracker, scope] = all(tree, 'Field')
  assert.match(tracker.props.helperText, /never changes a ticket’s status/)
  assert.deepEqual([scope.props.label, scope.props.helperText], ['Jira project key', 'Like UF.'])
  assert.equal(all(tree, 'Input')[0].props.value, 'UF')
})

test('with nothing connected, Branches & PRs says where to connect a tracker', () => {
  const tree = picker({ trackers: [] })
  assert.equal(all(tree, 'Select').length, 0)
  assert.match(text(tree), /Connect Jira, Linear or GitHub in Integrations/)
})

const LINEAR = { id: 'linear', name: 'Linear', scope_label: 'Linear team', scope_help: 'Like ENG.', ops: ['get', 'create'] }
test('Branches & PRs tags a detected tracker', () => {
  const changes = []
  const effective = { tracker: 'jira', scope: '', detected: true }
  const tree = picker({ trackers: [JIRA, LINEAR], effective, onChange: f => changes.push(f) })
  assert.equal(all(tree, 'Select')[0].props.value, 'jira')
  assert.equal(all(tree, 'Badge', /Detected/).length, 1)
  assert.equal(all(tree, 'Tooltip')[0].props.label, 'Picked from your connections')
  const [scope] = all(tree, 'Input')
  assert.deepEqual([scope.props.value, scope.props.placeholder], ['', 'Found automatically'])
  scope.props.onChange({ target: { value: 'KAN' } })
  assert.deepEqual(changes.at(-1), { issue_tracker: 'jira', issue_tracker_scope: 'KAN' })
  const stored = { issue_tracker: 'jira', issue_tracker_scope: 'KAN', effective: { tracker: 'jira', scope: 'KAN', detected: true } }
  assert.equal(all(picker({ trackers: [JIRA, LINEAR], ...stored }), 'Badge').length, 1)
  assert.equal(all(picker({ trackers: [JIRA, LINEAR], ...stored, issue_tracker_scope: 'OPS' }), 'Badge').length, 0,
    'changed from the detected pair: the tag goes before saving')
  assert.equal(all(picker({ trackers: [JIRA, LINEAR], ...stored, issue_tracker: 'linear', issue_tracker_scope: '' }), 'Badge').length, 0)
  const typed = picker({ trackers: [JIRA, LINEAR], effective, issue_tracker: 'jira', issue_tracker_scope: 'KAN', onChange: f => changes.push(f) })
  all(typed, 'Input')[0].props.onChange({ target: { value: '' } })
  assert.deepEqual(changes.at(-1), { issue_tracker: '', issue_tracker_scope: '' },
    'typed then cleared: back to Automatic, so saving does not pin Jira as an admin choice')
  const none = picker({ trackers: [JIRA, LINEAR], effective: { tracker: null, scope: '', detected: false } })
  assert.deepEqual([all(none, 'Select')[0].props.value, all(none, 'Badge').length, all(none, 'Input').length], ['', 0, 0])
})

const catalog = await load(`${SRC}IntegrationsTab/catalog/index.ts`)
test('a row a tracker works through says it reads and creates tickets', () => {
  const trackers = [{ id: 'jira', name: 'Jira', preset: 'atlassian', needs: 'mcp' },
    { id: 'github_issues', name: 'GitHub Issues', preset: '', needs: 'github' }]
  assert.equal(catalog.TRACKS_ISSUES, 'Read and create tickets — in chat, workflows and agents')
  assert.ok(catalog.tracksIssues('atlassian', trackers))
  assert.ok(catalog.tracksIssues('github', trackers))
  assert.ok(!catalog.tracksIssues('sentry', trackers))
  assert.ok(!catalog.tracksIssues(undefined, trackers))
  assert.ok(!catalog.tracksIssues('atlassian', null))
})

const created = []
const toasts = []
const log = []
const previews = []
let answer = { tracker: null }
let fill = () => Promise.resolve()
const named = k => Object.defineProperty(() => undefined, 'name', { value: k })
const ui = new Proxy({ toaster: { create: t => toasts.push(t) } }, {
  get: (t, k) => k === '__esModule' ? true : k in t ? t[k] : named(k),
})
const { CreateStreamModal } = await load(`${SRC}Home/CreateStreamModal.tsx`, {
  '@varic/ui': ui,
  '../../../services': { devtoolsService: {
    getIssueTracker: () => { log.push('get'); return Promise.resolve(answer) },
    fillIssueTracker: (...a) => { log.push(['fill', ...a]); return fill() },
    previewStreamBranch: (...a) => { previews.push(a); return new Promise(() => {}) },
    createStream: (...a) => { log.push('create'); created.push(a); return Promise.resolve({ id: 9, notice: a[5] ? 'Couldn’t create the ticket in Jira: down' : '' }) },
  } },
})
const dialog = async () => {
  const m = mount(CreateStreamModal, { projectId: 3, streams: [], onClose() {}, onCreated() {} })
  await m.settle()
  return m
}
const JIRA_KAN = { name: 'Jira', noun: 'Jira ticket', can_create: true, scope: 'KAN', scope_label: 'KAN', detected: true }
const ticket = m => all(m.tree, 'Input').find(i => i.props.name === 'workstream-issue')
const submit = async m => { all(m.tree, 'Button', /Create workstream/)[0].props.onClick(); await m.settle() }

test('the dialog defaults to creating a ticket and names the detected tracker and project', async () => {
  answer = { tracker: null }
  assert.equal(all((await dialog()).tree, 'Switch').length, 0)
  answer = { tracker: { ...JIRA_KAN, name: 'Linear', can_create: false } }
  assert.equal(all((await dialog()).tree, 'Switch').length, 0)
  answer = { tracker: JIRA_KAN }
  const m = await dialog()
  const [sw] = all(m.tree, 'Switch')
  assert.equal(text(sw), 'Create a Jira ticket in KAN')
  assert.equal(sw.props.checked, true)
  assert.doesNotMatch(text(m.tree), /detected/i)
  assert.equal(ticket(m).props.placeholder, 'KAN-123')
  toasts.length = 0
  await submit(m)
  assert.equal(created.at(-1)[5], true)
  assert.deepEqual(toasts.map(t => t.description), ['Couldn’t create the ticket in Jira: down'])
})

test('the dialog offers "create one" only with a tracker that can create, and the switch turns it off', async () => {
  answer = { tracker: JIRA_KAN }
  const m = await dialog()
  all(m.tree, 'Switch')[0].props.onChange(false)
  m.flush()
  assert.equal(all(m.tree, 'Switch')[0].props.checked, false)
  assert.equal(text(all(m.tree, 'Switch')[0]), 'Create a Jira ticket in KAN')
  await submit(m)
  assert.equal(created.at(-1)[5], false)
})

test('a workspace that requires a key says so instead of "optional"', async () => {
  answer = { tracker: null, required: true }
  const m = await dialog()
  assert.match(text(m.tree), /\(required\)/)
  assert.match(text(m.tree), /Required — work waits for a ticket\./)
  answer = { tracker: JIRA_KAN, required: true }
  const on = await dialog()
  assert.doesNotMatch(text(on.tree), /work waits|\(required\)/)
  assert.equal(ticket(on).props['aria-label'], 'Ticket')
  all(on.tree, 'Switch')[0].props.onChange(false)
  on.flush()
  assert.match(text(on.tree), /\(required\)/)
  assert.match(text(on.tree), /Required — work waits for a ticket\./)
  answer = { tracker: null }
  assert.match(text((await dialog()).tree), /\(optional\)/)
})

test('the branch preview is asked whether a ticket will be created', async () => {
  answer = { tracker: JIRA_KAN }
  const m = await dialog()
  previews.length = 0
  await new Promise(r => setTimeout(r, 300))
  assert.equal(previews.at(-1)[4], true)
  all(m.tree, 'Switch')[0].props.onChange(false)
  m.flush()
  await new Promise(r => setTimeout(r, 300))
  assert.equal(previews.at(-1)[4], false)
})

test('typing a key withdraws "create one"', async () => {
  answer = { tracker: JIRA_KAN }
  const m = await dialog()
  assert.equal(all(m.tree, 'Switch')[0].props.checked, true)
  ticket(m).props.onChange({ target: { value: 'UF-1' } })
  m.flush()
  assert.equal(all(m.tree, 'Switch').length, 0)
  await submit(m)
  assert.equal(created.at(-1)[4], 'UF-1')
  assert.equal(created.at(-1)[5], false)
})

test('clearing a typed key restores the default unless "Don\'t create one" was clicked', async () => {
  answer = { tracker: JIRA_KAN }
  const m = await dialog()
  const type = v => { ticket(m).props.onChange({ target: { value: v } }); m.flush() }
  type('UF-1')
  type('')
  assert.equal(all(m.tree, 'Switch')[0].props.checked, true)
  all(m.tree, 'Switch')[0].props.onChange(false)
  m.flush()
  type('UF-1')
  type('')
  assert.equal(all(m.tree, 'Switch')[0].props.checked, false)
})

const ASK = { trackers: [
  { id: 'jira', name: 'Jira', noun: 'Jira ticket', scope_label: 'Jira project key',
    scopes: [{ value: 'KAN', label: 'KAN', name: 'Kanban web' }, { value: 'OPS', label: 'OPS', name: 'Ops' }] },
  { id: 'linear', name: 'Linear', noun: 'Linear issue', scope_label: 'Linear team', scopes: null },
] }
const pick = (m, label, value) => { all(m.tree, 'Select').find(s => s.props['aria-label'] === label).props.onChange({ target: { value } }); m.flush() }

test('an ambiguous tracker is asked inline once and saved before the workstream is created', async () => {
  answer = { tracker: null, ask: ASK }
  const m = await dialog()
  assert.match(text(m.tree), /Ticket in/)
  assert.equal(all(m.tree, 'Select').length, 1)
  const sw = () => all(m.tree, 'Switch')[0]
  assert.deepEqual([sw().props.disabled, sw().props['aria-label']], [true, 'Create a ticket'])
  pick(m, 'Ticket tracker', 'jira')
  const project = all(m.tree, 'Select').find(s => s.props['aria-label'] === 'Jira project key')
  assert.deepEqual(all(project, 'option').map(text), ['Project', 'KAN — Kanban web', 'OPS — Ops'])
  pick(m, 'Jira project key', 'KAN')
  assert.deepEqual([sw().props.disabled, sw().props.checked, sw().props['aria-label']],
    [false, true, 'Create a Jira ticket in KAN'])
  log.length = 0
  await submit(m)
  assert.deepEqual(log, [['fill', 3, 'jira', 'KAN'], 'create'])
  assert.equal(created.at(-1)[5], true)

  const linear = await dialog()
  pick(linear, 'Ticket tracker', 'linear')
  const team = all(linear.tree, 'Input').find(i => i.props['aria-label'] === 'Linear team')
  assert.equal(team.props.placeholder, 'Linear team')
  team.props.onChange({ target: { value: 'ENG' } })
  linear.flush()
  assert.equal(all(linear.tree, 'Switch')[0].props.checked, true)
})

test('a 409 uses the stored pair; any other failure creates the workstream without a ticket', async () => {
  answer = { tracker: { ...JIRA_KAN, scope: '', scope_label: '' }, ask: { trackers: [ASK.trackers[0]] } }
  const m = await dialog()
  assert.match(text(m.tree), /Create a Jira ticket in/)
  assert.equal(all(m.tree, 'Select').length, 1, 'project only: the tracker is known')
  pick(m, 'Jira project key', 'OPS')
  fill = () => Promise.reject({ response: { status: 409 } })
  answer = { tracker: JIRA_KAN }
  log.length = 0
  toasts.length = 0
  await submit(m)
  assert.deepEqual(log.map(x => Array.isArray(x) ? x[0] : x), ['fill', 'get', 'create'])
  assert.equal(created.at(-1)[5], true)

  answer = { tracker: { ...JIRA_KAN, scope: '', scope_label: '' }, ask: { trackers: [ASK.trackers[0]] } }
  const down = await dialog()
  pick(down, 'Jira project key', 'OPS')
  fill = () => Promise.reject({ response: { status: 502 } })
  toasts.length = 0
  await submit(down)
  assert.equal(created.at(-1)[5], false)
  assert.deepEqual(toasts.map(t => t.description), ['Created without a ticket.'])
  fill = () => Promise.resolve()
})

// ── Phase 4: agents, Slack, workflows ────────────────────────────────────────

test('with a tracker picked, Branches & PRs offers "Agents may create tickets"', () => {
  const changes = []
  const tree = picker({ issue_tracker: 'jira', issue_tracker_scope: 'UF', agents_create_issues: true, onChange: f => changes.push(f) })
  const box = all(tree, 'Checkbox')[0]
  assert.equal(box.props.label, 'Agents may create tickets')
  assert.equal(box.props.checked, true)
  box.props.onChange(false)
  assert.deepEqual(changes, [{ agents_create_issues: false }])
  assert.equal(all(picker(), 'Checkbox').length, 0, 'no tracker, nothing to allow')
})

const { applyStep } = await load(`${SRC}WorkflowsTab/inspectorApply.ts`)
test('the Create ticket step saves only the inputs it was given; a Coding agent keeps its issue', () => {
  const applied = []
  const base = { onApply: (id, patch) => applied.push(patch), setDirty() {}, name: '', issueKey: '', issueCfg: {} }
  applyStep({ ...base, step: { id: 'file', cfg: {} }, isCreateIssue: true,
    issueCfg: { title: 'Login 500s', body: ' ', fingerprint: 'f1 ' } })
  assert.deepEqual(applied[0].cfg, { title: 'Login 500s', fingerprint: 'f1' })
  assert.equal(applied[0].label, 'Create ticket')
  applyStep({ ...base, step: { id: 'fix', cfg: {} }, isLaunchRun: true, issueKey: '{{ file.key }}',
    objective: 'x', notes: '', deliveryMode: 'pr', deliveryBase: '', harnessId: '', onFailure: 'stop' })
  assert.equal(applied[1].cfg.issue_key, '{{ file.key }}')
})

// ── Branches & PRs: edit on the left, see on the right ───────────────────────

const { NamingSection } = await load(`${SRC}WorkspaceSettings/NamingSection.tsx`, {
  'react-router-dom': { useSearchParams: () => [new URLSearchParams('')] },
})
const pending = () => new Promise(() => {})
const source = (readOnly = false) => ({ saved: null, hosted: readOnly ? 9 : null, readOnly, save: pending, preview: pending })
const savedNaming = { branch_template: '', pr_title_template: '', commit_template: '',
  require_issue_key: false, issue_key_pattern: '', issue_key_required_in: [], issue_tracker: '', issue_tracker_scope: '',
  agents_create_issues: false, trackers: [] }

test('Branches & PRs: two columns on a wide screen, the preview and tracker sticky on the right', () => {
  const saved = savedNaming
  const tree = mount(NamingSection, { source: source(), saved, draft: saved, setDraft() {}, onSaved() {} }).tree
  assert.equal(tree.type.name, 'Grid')
  assert.deepEqual(tree.props.templateColumns, { base: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) minmax(300px, 400px)' })
  const [edit, see] = tree.props.children
  assert.ok(all(edit, 'IssueKeyRule').length && all(edit, 'Button', /Save/).length)
  assert.deepEqual(see.props.position, { lg: 'sticky' })
  assert.deepEqual([all(see, 'NamingPreviewCard').length, all(see, 'IssueTracker').length], [1, 1])
})

test('Branches & PRs for a non-admin of the hosted workspace: every input locked, no Save, and why', () => {
  const tree = mount(NamingSection, { source: source(true), saved: savedNaming, draft: savedNaming, setDraft() {}, onSaved() {} }).tree
  const [edit, see] = tree.props.children
  assert.equal(all(edit, 'Button', /Save/).length, 0)
  assert.match(text(all(edit, 'Text', /Only an admin/)[0]), /Only an admin of this workspace can change/)
  assert.ok(all(edit, 'TemplateField').every(f => f.props.disabled))
  assert.equal(all(edit, 'TemplateField').length, 3)
  assert.equal(all(edit, 'IssueKeyRule')[0].props.disabled, true)
  assert.equal(all(see, 'IssueTracker')[0].props.disabled, true)
})
