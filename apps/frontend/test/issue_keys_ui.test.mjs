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
const JIRA = { id: 'jira', name: 'Jira', scope_label: 'Jira project key', scope_help: 'Like UF.', ops: ['get', 'create'] }
const picker = (over = {}) => mount(IssueTracker, {
  issue_tracker: '', issue_tracker_scope: '', trackers: [JIRA], disabled: false,
  trackerError: null, scopeError: null, onChange() {}, ...over,
}).tree

test('Branches & PRs offers only connected trackers, and asks where new tickets go once one is picked', () => {
  assert.deepEqual(all(picker(), 'option').map(text), ['None', 'Jira'])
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
let offer = null
let required = false
const named = k => Object.defineProperty(() => undefined, 'name', { value: k })
const ui = new Proxy({ toaster: { create: t => toasts.push(t) } }, {
  get: (t, k) => k === '__esModule' ? true : k in t ? t[k] : named(k),
})
const { CreateStreamModal } = await load(`${SRC}Home/CreateStreamModal.tsx`, {
  '@varic/ui': ui,
  '../../../services': { devtoolsService: {
    getIssueTracker: () => Promise.resolve({ tracker: offer, required }),
    previewStreamBranch: () => new Promise(() => {}),
    createStream: (...a) => { created.push(a); return Promise.resolve({ id: 9, notice: a[5] ? 'Couldn’t create the ticket in Jira: down' : '' }) },
  } },
})
const dialog = async () => {
  const m = mount(CreateStreamModal, { projectId: 3, streams: [], onClose() {}, onCreated() {} })
  await m.settle()
  return m
}

test('the dialog offers "create one" only with a tracker that can create', async () => {
  offer = null
  assert.equal(all((await dialog()).tree, 'CreateLink').length, 0)
  offer = { name: 'Linear', can_create: false }
  assert.equal(all((await dialog()).tree, 'CreateLink').length, 0)
  offer = { name: 'Jira', can_create: true }
  const m = await dialog()
  assert.match(text(m.tree), /or create one in Jira\./)
  all(m.tree, 'CreateLink')[0].props.onClick()
  m.flush()
  assert.match(text(m.tree), /A new Jira ticket is created with it\./)
  all(m.tree, 'Button', /Create workstream/)[0].props.onClick()
  await m.settle()
  assert.equal(created.at(-1)[5], true)
  assert.deepEqual(toasts.map(t => t.description), ['Couldn’t create the ticket in Jira: down'])
})

test('a workspace that requires a key says so instead of "optional"', async () => {
  offer = null
  required = true
  const m = await dialog()
  assert.match(text(m.tree), /\(required\)/)
  assert.match(text(m.tree), /Without it, work waits until you link a ticket\./)
  required = false
  assert.match(text((await dialog()).tree), /\(optional\)/)
})

test('typing a key withdraws "create one"', async () => {
  offer = { name: 'Jira', can_create: true }
  const m = await dialog()
  all(m.tree, 'CreateLink')[0].props.onClick()
  m.flush()
  all(m.tree, 'Input').find(i => i.props.name === 'workstream-issue').props.onChange({ target: { value: 'UF-1' } })
  m.flush()
  assert.equal(all(m.tree, 'CreateLink').length, 0)
  all(m.tree, 'Button', /Create workstream/)[0].props.onClick()
  assert.equal(created.at(-1)[4], 'UF-1')
  assert.equal(created.at(-1)[5], false)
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
  '../../../services': { devtoolsService: { previewNaming: () => new Promise(() => {}), saveNaming: () => new Promise(() => {}) } },
})

test('Branches & PRs: two columns on a wide screen, the preview and tracker sticky on the right', () => {
  const saved = { branch_template: '', pr_title_template: '', commit_template: '',
    require_issue_key: false, issue_key_pattern: '', issue_key_required_in: [], issue_tracker: '', issue_tracker_scope: '',
    agents_create_issues: false, trackers: [] }
  const tree = mount(NamingSection, { workspaceId: 4, workspaceName: 'Acme', saved, draft: saved, setDraft() {}, onSaved() {} }).tree
  assert.equal(tree.type.name, 'Grid')
  assert.deepEqual(tree.props.templateColumns, { base: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) minmax(300px, 400px)' })
  const [edit, see] = tree.props.children
  assert.ok(all(edit, 'IssueKeyRule').length && all(edit, 'Button', /Save/).length)
  assert.deepEqual(see.props.position, { lg: 'sticky' })
  assert.deepEqual([all(see, 'NamingPreviewCard').length, all(see, 'IssueTracker').length], [1, 1])
})
