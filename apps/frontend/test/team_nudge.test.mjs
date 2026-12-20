// The invitations to bring a team: when each comes, that each stops, and that nothing shows to
// someone who has a Cloud workspace.
//
// Run: node --test apps/frontend/test/team_nudge.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load, mount } from '../test-support/hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/components/TeamNudge/', import.meta.url))
const { bannerDue, popupDue, welcomeDue } = await load(`${DIR}schedule.ts`)
const H = 3_600_000

test('five popups, each counted from the last close, then none', () => {
  let s = { first: 1 }
  let at = 1
  for (const [n, hours] of [24, 48, 120, 168, 240].entries()) {
    assert.equal(popupDue(s, at + hours * H - 1), null)
    assert.equal(popupDue(s, at + hours * H), n)
    at += hours * H + 5
    s = { ...s, shown: n + 1, closed: at }
  }
  assert.equal(popupDue(s, at + 1000 * H), null)
  assert.equal(bannerDue(s, at), true, 'the banner stays')
})

test('the banner: 3 minutes after the first page, 7 days after "Later", not after "never"', () => {
  assert.equal(welcomeDue({}), true)
  assert.equal(welcomeDue({ first: 1 }), false)
  const at = (s, ms) => bannerDue({ first: 1, ...s }, ms)
  assert.deepEqual([bannerDue({}, 99 * H), at({}, 3 * 60_000), at({}, 3 * 60_000 + 1)], [false, false, true])
  assert.deepEqual([at({ later: 1 }, 167 * H), at({ later: 1 }, 169 * H)], [false, true])
  assert.deepEqual([popupDue({ first: 1, never: true }, 99 * H), at({ never: true }, 99 * H)], [null, false])
})

const NONE = { state: 'none', ever: false, workspaces: [] }
/** The store on a fresh page whose computer remembers `teamNudge`. */
async function page({ teamNudge, team = NONE, focused = null, bridge = {}, hadTeam = false } = {}) {
  const saved = []
  const on = {}
  globalThis.window = {
    location: { pathname: '/devtools' }, addEventListener: (k, f) => { on[k] = f }, clearTimeout() {}, setTimeout: (f, ms) => { on.alarm = { f, ms } },
    varic: { getConfig: async () => ({ teamNudge, hadTeam }), teamWorkspaces: async () => team, saveTeamNudge: async s => { saved.push(s) }, ...bridge },
  }
  globalThis.document = { activeElement: focused, querySelector: () => null }
  const store = await load(`${DIR}store.ts`)
  const view = mount(() => store.useNudges())
  return { store, saved, on, settle: () => view.settle() }
}
const DUE = { first: 1 }

test('first launch: the page, saved once answered; the banner comes by itself 3 minutes on', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: 1000 * H })
  const p = await page()
  assert.deepEqual(await p.settle(), { welcome: true, banner: false, popup: null, alone: true })
  p.store.welcomeAnswered()
  assert.deepEqual(await p.settle(), { welcome: false, banner: false, popup: null, alone: true })
  assert.equal(p.saved.at(-1).first, 1000 * H)
  assert.equal(p.on.alarm.ms, 3 * 60_000)
  t.mock.timers.tick(3 * 60_000)
  p.on.alarm.f()
  assert.equal((await p.settle()).banner, true)
})

test('opening the app shows the popup due, without the banner; closing it counts', async () => {
  const p = await page({ teamNudge: DUE })
  assert.deepEqual(await p.settle(), { welcome: false, banner: false, popup: 0, alone: true })
  p.store.popupClosed()
  assert.deepEqual(await p.settle(), { welcome: false, banner: true, popup: null, alone: true })
  assert.equal(p.saved.at(-1).shown, 1)
})

test('never again ends both', async () => {
  const p = await page({ teamNudge: DUE })
  await p.settle()
  p.store.neverAgain()
  assert.deepEqual(await p.settle(), { welcome: false, banner: false, popup: null, alone: true })
})

test('nothing for someone with a Cloud workspace, signed out of one, or where it cannot be remembered', async () => {
  const quiet = { welcome: false, banner: false, popup: null, alone: false }
  for (const teamNudge of [undefined, DUE]) {
    assert.deepEqual(await (await page({ teamNudge, team: { state: 'in', ever: true, workspaces: [{ id: 1 }] } })).settle(), quiet)
    assert.deepEqual(await (await page({ teamNudge, team: { state: 'out', ever: true, workspaces: [] } })).settle(), quiet)
    assert.deepEqual(await (await page({ teamNudge, bridge: { saveTeamNudge: undefined } })).settle(), quiet)
  }
})

test('no popup over typing or an answer; one on coming back after a while', async t => {
  const typing = await page({ teamNudge: DUE, focused: { value: 'half a thought' } })
  assert.equal((await typing.settle()).popup, null)
  t.mock.timers.enable({ apis: ['Date'], now: 1000 * H })
  const back = (p, ms) => { p.on.blur(); t.mock.timers.tick(ms); p.on.focus() }
  back(typing, 61_000)
  assert.equal((await typing.settle()).popup, null, 'still typing')
  globalThis.document.activeElement = null
  const turn = {}
  typing.store.answerStarted(turn)
  back(typing, 61_000)
  assert.equal((await typing.settle()).popup, null, 'the AI is answering')
  typing.store.answerEnded(turn)
  back(typing, 5_000)
  assert.equal((await typing.settle()).popup, null, 'a file picker is not a return')
  back(typing, 61_000)
  assert.equal((await typing.settle()).popup, 0)
})

test('a Cloud workspace once, on any server, ends it for good; an invitation only while it waits', async () => {
  const row = invited => ({ state: 'in', ever: true, workspaces: [{ id: 1, invited }] })
  const member = await page({ teamNudge: DUE, team: row(false) })
  await member.settle()
  assert.equal(member.saved.at(-1).joined, true)
  // Another server, never signed in to: still nothing.
  assert.deepEqual(await (await page({ teamNudge: member.saved.at(-1) })).settle(), { welcome: false, banner: false, popup: null, alone: false })
  const linked = await page({ teamNudge: DUE, team: { state: 'in', ever: true, invited: true, workspaces: [] } })
  assert.equal((await linked.settle()).popup, null, 'came by an invitation, not in it yet')
  const asked = await page({ teamNudge: DUE, team: row(true) })
  assert.equal((await asked.settle()).popup, null)
  assert.equal(asked.saved.length, 0)
})

test('a Cloud workspace made while a popup is up closes it', async () => {
  let team = NONE
  let tell
  const p = await page({ teamNudge: DUE, bridge: { teamWorkspaces: async () => team, onCloudChanged: f => { tell = f } } })
  assert.equal((await p.settle()).popup, 0)
  team = { state: 'in', ever: true, workspaces: [{ id: 1, invited: false }] }
  tell()
  assert.deepEqual(await p.settle(), { welcome: false, banner: false, popup: null, alone: false })
})

test('a server slow to answer: the first page for a new person, never for one who signed in before', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  for (const hadTeam of [false, true]) {
    const p = await page({ hadTeam, bridge: { teamWorkspaces: () => new Promise(() => {}) } })
    assert.equal((await p.settle()).welcome, undefined)
    t.mock.timers.tick(1500)
    assert.equal((await p.settle()).welcome, !hadTeam)
  }
})

test('signed in with the workspaces unread is not having none', async () => {
  const team = { state: 'in', ever: true, workspaces: [], unread: true }
  for (const teamNudge of [undefined, DUE]) {
    assert.deepEqual(await (await page({ teamNudge, team })).settle(), { welcome: false, banner: false, popup: null, alone: false })
  }
})
