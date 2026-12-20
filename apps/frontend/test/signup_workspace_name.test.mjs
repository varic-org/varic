// A workspace named before sign-up keeps its name through the account, the code and "Sign in",
// and is made once: by sign-up itself, never by a second naming screen.
//
// Run: node --test apps/frontend/test/signup_workspace_name.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { all, kind, load, mount, text, walk } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const O = 'https://app.varic.ai'
globalThis.window = { location: { origin: O, host: 'app.varic.ai' } }
const href = await load(`${SRC}utils/signupHref.ts`)
const submit = async h => { [...walk(h.tree)].find(n => n.type === 'form').props.onSubmit({ preventDefault() {} }); await h.settle() }

async function signup(query, answer = {}) {
  const calls = [], went = []
  const { default: Page } = await load(`${SRC}pages/SignupPage.tsx`, {
    'react-router-dom': { useNavigate: () => (to, o) => went.push([to, o?.state]), useSearchParams: () => [new URLSearchParams(query)] },
    '../utils/signupHref': href, '../design-system': { colors: {} },
    '../auth/CloudSessionContext': { useCloudSessionControls: () => ({ markConnected() {} }) },
    '../services/devtoolsService': { devtoolsService: { login: async () => ({}),
      signup: async (...a) => { calls.push(a); return { email: a[0], verification_required: true, ...answer } } } },
  })
  const h = mount(Page)
  const inputs = () => [...walk(h.tree)].filter(n => kind(n) === 'Input')
  inputs()[0].props.onChange({ target: { value: 'a@b.co' } })
  inputs()[1].props.onChange({ target: { value: 'pw' } })
  h.flush()
  return Object.assign(h, { calls, went })
}

async function verify(query, state) {
  const went = []
  const { default: Page } = await load(`${SRC}pages/VerifyEmailPage.tsx`, {
    'react-router-dom': { useNavigate: () => to => went.push(to), useLocation: () => ({ state }), useSearchParams: () => [new URLSearchParams(query)] },
    '../utils/signupHref': href, '../design-system': { colors: {} },
    '../services/devtoolsService': { devtoolsService: { seedCsrf: async () => {}, verifyEmail: async () => {} } },
  })
  return Object.assign(mount(Page), { went })
}

test('sign-up sends the name, shows it, and hands it to the code screen, which opens AI Chat', async () => {
  const h = await signup('workspace=Acme%20%26%20Co')
  assert.match(text(h.tree), /Create your accountSo your team can join Acme & Co and work together in one space/)
  assert.ok([...walk(h.tree)].some(n => kind(n) === 'KindBadge'))
  await submit(h)
  assert.deepEqual(h.calls, [['a@b.co', 'pw', undefined, 'Acme & Co']])
  const [to, state] = h.went[0]
  assert.equal(state.workspace, 'Acme & Co')
  const v = await verify(new URL(to, O).search, state)
  assert.match(text(v.tree), /Check your emailEnter the 6-digit code we sent to a@b\.co\. Then Acme & Co is ready\./)
  assert.ok(all(v.tree, 'Button', /^Open Acme & Co$/)[0])
  await submit(v)
  assert.deepEqual(v.went, ['/devtools'], 'straight in: no second naming screen')
})

test('the development code path carries it too', async () => {
  const h = await signup('workspace=Acme', { dev_code: '123456' })
  await submit(h)
  all(h.tree, 'Button', /^Continue$/)[0].props.onClick()
  assert.deepEqual(h.went[0][1], { email: 'a@b.co', workspace: 'Acme', devCode: '123456' })
})

test('"Already have an account? Sign in" keeps the name; an invitation wins over it', async () => {
  const signIn = h => { all(h.tree, 'Button', /^Already have an account\? Sign in$/)[0].props.onClick(); return href.safeNext(new URL(h.went[0][0], O).searchParams.get('next'), O) }
  assert.equal(signIn(await signup('workspace=Acme')), '/onboarding?mode=add&step=create&name=Acme')
  const invited = await signup('workspace=Acme&invite_token=tok')
  assert.doesNotMatch(text(invited.tree), /Acme/)
  assert.equal(signIn(invited), '/invite/tok')
  await submit(invited)
  assert.deepEqual(invited.calls, [['a@b.co', 'pw', 'tok', undefined]])
})

test('with no name both screens read as they did', async () => {
  const h = await signup('')
  assert.match(text(h.tree), /Create your Varic account\./)
  const v = await verify('next=/devtools', null)
  assert.match(text(v.tree), /Enter the 6-digit code we sent to your email address\./)
  assert.ok(all(v.tree, 'Button', /^Verify email$/)[0])
})

test('the server’s create step opens with the name filled in and makes nothing by itself', async () => {
  const made = []
  const { default: Page } = await load(`${SRC}pages/OnboardingPage/index.tsx`, {
    '../../utils/runnerStatus': { isCloudWindowHost: () => true },
    '../../services': { devtoolsService: { listWorkspaces: async () => [], workspaceSuggestions: async () => [], createWorkspace: async (...a) => { made.push(a); return { id: 1 } } } },
  })
  const h = mount(Page, { mode: 'add', initialStep: 'create', initialName: 'Acme Co', onComplete() {}, onCancel() {} })
  await h.settle()
  assert.match(text(h.tree), /Create a cloud workspace/)
  assert.equal([...walk(h.tree)].find(n => kind(n) === 'Input').props.value, 'Acme Co')
  assert.deepEqual(made, [])
  assert.equal([...walk(h.tree)].some(n => kind(n) === 'Checkbox'), false)
  all(h.tree, 'Button', /^Create workspace$/)[0].props.onClick()
  await h.settle()
  assert.deepEqual(made, [['Acme Co', false, 'acme-co']])
})
