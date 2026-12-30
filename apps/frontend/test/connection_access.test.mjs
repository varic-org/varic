// Who can use a connection, decided without a DOM: which rows this person may use, what a
// limited row says, the order and the fixed rows of the dialog's list, its count, and the
// body Save sends. The React half (AccessDialog.tsx) renders what this decides.
//
// Pure-logic tests in the frontend's `node --test test/` convention (see
// source_picker.test.mjs): esbuild strips the types and node's built-in runner executes.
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
const { transformSync } = createRequire(import.meta.url)('esbuild')
const out = mkdtempSync(join(tmpdir(), 'connection-access-test-'))
const SRC = join(here, '../src')
const compile = (src, name, edit = (s) => s) => {
  const file = join(out, name)
  writeFileSync(file, transformSync(edit(readFileSync(join(SRC, src), 'utf8')), { loader: 'ts', format: 'esm' }).code)
  return file
}

const HOST = compile('utils/runnerStatus.ts', 'runnerStatus.mjs')
const ACCESS = compile('utils/connectionAccess.ts', 'connectionAccess.mjs', s => s.replace("'./runnerStatus'", `'${HOST}'`))
const { canUse, usable, isLimited, limitedHere, accessHere } = await import(ACCESS)
const { kindHere } = await import(compile('components/WorkspaceKind/kind.ts', 'kind.mjs',
  s => s.replace("'../../utils/runnerStatus'", `'${HOST}'`)))
const A = await import(compile('pages/DevToolsPage/IntegrationsTab/access.ts', 'access.mjs',
  s => s.replace("'../../../utils/connectionAccess'", `'${ACCESS}'`)))
const { quietLine, builderLine, CHANGE_NOTE, LIMITED_NOTE, NO_ACCESS_NOTE } = await import(compile(
  'pages/DevToolsPage/AgentsLocalTab/sourceAccess.ts', 'sourceAccess.mjs'))

const row = (over) => ({ id: 1, integration: 'http', name: 'Jira', public_config: {}, ...over })

// ── the one reader ───────────────────────────────────────────────────────────

test('a row is usable unless the server says it is not — an older server says nothing', () => {
  assert.equal(canUse(row({})), true)
  assert.equal(canUse(row({ can_use: true })), true)
  assert.equal(canUse(row({ can_use: false })), false)
  assert.deepEqual(usable([row({ id: 1 }), row({ id: 2, can_use: false })]).map(r => r.id), [1])
  assert.equal(isLimited(row({ access: 'restricted' })), true)
  assert.equal(isLimited(row({ access: 'everyone' })), false)
  assert.equal(isLimited(row({})), false)
})

test('`can_use` is read in the one helper and nowhere else in the app', () => {
  const { readdirSync, statSync } = createRequire(import.meta.url)('node:fs')
  const walk = (dir, found = []) => {
    for (const name of readdirSync(dir)) {
      const full = join(dir, name)
      if (statSync(full).isDirectory()) walk(full, found)
      else if (/\.(ts|tsx)$/.test(full)) found.push(full)
    }
    return found
  }
  const files = walk(SRC)
  assert.ok(files.length > 100, `walked only ${files.length} files`)
  // The type that declares the field, and the helper that reads it.
  const allowed = new Set(['services/connectionTypes.ts', 'utils/connectionAccess.ts'])
  const said = files.filter(f => /\bcan_use\b/.test(readFileSync(f, 'utf8'))).map(f => f.slice(SRC.length + 1))
  assert.deepEqual(said.filter(f => !allowed.has(f)), [])
})

// ── the Integrations row ─────────────────────────────────────────────────────

test('a row its reader can use says who can use it, limited or not', () => {
  const chosen = { label: 'Chosen people', limited: true }
  assert.deepEqual(A.whoOf(row({ access: 'restricted', can_use: true })), chosen)
  assert.deepEqual(A.whoOf(row({ access: 'everyone', can_use: true })), { label: 'Everyone', limited: false })
  assert.deepEqual(A.whoOf(row({})), { label: 'Everyone', limited: false })
  assert.equal(A.whoOf(row({ access: 'restricted', can_use: false })), null)
})

test('a closed row is named by its kind and wears the mark its remaining details allow', () => {
  const db = row({ integration: 'database', kind: 'database', public_config: { engine: 'Postgres' } })
  const source = row({ kind: 'source', public_config: { preset: 'sentry' } })
  assert.deepEqual([A.closedType(db), A.closedMark(db)], ['Database', 'postgres'])
  assert.deepEqual([A.closedType(source), A.closedMark(source)], ['Source', 'sentry'])
  assert.equal(A.closedMark(row({ integration: 'mongodb', kind: 'database', public_config: { hosted: 'mongodb' } })), 'mongodb')
  assert.equal(A.closedMark(row({ kind: 'source' })), 'http')
})

test('no word the page shows is one of the internal ones', () => {
  const said = JSON.stringify([A.WHO_CHOSEN, A.WHO_EVERYONE, A.CLOSED_SENTENCE, A.SHARE, A.COPY.sub, A.COPY.everyone, A.COPY.chosen,
    A.COPY.title('x'), A.COPY.warning('x'), A.COPY.savedChosen('x'), A.COPY.savedEveryone('x'), A.COPY.saveFailed('x'),
    A.COPY.gone('x'), A.COPY.loadFailed('x'), A.COPY.teamFailed, A.COPY.nobody, LIMITED_NOTE, NO_ACCESS_NOTE,
    A.COPY.losing('Asha', ['Notes'], 'x'), A.COPY.saveAnyway, builderLine('Asha'), builderLine(''),
    A.summaryLine('restricted', [])])
  assert.doesNotMatch(said, /\b(acl|grant|restricted|redacted|permission)/i)
})

test('in a Local workspace nothing is limited, whatever a row says', () => {
  globalThis.window = { varic: { backend: 'django' } }
  try {
    assert.equal(accessHere(), false)
    assert.equal(isLimited(row({ access: 'restricted' })), false)
    assert.equal(limitedHere(true), false)
    assert.equal(A.whoOf(row({ access: 'restricted', can_use: true })), null)
    assert.equal(A.whoOf(row({ access: 'everyone', can_use: true })), null)
  } finally { delete globalThis.window }
  assert.deepEqual([accessHere(), limitedHere(true), limitedHere(undefined)], [true, true, false])
})

test('"chosen people" is offered exactly where the workspace is a Cloud one', () => {
  const hosts = [undefined, {}, { varic: { backend: 'django' } }, { varic: { backend: 'fastapi' } }]
  for (const host of hosts) {
    if (host) globalThis.window = host
    try { assert.equal(accessHere(), kindHere() === 'cloud', JSON.stringify(host)) } finally { delete globalThis.window }
  }
})

test('a tick for someone who has left is dropped once the team is known, and never before', () => {
  assert.deepEqual(A.stillPickable(access(), roster, 5, [3, 4, 6, 99]), [3, 4, 6])
  assert.deepEqual(A.stillPickable(access(), roster.filter(p => p.user_id !== 4), 5, [3, 4]), [3])
  const same = [3, 4]
  assert.equal(A.stillPickable(access(), roster, 5, same), same)
  assert.equal(A.stillPickable(access(), null, 5, same), same)
})

test('a row and its dialog agree on the Share button focus returns to', () => {
  assert.equal(A.shareButtonId(7), 'connection-7-share')
  assert.notEqual(A.shareButtonId(7), A.shareButtonId(8))
})

// ── the dialog's list ────────────────────────────────────────────────────────

const person = (user_id, username, status = 'active') => ({ user_id, username, email: `${username}@acme.com`, status })
const priya = { user_id: 1, username: 'priya', email: 'priya@acme.com', role: 'owner' }
const adam = { user_id: 2, username: 'adam', email: 'adam@acme.com', role: 'admin' }
const roster = [person(1, 'priya'), person(2, 'adam'), person(3, 'maya'), person(4, 'tom'), person(5, 'zed'),
  person(6, 'lena', 'suspended'), person(7, 'omar', 'suspended')]
const access = (over = {}) => ({
  access: 'restricted', can_use: true, can_manage_access: true, refusal: null, always: [priya, adam],
  members: [{ kind: 'member', ...person(3, 'maya') }, { kind: 'member', ...person(6, 'lena', 'suspended') }],
  ...over,
})
const names = (people) => people.rows.map(r => r.name)

test('the list runs: you, who always can, the people it is given to, then the rest', () => {
  const people = A.peopleRows(access(), roster, 5, [3, 6])
  assert.deepEqual(names(people), ['zed', 'adam', 'priya', 'lena', 'maya', 'tom'])
  assert.deepEqual(people.rows.map(r => r.badge), ['You · always', 'Admin · always', 'Owner · always', 'Suspended', '', ''])
  assert.deepEqual(people.rows.map(r => r.fixed), [true, true, true, false, false, false])
  assert.deepEqual(people.rows.map(r => r.checked), [true, true, true, true, true, false])
  assert.equal(people.pickable, 3)
})

test('ticking and unticking moves nobody: the order is the one it opened with', () => {
  assert.deepEqual(names(A.peopleRows(access(), roster, 5, [4])), ['zed', 'adam', 'priya', 'lena', 'maya', 'tom'])
  assert.deepEqual(names(A.peopleRows(access({ members: [{ kind: 'member', ...person(4, 'tom') }] }), roster, 5, [])),
    ['zed', 'adam', 'priya', 'tom', 'maya'])
})

test('an owner or admin looking at it is "You", once, among those who always can', () => {
  const people = A.peopleRows(access(), roster, 1, [3])
  assert.deepEqual(people.rows.filter(r => r.fixed).map(r => [r.name, r.badge]),
    [['priya', 'You · always'], ['adam', 'Admin · always']])
})

test('a suspended person is listed only while it is given to them, and can be unticked', () => {
  const people = A.peopleRows(access(), roster, 1, [3])
  const lena = people.rows.find(r => r.name === 'lena')
  assert.deepEqual([lena.checked, lena.fixed, lena.suspended], [false, false, true])
  assert.equal(names(people).includes('omar'), false)
})

test('a search hides only the active members, and says when it matches none', () => {
  assert.deepEqual(names(A.peopleRows(access(), roster, 5, [3, 6], 'TOM')), ['zed', 'adam', 'priya', 'lena', 'tom'])
  assert.deepEqual(names(A.peopleRows(access(), roster, 5, [3, 6], 'maya@acme')), ['zed', 'adam', 'priya', 'lena', 'maya'])
  const none = A.peopleRows(access(), roster, 5, [3, 6], 'nobody')
  assert.deepEqual([names(none), none.noMatch, none.pickable], [['zed', 'adam', 'priya', 'lena'], true, 3])
  assert.equal(A.peopleRows(access(), roster, 5, [3, 6]).noMatch, false)
})

test('when the team list fails, the people it is already given to still show', () => {
  const people = A.peopleRows(access(), null, 1, [3, 6])
  assert.deepEqual(names(people), ['priya', 'adam', 'lena', 'maya'])
})

test('a workspace of one has nobody to pick', () => {
  const alone = access({ access: 'everyone', always: [priya], members: [] })
  const people = A.peopleRows(alone, [person(1, 'priya')], 1, [])
  assert.deepEqual([names(people), people.pickable, people.noMatch], [['priya'], 0, false])
})

// ── the count, the dirty check and the body ──────────────────────────────────

test('the count is who can use it once saved: a suspended person cannot', () => {
  const rows = (ticked) => A.peopleRows(access(), roster, 5, ticked).rows
  assert.equal(A.summaryLine('everyone', rows([3])), 'Everyone in the workspace can use this')
  assert.equal(A.summaryLine('restricted', rows([3, 6])), '4 people can use this')
  assert.equal(A.summaryLine('restricted', rows([])), '3 people can use this')
  const solo = A.peopleRows(access({ always: [priya], members: [] }), [person(1, 'priya')], 1, []).rows
  assert.equal(A.summaryLine('restricted', solo), 'Only you can use this')
})

test('the draft opens on what is saved, without the people who always can', () => {
  assert.deepEqual(A.draftOf(access(), 5), { choice: 'restricted', ticked: [3, 6] })
  const withMe = access({ members: [{ kind: 'member', ...person(3, 'maya') }, { kind: 'member', ...person(5, 'zed') }] })
  assert.deepEqual(A.draftOf(withMe, 5), { choice: 'restricted', ticked: [3] })
  assert.deepEqual(A.draftOf(access({ access: 'everyone', members: [] }), 1), { choice: 'everyone', ticked: [] })
})

test('Save is offered only when the choice or the set of people changed', () => {
  const saved = access()
  assert.equal(A.changed(saved, { choice: 'restricted', ticked: [6, 3] }, 5), false)
  assert.equal(A.changed(saved, { choice: 'restricted', ticked: [3] }, 5), true)
  assert.equal(A.changed(saved, { choice: 'restricted', ticked: [3, 6, 4] }, 5), true)
  assert.equal(A.changed(saved, { choice: 'everyone', ticked: [3, 6] }, 5), true)
  const open = access({ access: 'everyone', members: [] })
  assert.equal(A.changed(open, { choice: 'everyone', ticked: [4] }, 5), false)
  assert.equal(A.changed(open, { choice: 'restricted', ticked: [] }, 5), true)
})

test('Save sends the choice, and for chosen people exactly the ticked ones', () => {
  assert.deepEqual(A.bodyOf({ choice: 'everyone', ticked: [3, 4] }), { access: 'everyone' })
  assert.deepEqual(A.bodyOf({ choice: 'restricted', ticked: [4, 3, 4] }), { access: 'restricted', user_ids: [3, 4] })
  assert.deepEqual(A.bodyOf({ choice: 'restricted', ticked: [] }), { access: 'restricted', user_ids: [] })
})

test('before a save, each builder who would lose it is named with their agents', () => {
  const losing = [
    { user_id: 3, name: 'Asha Rao', agents: [{ id: 11, name: 'Notes' }, { id: 12, name: 'Triage' }] },
    { user_id: 4, name: 'tom', agents: [{ id: 13, name: 'Ops' }] },
  ]
  assert.deepEqual(A.losingLines(losing, 'Payroll DB'), [
    "Asha Rao's agents Notes, Triage will no longer be able to use Payroll DB.",
    "tom's agent Ops will no longer be able to use Payroll DB.",
  ])
  assert.deepEqual(A.losingLines([], 'Payroll DB'), [])
})

// ── the agent's Sources card ─────────────────────────────────────────────────

test('a limited source says so under its name, unless a louder line is already there', () => {
  assert.equal(quietLine(false, true), LIMITED_NOTE)
  assert.equal(quietLine(true, true), CHANGE_NOTE)
  assert.equal(quietLine(false, false), '')
  assert.equal(quietLine(false, undefined), '')
})

test('a source the viewer cannot use says so, louder than any other quiet line', () => {
  assert.equal(NO_ACCESS_NOTE, "You don't have access to this source.")
  assert.equal(LIMITED_NOTE, 'Limited to chosen people. The agent uses it only when one of them asks.')
  assert.equal(quietLine(true, true, true), NO_ACCESS_NOTE)
  assert.equal(quietLine(false, false, true), NO_ACCESS_NOTE)
  assert.equal(quietLine(true, true, false), CHANGE_NOTE)
  assert.equal(quietLine(false, true, false), LIMITED_NOTE)
})

test('the agent screen says whose access a run nobody asks for uses', () => {
  assert.equal(builderLine('Asha Rao'), "Runs nobody asks for use Asha Rao's access.")
  assert.equal(builderLine(''), 'Runs nobody asks for use only sources open to everyone.')
  assert.equal(builderLine(undefined), 'Runs nobody asks for use only sources open to everyone.')
})
