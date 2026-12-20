// The desktop's New workspace page: Local or Cloud, one name, one solid button — and where Cloud
// goes on the Varic server for each answer the shell gives about it.
//
// Run: node --test apps/frontend/test/new_workspace_page.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const href = await load(`${SRC}utils/signupHref.ts`)
const list = (state, more = {}) => ({ origin: 'https://app.varic.ai', host: 'app.varic.ai', state, ever: false, email: '', workspaces: [], ...more })
globalThis.Event ??= class {}

async function page(team, query = 'kind=team') {
  const log = { opened: [], chose: [], made: [], went: [] }
  globalThis.window = { dispatchEvent() {}, varic: { teamWorkspaces: async () => team, chooseServer: async o => { log.chose.push(o); return { ok: true } } } }
  const { default: Page } = await load(`${SRC}pages/NewWorkspacePage.tsx`, {
    'react-router-dom': { Navigate: function Navigate() {}, useNavigate: () => to => log.went.push(to), useSearchParams: () => [new URLSearchParams(query)] },
    '../utils/runnerStatus': { isAppBackendHost: () => true },
    '../utils/signupHref': href,
    '../utils/activeWorkspace': { WORKSPACES_CHANGED: 'changed' },
    '../services/devtoolsService': { devtoolsService: { createWorkspace: async n => { log.made.push(n); return { id: 5 } }, activateWorkspace: async () => ({}) } },
    '../components/WorkspaceSwitcher/teamOpen': { openTeam: async p => { log.opened.push(p); return '' } },
    '../components/WorkspaceSwitcher/teamGroup': { useTeamList: () => ({ list: team }) },
  })
  const h = mount(Page().type)
  return Object.assign(h, log, {
    cards: () => [...walk(h.tree)].find(n => kind(n) === 'ChoiceCards'),
    input: () => [...walk(h.tree)].find(n => kind(n) === 'Input'),
    button: re => all(h.tree, 'Button', re)[0],
    type(v) { h.input().props.onChange({ target: { value: v } }); h.flush() },
    async submit() { [...walk(h.tree)].find(n => n.props.as === 'form').props.onSubmit({ preventDefault() {} }); await h.settle() },
  })
}

test('nothing is picked until asked; both kinds show the same four facts', async () => {
  const h = await page(list('out'), '')
  assert.equal(h.cards().props.value, '')
  assert.equal(h.input(), undefined, 'no name before a pick')
  for (const c of h.cards().props.items) assert.match(text(c.description), /^Who.*Code.*AI.*Account/)
  assert.deepEqual(h.cards().props.items.map(c => text(c.title)), ['Local, on this computer', 'Cloud, on a Varic server'])
})

test('the name keeps its text when the pick changes; focus starts in it only when Cloud was asked for', async () => {
  const h = await page(list('out'), '')
  h.cards().props.onChange('personal'); h.flush()
  assert.equal(h.input().props.autoFocus, false, 'focus stays on the card')
  h.type('Acme')
  h.cards().props.onChange('team'); h.flush()
  assert.equal(h.input().props.value, 'Acme')
  assert.equal((await page(list('out'))).input().props.autoFocus, true)
  assert.equal((await page(list('out'), 'kind=team&name=Acme%20%26%20Co')).input().props.value, 'Acme & Co', 'back from a server change')
})

test('Back is there before a pick, and leaves; in the form only the solid button submits', async () => {
  const h = await page(list('out'), '')
  globalThis.window.history = { state: { idx: 1 } }
  h.button(/^Back$/).props.onClick()
  globalThis.window.history = { state: { idx: 0 } }
  h.button(/^Back$/).props.onClick()
  assert.deepEqual(h.went, [-1, '/devtools'], 'the page before, or the workspace when there is none')
  h.cards().props.onChange('team'); h.flush()
  const form = [...walk(h.tree)].find(n => n.props?.as === 'form')
  assert.deepEqual(all(form, 'Button').map(b => [text(b), b.props.type]),
    [['Continue', 'submit'], ['Cancel', 'button'], ['Use your own server', 'button']])
})

test('Local is made on this computer and opens', async () => {
  const h = await page(list('out'), '')
  h.cards().props.onChange('personal'); h.flush(); h.type(' Side ')
  await h.submit()
  assert.deepEqual([h.made, h.went, h.opened], [['Side'], ['/devtools'], []])
})

test('signed out: a visible Sign in row above the name', async () => {
  const h = await page(list('out'))
  const said = text(h.tree)
  assert.ok(said.indexOf('Already have an account, or joining a team?') < said.indexOf('Or start a new workspace'))
  const nodes = [...walk(h.tree)]
  assert.ok(nodes.indexOf(h.button(/^Sign in$/)) < nodes.indexOf(h.input()), 'above the name field')
  assert.equal(h.button(/^Sign in$/).props.variant, 'outline')
  h.button(/^Sign in$/).props.onClick()
  assert.deepEqual(h.opened, ['/login?next=%2Fonboarding'])
})

test('signed in: no Sign in row, and who is signed in', async () => {
  const h = await page(list('in', { ever: true, email: 'a@b.co' }))
  assert.equal(h.button(/^Sign in$/), undefined)
  assert.doesNotMatch(text(h.tree), /Or start a new workspace/)
  assert.match(text(h.tree), /Signed in as a@b\.co/)
})

test('Continue: sign-up the first time, sign-in after that, the create step when signed in — the name with each', async () => {
  const to = async (team) => { const h = await page(team); h.type('A & B 100%'); await h.submit(); return h.opened[0] }
  assert.equal(await to(list('out')), '/signup?workspace=A%20%26%20B%20100%25')
  assert.equal(await to(list('in')), '/onboarding?mode=add&step=create&name=A%20%26%20B%20100%25')
  assert.equal(await to(list('unreachable', { ever: true })), '/onboarding?mode=add&step=create&name=A%20%26%20B%20100%25')
  const login = new URL(await to(list('out', { ever: true })), 'https://app.varic.ai')
  assert.equal(login.pathname, '/login')
  assert.equal(href.safeNext(login.searchParams.get('next'), login.origin), '/onboarding?mode=add&step=create&name=A%20%26%20B%20100%25')
  const known = await page(list('out', { ever: true }))
  assert.ok(known.button(/^Continue to sign in$/))
})

test('an empty name: the button is off, and Enter says what is missing', async () => {
  const h = await page(list('out'))
  assert.equal(h.button(/^Continue$/).props.disabled, true)
  h.input().props.onKeyDown({ key: 'Enter' }); h.flush()
  assert.equal([...walk(h.tree)].find(n => kind(n) === 'Field').props.invalid, true)
  await h.submit()
  assert.deepEqual(h.opened, [])
})

test('another server: a quiet link that takes the name; fixed by IT, plain text', async () => {
  const h = await page(list('out'))
  h.type('Acme')
  h.button(/^Use your own server$/).props.onClick()
  assert.deepEqual(h.chose, [{ workspaceName: 'Acme' }])
  const fixed = await page(list('unreachable', { locked: true }))
  assert.equal(fixed.button(/^Use your own server$/), undefined)
  assert.match(text(fixed.tree), /Server: app\.varic\.ai/)
  assert.match(text(fixed.tree), /Couldn’t reach app\.varic\.ai\. Check your connection\.$|Couldn’t reach app\.varic\.ai\. Check your connection\.Continue/)
})

test('no server set: one button, which chooses it — no name needed', async () => {
  const h = await page(list('none', { host: '' }))
  assert.equal(h.button(/^Choose a server…$/).props.disabled, false)
  assert.doesNotMatch(text(h.tree), /Server:|Already have an account/)
  await h.submit()
  assert.deepEqual(h.chose, [{ workspaceName: '' }])
})
