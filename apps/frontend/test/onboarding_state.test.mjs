// The setup checklist on a cloud project (R429, R431): the ring in the rail, whether the rail
// item shows at all, which step is open, and what "Setup repo" opens. The server writes every
// sentence on a step; this is the part the client decides, and none of it is visible in a
// single screenshot — it is what changes BETWEEN them.
//
// Run: node --test test/onboarding_state.test.mjs

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const outDir = mkdtempSync(join(tmpdir(), 'onboarding-state-'))
const src = readFileSync(join(here, '../src/pages/DevToolsPage/Onboarding/onboardingState.ts'), 'utf8')
writeFileSync(join(outDir, 'onboardingState.mjs'), transformSync(src, { loader: 'ts', format: 'esm' }).code)
const S = await import(join(outDir, 'onboardingState.mjs'))

const step = (key, state, extra = {}) => ({ key, state, title: key, detail: '', reason: '', action: null, ...extra })
const box = (online, seen = '2026-09-27T00:00:00Z', connecting = false) => ({ id: 1, name: 'build-01', os: 'Ubuntu 24.04', online, connecting, last_seen_at: seen })
const readiness = (steps, b, extra = {}) => ({
  complete: false, total: 4, poll_s: 5, workspace_id: 1, box: b, steps,
  done_count: steps.filter(s => s.state === 'done' || s.state === 'offline').length,
  ...extra,
})

const fresh = readiness([
  step('credentials', 'done'),
  step('box', 'waiting', { title: 'Connect a worker' }),
  step('rulebook', 'queued'),
  step('setup', 'blocked', { reason: 'Works out…', action: 'queue_setup' }),
], box(false, null))

const offline = readiness([
  step('credentials', 'done'),
  step('box', 'offline', { reason: 'Chat still works…' }),
  step('rulebook', 'queued'),
  step('setup', 'blocked', { reason: 'Works out…', action: 'queue_setup' }),
], box(false))

const allSet = readiness([
  step('credentials', 'done'), step('box', 'done'), step('rulebook', 'done'), step('setup', 'done'),
], box(true), { complete: true, poll_s: 30 })

test('a fresh project: the ring counts what is done and says Get started', () => {
  const v = S.ringView(fresh)
  assert.equal(v.done, 1)
  assert.equal(v.progress, 0.25)
  assert.equal(v.center, 'count')
  assert.equal(v.label, 'Get started')
  assert.equal(v.name, 'Setup checklist: 1 of 4 done')
  assert.equal(S.boxStatus(fresh), 'none')
})

test('no box yet: the box step waits, and setup’s "Open setup" is the open step', () => {
  const views = S.stepViews(fresh)
  assert.deepEqual(views.map(v => v.current), [false, false, false, true])
  assert.deepEqual(views.map(v => v.showBody), [false, false, false, true])
  assert.deepEqual(S.trailFor(fresh.steps[1]), { kind: 'change' })
  assert.equal(S.actionVariant(fresh.steps[3], fresh.steps), 'outline')
})

test('a box that just enrolled is connecting, not offline', () => {
  const r = readiness([
    step('credentials', 'done'), step('box', 'waiting'), step('rulebook', 'queued'),
    step('setup', 'blocked', { reason: 'Works out…', action: 'queue_setup' }),
  ], box(false, '2026-09-27T00:00:00Z', true))
  assert.equal(S.boxStatus(r), 'connecting')
  assert.equal(S.ringView(r).offline, false)
  assert.equal(S.railItemVisible(r, true), false)
})

test('a blocked setup offers Try again, solid', () => {
  const r = readiness([
    step('credentials', 'done'), step('box', 'done'), step('rulebook', 'done'),
    step('setup', 'blocked', { reason: 'vite.config.js has server.open…', action: 'retry_setup' }),
  ], box(true))
  const views = S.stepViews(r)
  assert.equal(views[3].current, true)
  assert.equal(S.ACTION_LABEL[r.steps[3].action], 'Try again')
  assert.equal(S.actionVariant(r.steps[3], r.steps), 'solid')
})

test('an offline box turns the ring amber and full, and its step stays open', () => {
  const v = S.ringView(offline)
  assert.equal(v.offline, true)
  assert.equal(v.progress, 1)
  assert.equal(v.center, 'warning')
  assert.equal(v.label, 'Worker offline')
  assert.equal(v.name, 'Worker offline: answers can’t see the code. Open the setup checklist.')
  // The offline box is not a done step in the words, whatever the ring draws (e2e #4).
  assert.equal(S.panelSubtitle(offline), 'Worker offline · 1 of 4 done')
  const views = S.stepViews(offline)
  assert.equal(views[1].showBody, true)
  assert.equal(views[1].current, false)
  assert.equal(views[3].current, true)
})

test('a failed step marks the ring and stays open beside the current one', () => {
  const r = readiness([
    step('credentials', 'done'), step('box', 'done'),
    step('rulebook', 'failed', { action: 'retry_rulebook' }),
    step('setup', 'todo', { reason: 'Works out…', action: 'start_setup' }),
  ], box(true))
  const v = S.ringView(r)
  assert.equal(v.failed, true)
  assert.equal(v.name, 'Setup checklist: 2 of 4 done. One step needs attention.')
  const views = S.stepViews(r)
  assert.equal(views[2].showBody, true)
  assert.equal(views[3].current, true)
  // One solid button: the retry. Setup steps back to outline.
  assert.equal(S.actionVariant(r.steps[2], r.steps), 'solid')
  assert.equal(S.actionVariant(r.steps[3], r.steps), 'outline')
})

test('a step that offers a press is the open one, ahead of a step that only has words', () => {
  const r = readiness([
    step('credentials', 'done'), step('repo', 'done'),
    step('rulebook', 'todo', { reason: 'Turn it on in the project’s settings.' }),
    step('setup', 'todo', { reason: 'Works out…', action: 'start_setup' }),
  ], null)
  const views = S.stepViews(r)
  assert.deepEqual(views.map(v => v.showBody), [false, false, false, true])
  assert.equal(S.actionVariant(r.steps[3], r.steps), 'solid')
  // With no press on offer anywhere, the words still open.
  const quiet = S.stepViews(readiness([step('rulebook', 'todo', { reason: 'Turned off' }), step('setup', 'done')], null))
  assert.deepEqual(quiet.map(v => v.showBody), [true, false])
})

test('4 of 4 says All set with a check', () => {
  const v = S.ringView(allSet)
  assert.equal(v.center, 'check')
  assert.equal(v.label, 'All set')
  assert.equal(v.progress, 1)
})

test('a dismissed checklist leaves the rail, and an offline box brings it back', () => {
  assert.equal(S.railItemVisible(allSet, false), true)
  assert.equal(S.railItemVisible(allSet, true), false)
  assert.equal(S.railItemVisible(offline, true), true)
  assert.equal(S.railItemVisible(null, false), false)
})

test('the checklist opens by itself once per project, never over Your box', () => {
  const first = { dismissed: false, opened: false, tab: 'chat' }
  assert.equal(S.opensOnArrival(fresh, first), true)
  assert.equal(S.opensOnArrival(fresh, { ...first, opened: true }), false)
  assert.equal(S.opensOnArrival(fresh, { ...first, tab: 'runner' }), false)
  assert.equal(S.opensOnArrival(allSet, first), false)
  assert.equal(S.opensOnArrival(null, first), false)
  assert.notEqual(S.openedKey(1), S.openedKey(2))
  assert.notEqual(S.openedKey(1), S.dismissedKey(1))
})

test('Setup repo opens the checklist until setup is done', () => {
  assert.equal(S.setupRepoOpensChecklist(fresh), true)
  assert.equal(S.setupRepoOpensChecklist(allSet), false)
  assert.equal(S.setupRepoOpensChecklist(null), false)
})

test('each step gets the control the mock puts beside it', () => {
  assert.deepEqual(S.trailFor(step('credentials', 'done')), { kind: 'go', tab: 'settings', section: 'providers', label: 'Manage' })
  assert.deepEqual(S.trailFor(step('box', 'offline')), { kind: 'change' })
  assert.deepEqual(S.trailFor(step('rulebook', 'done')), { kind: 'go', tab: 'settings', section: 'rulebook', label: 'View' })
  assert.equal(S.trailFor(step('rulebook', 'running')), null)
  assert.deepEqual(S.trailFor(step('setup', 'running')), { kind: 'go', tab: 'setup', label: 'Watch' })
  assert.deepEqual(S.trailFor(step('setup', 'done')), { kind: 'go', tab: 'setup', label: 'How to run' })
  assert.deepEqual(S.trailFor(step('setup', 'queued')), { kind: 'cancel' })
  assert.equal(S.ACTION_LABEL.queue_setup, 'Open setup', 'it opens How to run, where setup is queued: it must not promise to queue by itself')
})

test('the offline strip names what still answers', () => {
  assert.equal(S.otherSourcesLine(['Sentry', 'Postgres (read-only)']), 'Sentry and your other sources still work.')
  assert.equal(S.otherSourcesLine(['Sentry']), 'Sentry still works.')
  assert.equal(S.otherSourcesLine([]), '')
})

test('the picker says how long a box has been away, in the step’s words', () => {
  const now = Date.parse('2026-09-27T12:00:00Z')
  assert.equal(S.boxLine({ os: 'Ubuntu 22.04', online: false, last_seen_at: '2026-09-27T11:46:00Z' }, now), 'Ubuntu 22.04 · offline · 14 min ago')
  assert.equal(S.boxLine({ os: 'Ubuntu 24.04', online: true, last_seen_at: '2026-09-27T11:59:00Z' }, now), 'Ubuntu 24.04 · online')
  assert.equal(S.boxLine({ os: '', online: false, last_seen_at: null }, now), 'Not connected yet')
})

test('choosing another box asks first, in the words Settings › Box uses for the same move', () => {
  const other = { id: 2, name: 'mac-box', online: true, last_seen_at: '2026-09-27T11:59:00Z' }
  assert.deepEqual(S.moveConfirm('acme/web', 1, other), {
    title: 'Move acme/web to mac-box?',
    body: 'The code is copied first; chat switches when it lands.',
  })
  assert.match(S.moveConfirm('acme/web', 1, { ...other, online: false }).body, /offline: the move starts when it connects/)
  // The box it is already on, or no box yet, has nothing to move.
  assert.equal(S.moveConfirm('acme/web', 2, other), null)
  assert.equal(S.moveConfirm('acme/web', null, other), null)
})

// ── real-box e2e #2 (BUGS3 3/6): moving, picking, and managing boxes ─────────────────

const row = (id, name, online, extra = {}) => ({
  id, name, os: 'Ubuntu 22.04', online, last_seen_at: '2026-09-27T00:00:00Z',
  is_default: false, enrolled: true, token_prefix: 'vb_', ...extra,
})

test('while a move copies, the box step says where it is going, with a spinner', () => {
  const s = step('box', 'done', { title: 'Box', detail: 'mac · online' })
  assert.deepEqual(S.boxStepDuringMove(s, 'hetzner'), { ...s, state: 'running', detail: 'Moving to hetzner…' })
  assert.equal(S.boxStepDuringMove(s, null), s)
  const other = step('rulebook', 'done')
  assert.equal(S.boxStepDuringMove(other, 'hetzner'), other)
})

test('the box a move would start on is an online one, never an offline one first', () => {
  const others = [row(3, 'dead', false), row(4, 'live', true)]
  assert.equal(S.preferredBox(others)?.id, 4)
  assert.equal(S.preferredBox([row(3, 'dead', false)])?.id, 3)
  assert.equal(S.preferredBox([]), null)
})

test('any active member of THIS workspace manages its boxes', () => {
  const ws = (id, role, status = 'active') => ({ id, role, status })
  assert.equal(S.canManageBoxes([ws(1, 'owner')], 1), true)
  assert.equal(S.canManageBoxes([ws(1, 'admin')], 1), true)
  assert.equal(S.canManageBoxes([ws(1, 'member')], 1), true)
  assert.equal(S.canManageBoxes([ws(1, 'member', 'invited')], 1), false)
  assert.equal(S.canManageBoxes([ws(1, 'owner', 'suspended')], 1), false)
  assert.equal(S.canManageBoxes([ws(2, 'owner')], 1), false)
  assert.equal(S.canManageBoxes([ws(1, 'owner')], null), false)
})

test('only an active owner or admin adds, re-issues and removes boxes (R538)', () => {
  const ws = (id, role, status = 'active') => ({ id, role, status })
  assert.equal(S.canAdminBoxes([ws(1, 'owner')], 1), true)
  assert.equal(S.canAdminBoxes([ws(1, 'admin')], 1), true)
  assert.equal(S.canAdminBoxes([ws(1, 'member')], 1), false)
  assert.equal(S.canAdminBoxes([ws(1, 'admin', 'suspended')], 1), false)
  assert.equal(S.canAdminBoxes([ws(2, 'owner')], 1), false)
})

test('an admin can make the project’s online box the default, and remove an offline box', () => {
  const boxes = [row(1, 'mac', true), row(3, 'hetzner', false, { is_default: true }), row(5, 'new', false, { last_seen_at: null })]
  assert.deepEqual(S.boxAdminActions(boxes, 1, true, true).map(a => [a.kind, a.box.id]), [['default', 1], ['remove', 3]])
  assert.deepEqual(S.boxAdminActions(boxes, 1, false, false), [])
  // A member picks the default; removing a box is an admin's (R538).
  assert.deepEqual(S.boxAdminActions(boxes, 1, true, false).map(a => [a.kind, a.box.id]), [['default', 1]])
})

test('an admin can make ANY online box the default, not only the project’s own (e2e #4)', () => {
  const boxes = [row(1, 'dead', false, { is_default: true }), row(2, 'mine', true), row(3, 'new', true)]
  assert.deepEqual(S.boxAdminActions(boxes, 2, true, true).map(a => [a.kind, a.box.id]), [['default', 2], ['default', 3], ['remove', 1]])
})

test('picking the box it is on while a move is pending asks to take the move back (e2e #4)', () => {
  assert.deepEqual(S.stayConfirm(1, 'hetzner', row(1, 'mac', true)), {
    title: 'Stay on mac?',
    body: 'This cancels the move to hetzner. The project keeps running on mac.',
    action: 'Stay on mac',
  })
  // Nothing moving, or another box: not this question.
  assert.equal(S.stayConfirm(1, null, row(1, 'mac', true)), null)
  assert.equal(S.stayConfirm(1, 'hetzner', row(2, 'hetzner', true)), null)
})

test('no default offer for a box that already is one, or is offline; never remove the project’s own box', () => {
  const boxes = [row(1, 'mac', true, { is_default: true }), row(3, 'hetzner', false)]
  assert.deepEqual(S.boxAdminActions(boxes, 1, true, true).map(a => [a.kind, a.box.id]), [['remove', 3]])
  assert.deepEqual(S.boxAdminActions(boxes, 3, true, true).map(a => [a.kind, a.box.id]), [])
})

test('removing a box asks first and says what happens to it', () => {
  const c = S.removeConfirm(row(3, 'hetzner', false))
  assert.equal(c.title, 'Remove hetzner?')
  assert.match(c.body, /leaves this workspace/)
})

test('once a box is removed, the dialog says its agent is still on the server and how to take it off', () => {
  const n = S.removedNotice(row(3, 'hetzner', false))
  assert.deepEqual(n, {
    title: 'hetzner removed',
    body: 'Its agent and files are still on that server. To take them off, run this there:',
    caption: 'Removes the agent, its services, and the project clones, chats and logs on that server.',
  })
  // The command when the server could not be asked for its address: the box's own, no download.
  assert.equal(S.UNINSTALL_FALLBACK, 'sudo varic-box uninstall')
  // The question before the removal is not the notice after it.
  assert.equal(S.removeConfirm(row(3, 'hetzner', false)).title, 'Remove hetzner?')
})

// Real-box e2e #3, B6: the confirm kept Remove after the server refused with a 409.
test('a 409 is a refusal pressing again cannot change; a network blip is not', () => {
  assert.equal(S.isRefusal({ response: { status: 409 } }), true)
  assert.equal(S.isRefusal({ response: { status: 500 } }), false)
  assert.equal(S.isRefusal(new Error('Network Error')), false)
  assert.equal(S.isRefusal(null), false)
})

// Real-box e2e #3, B4: the checklist fell back to the old box ~20s after a move landed.
test('a move ends — so readiness is re-read — only when one was showing and it stopped copying', () => {
  assert.equal(S.moveEnded('hetzner', 'idle'), true)
  assert.equal(S.moveEnded('hetzner', 'failed'), true)
  assert.equal(S.moveEnded('hetzner', 'cloning'), false)
  assert.equal(S.moveEnded(null, 'idle'), false)
})

test('a first setup opens How to run for the mode chooser; only Try again runs from the checklist', () => {
  assert.equal(S.setupActionOpensTab(step('setup', 'todo', { action: 'start_setup' })), true)
  assert.equal(S.setupActionOpensTab(step('setup', 'blocked', { action: 'queue_setup' })), true)
  assert.equal(S.setupActionOpensTab(step('setup', 'failed', { action: 'retry_setup' })), false)
})

// A local project (the owner: "in local also we need same 1/4"): the same ring and panel, with
// the folder where the box was. The steps come from the orchestrator (`local_readiness.py`).
const local = readiness([
  step('credentials', 'done', { title: 'Claude' }),
  step('repo', 'done', { title: 'Project folder', detail: '~/code/app' }),
  step('rulebook', 'todo', { reason: 'Reads the repo once…', action: 'scan_rulebook' }),
  step('setup', 'todo', { reason: 'Works out…', action: 'start_setup' }),
], null, { workspace_id: null })

test('a local project: the same 2/4 ring, no box, and never "Worker offline"', () => {
  const v = S.ringView(local)
  assert.equal(`${v.done}/${v.total}`, '2/4')
  assert.equal(v.label, 'Get started')
  assert.equal(v.offline, false)
  assert.equal(S.boxStatus(local), 'none')
  assert.equal(S.isLocal(local), true)
  assert.equal(S.isLocal(fresh), false)
  assert.equal(S.panelSubtitle(local), '2 of 4 done')
  assert.equal(S.railItemVisible(local, false), false)  // no checklist on this computer (owner, 2026-09-30)
})

test('a local project: the rulebook scan is the open step, and its press is labelled', () => {
  const views = S.stepViews(local)
  assert.deepEqual(views.map(s => s.current), [false, false, true, false])
  assert.equal(S.ACTION_LABEL.scan_rulebook, 'Scan the repo')
  assert.equal(S.actionVariant(local.steps[2], local.steps), 'solid')
})

test('a local project: each step goes to its place', () => {
  assert.deepEqual(S.trailFor(local.steps[0]), { kind: 'go', tab: 'settings', section: 'providers', label: 'Manage' })
  assert.equal(S.trailFor(local.steps[1]), null)
  assert.deepEqual(S.trailFor(step('rulebook', 'done')), { kind: 'go', tab: 'settings', section: 'rulebook', label: 'View' })
  assert.equal(S.setupActionOpensTab(local.steps[3]), true)
  assert.deepEqual(S.trailFor(step('setup', 'waiting')), { kind: 'go', tab: 'setup', label: 'Open' })
  assert.equal(S.trailFor(step('setup', 'blocked', { action: 'queue_setup' })), null)
  assert.deepEqual(S.trailFor(step('setup', 'running')), { kind: 'go', tab: 'setup', label: 'Watch' })
})

test('the all-set line names the plane’s own steps', () => {
  assert.match(S.allSetLine(local), /folder is ready/)
  // The AI is named by its own step, never assumed to be Claude.
  assert.match(S.allSetLine(local), /^Claude is ready/)
  const own = { ...local, steps: [{ ...local.steps[0], title: 'Your server' }, ...local.steps.slice(1)] }
  assert.match(S.allSetLine(own), /^Your server is ready/)
  assert.doesNotMatch(S.allSetLine(local), /box/i)
  assert.match(S.allSetLine(allSet), /Your worker is connected/)
})

test('a project on this computer shows no checklist', () => {
  const local = readiness([step('credentials', 'todo'), step('repo', 'done'), step('rulebook', 'blocked'), step('setup', 'blocked')], null, { workspace_id: null })
  assert.equal(S.railItemVisible(local, false), false)
  assert.equal(S.opensOnArrival(local, { dismissed: false, opened: false, tab: 'chat' }), false)
  assert.equal(S.railItemVisible(fresh, false), true)  // a cloud project keeps it
})

// Settings › Box › Reinstall (2026-10-03): re-run the installer on the SAME box. The only route
// to a command used to be "Add a box", which enrolled a second box and left the project on the
// dead one.
test('Reinstall is offered to members on a box that has connected before, loudest when it is offline', () => {
  const b = (online, enrolled = true) => ({ name: 'web-03', online, enrolled })
  assert.equal(S.reinstallOffer(b(true), false), null, 'outsiders cannot mint a command')
  assert.equal(S.reinstallOffer(null, true), null)
  assert.equal(S.reinstallOffer(b(false, false), true), null, 'never connected: the checklist connects it')
  assert.deepEqual(S.reinstallOffer(b(true), true), { prominent: false, lead: '' })
  assert.deepEqual(S.reinstallOffer(b(false), true), { prominent: true, lead: 'Worker offline? Reinstall it.' })
})

test('the reinstall dialog says it keeps the box', () => {
  assert.equal(S.reinstallIntro('web-03'),
    'Run this on web-03 to reinstall or upgrade varic there. It keeps this worker and its projects.')
})

test('a box has arrived only once the command re-enrolled it and it is up', () => {
  const before = { token_prefix: 'vbh_aaaaaaaa' }
  assert.equal(S.enrolledSince({ online: true, token_prefix: 'vbh_aaaaaaaa' }, before), false,
    'an online box being reinstalled is not "reinstalled" until its token turns over')
  assert.equal(S.enrolledSince({ online: false, token_prefix: 'vbh_bbbbbbbb' }, before), false)
  assert.equal(S.enrolledSince({ online: true, token_prefix: 'vbh_bbbbbbbb' }, before), true)
  assert.equal(S.enrolledSince({ online: true, token_prefix: 'vbh_bbbbbbbb' }, { token_prefix: '' }), true,
    'a brand-new box starts with no token')
})

test('the AI step opens Settings → AI providers, and its button is its own act', () => {
  const go = (state, title) => S.trailFor(step('credentials', state, { title }))
  assert.deepEqual(go('todo', 'Connect Claude'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Connect Claude' })
  assert.deepEqual(go('todo', 'Reconnect Claude'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Reconnect Claude' })
  assert.deepEqual(go('todo', 'Check your API key'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Check your API key' })
  assert.deepEqual(go('todo', 'Connect OpenAI'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Connect OpenAI' })
  assert.deepEqual(go('todo', 'Connect Google Gemini'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Connect Google Gemini' })
  assert.deepEqual(go('todo', 'Connect Google Gemini and OpenAI'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Connect Google Gemini and OpenAI' })
  assert.deepEqual(go('done', 'OpenAI'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Manage' })
  assert.deepEqual(go('done', 'Claude'), { kind: 'go', tab: 'settings', section: 'providers', label: 'Manage' })
})

// Boxes page: the desktop's own workspace runs on This computer, so it adds no server; a box that
// never connected offers its install command again and is never made the default.
const boxRow = (over = {}) => ({ id: 2, name: 'box-1', os: '', online: false, last_seen_at: null, is_default: false,
  enrolled: false, token_prefix: '', this_computer: false, ...over })

test('the desktop plane adds no box; a cloud workspace does, for an admin', () => {
  assert.equal(S.canAddBox([boxRow({ id: 1, this_computer: true })], true), false)
  assert.equal(S.canAddBox([], true), true)
  assert.equal(S.canAddBox([boxRow()], false), false)
  assert.equal(S.canAddBox(null, true), false)
})

test('a box that never connected shows its install command and is no default candidate', () => {
  assert.deepEqual(S.boxRowActions(boxRow(), true, true), ['install', 'remove'])
  assert.deepEqual(S.boxRowActions(boxRow({ enrolled: true }), true, true), ['default', 'remove'])
  assert.deepEqual(S.boxRowActions(boxRow({ enrolled: true, is_default: true }), true, true), ['remove'])
  assert.deepEqual(S.boxRowActions(boxRow({ this_computer: true }), true, true), [])
  assert.deepEqual(S.boxRowActions(boxRow(), false, false), [])
})

test('a member sees no Show install command or Remove, only Make default (they 403)', () => {
  assert.deepEqual(S.boxRowActions(boxRow(), true, false), [])
  assert.deepEqual(S.boxRowActions(boxRow({ enrolled: true }), true, false), ['default'])
  const page = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceBoxes/index.tsx'), 'utf8')
  assert.match(page, /canAddBox\(boxes, admin\)/)
  assert.match(page, /setAdmin\(canAdminBoxes\(ws, /)
  const picker = readFileSync(join(here, '../src/pages/DevToolsPage/Onboarding/index.tsx'), 'utf8')
  assert.match(picker, /onAddServer=\{admin \? openAddServer : undefined\}/)
})

test('closing "Add a box" re-reads the list, so the box it minted shows', () => {
  // e2e 2026-10-19: Cancel left "This workspace has no worker yet." over a minted box-1; each
  // further "+ Add a worker" minted box-2, box-3… that nobody saw until the page was left.
  const page = readFileSync(join(here, '../src/pages/DevToolsPage/WorkspaceBoxes/index.tsx'), 'utf8')
  const modal = page.slice(page.indexOf('<AddServerModal'), page.indexOf('/>', page.indexOf('<AddServerModal')))
  assert.match(modal, /onCancel=\{\(\) => \{ server\.cancel\(\); load\(\) \}\}/)
  assert.match(modal, /onClose=\{\(\) => \{ server\.close\(\); load\(\) \}\}/)
})
