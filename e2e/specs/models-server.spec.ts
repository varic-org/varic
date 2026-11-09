// Models: the lane's model server ("My model") in the chat picker, in the connect-from-chat
// dialog, and the Test server verdicts that keep a broken server from being saved. Every test
// that connects disconnects again in cleanup, at the level it connected (see helpers/models.ts).
// `[[stub:NAME]]` makes the fake model play `e2e/model_scripts/NAME.json`.
import type { Locator } from '@playwright/test'
import { caseId, esc } from './helpers/chat'
import { type Models, NOTHING_CONNECTED, expect, test } from './helpers/models'

const EMPTY =
  'your server returned nothing — no text and no tool call. Try again, or pick another model.'
const UNREACHABLE_URL = 'http://127.0.0.1:9/v1'
const ON_FAKE_ANY = /^in \d+ · out \d+ · /

const picker = (chat: Models) => chat.page.getByRole('listbox', { name: 'Models' })

function hostLine(chat: Models) {
  const host = esc(chat.app.model.url.split('://')[1].split('/')[0])
  return new RegExp(`${host} · \\d+ models? · [1-9]\\d* pass$`)
}

/** Test server on a server that must fail: "Not ready.", Connect stays disabled and
 * "Test again" is offered. Returns the open dialog. */
async function notReady(chat: Models, server: { model?: string; url?: string }) {
  const dialog = await chat.openConnect(await chat.disconnectMyModel('project'))
  chat.defer(() => chat.disconnectMyModel('project'))
  await expect(await chat.runTestServer(dialog, server)).toHaveText('Not ready.')
  await expect(dialog.getByRole('button', { name: 'Connect', exact: true })).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Test again' })).toBeEnabled()
  return dialog
}

async function cancelStoresNothing(chat: Models, dialog: Locator) {
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  expect(await chat.storedServer('project'), 'Cancel stored the server anyway').toBe(false)
  const mine = await chat.myModelRegion('project')
  await expect(mine.getByText('Not set up', { exact: true })).toBeVisible()
  await expect(mine.getByRole('button', { name: 'Disconnect' })).toHaveCount(0)
}

test.describe('Models server', () => {
  test(
    'The project My model server lists its model in the chat picker and answers',
    { tag: ['@p0', '@smoke'], annotation: caseId('MODELS-SERVER-MODELS-IN-CHAT-004') },
    async ({ chat }) => {
      // With the project's My model connected, the project chat's picker lists the server's
      // model in its own "My model" group, pickable, its pane saying "<model> has no reasoning
      // controls."; picked, the trigger names it "from My model" and the answer (pong) comes
      // from that server with no refusal.
      const pg = chat.page
      const name = chat.app.model.name
      const u = chat.unique('srv')
      await chat.connectMyModel('project')
      await chat.newChat()
      await pg.getByRole('button', { name: /^Model: / }).click()
      await expect(picker(chat)).toBeVisible()
      await expect(pg.getByRole('dialog').getByText(/^My model ·/)).toBeVisible()
      const option = picker(chat).getByRole('option', { name, exact: true })
      await expect(option).toHaveCount(1)
      await expect(option).toBeEnabled()
      await option.hover()
      await expect(pg.getByText(`${name} has no reasoning controls.`)).toBeVisible()
      await option.click()
      await expect(chat.trigger(`${name} from My model`)).toBeVisible()

      await chat.send(`reply with pong [[stub:pong]] ${u}`)
      await chat.answers(1)
      await expect(chat.transcript.getByText('pong', { exact: true })).toBeVisible()
      await expect(chat.transcript.getByRole('alert')).toHaveCount(0)
      await chat.assertOnFake(u)
      expect(
        (await chat.askedFake(u)).every((c) => c.body?.model === name),
        'the turn asked the server for a model other than the one picked',
      ).toBe(true)
    },
  )

  test(
    'Connecting My model from the chat picker closes the dialog and the chat uses it',
    { tag: ['@smoke'], annotation: caseId('MODELS-PICKER-CONNECT-PROVIDER-004') },
    async ({ chat }) => {
      // With nothing connected, the workspace chat's trigger opens "Connect an AI provider";
      // once My model is connected from there that dialog closes by itself and the chat's
      // trigger reads "fake-model from My model" (no reload, no trip to Settings); it answers
      // pong. A GPT model's pane says "Needs your OpenAI connection." and its "Connect OpenAI"
      // opens OpenAI's dialog, which closes leaving OpenAI "Not set up". (No GPT answer: the
      // fake lane reaches no vendor.)
      const pg = chat.page
      const u = chat.unique('pick')
      await chat.workspaceChat()
      await chat.trigger('Connect an AI provider').click()
      const providers = pg.getByRole('dialog', { name: 'Connect an AI provider' })
      const mine = providers.getByRole('region', { name: 'My model' })
      await chat.finishConnect('workspace', await chat.openConnect(mine))
      await expect(providers).toHaveCount(0, { timeout: 15_000 })
      await expect(pg.getByRole('status').filter({ hasText: NOTHING_CONNECTED })).toHaveCount(0)
      await expect(chat.trigger('fake-model from My model')).toBeVisible()
      await chat.send(`reply with pong [[stub:pong]] ${u}`)
      await chat.answers(1)
      await expect(chat.transcript.getByText('pong', { exact: true })).toBeVisible()
      await chat.assertOnFake(u)

      await chat.trigger('fake-model from My model').click()
      const gpt = picker(chat).getByRole('option', { name: 'GPT-5.6 Luna' })
      await expect(gpt).toBeDisabled()
      await gpt.hover()
      await expect(pg.getByText('Needs your OpenAI connection.')).toBeVisible()
      await pg.getByRole('button', { name: 'Connect OpenAI' }).click()
      const openai = pg.getByRole('dialog', { name: 'Connect OpenAI' })
      const line = openai
        .getByRole('region', { name: 'OpenAI' })
        .getByRole('listitem')
        .filter({ hasText: 'Only me · this computer' })
      await expect(line).toContainText('Not set up')
      await openai.getByRole('button', { name: 'Done' }).click()
      await expect(openai).toHaveCount(0)
    },
  )

  test(
    'An empty server reply shows one alert with Retry and saves no empty answer',
    { tag: ['@regression'], annotation: caseId('MODELS-SERVER-REPLY-CUT-OR-EMPTY-002') },
    async ({ chat }) => {
      // A turn the server answers with nothing shows one alert, "your server returned nothing —
      // no text and no tool call. Try again, or pick another model." with Retry, no empty
      // answer bubble and no "AI service error"; reopened, no empty answer was saved.
      const pg = chat.page
      const u = chat.unique('empty')
      const question = `say something [[stub:empty_reply]] ${u}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await chat.send(question)
      const alert = chat.transcript.getByRole('alert')
      await expect(alert).toContainText(EMPTY, { timeout: 60_000 })
      await expect(alert).toHaveCount(1)
      await expect(alert.getByRole('button', { name: 'Retry last message' })).toBeVisible()
      await expect(chat.transcript.getByText(ON_FAKE_ANY)).toHaveCount(0)
      await expect(pg.getByText(/AI service error/i)).toHaveCount(0)
      expect((await chat.askedFake(u)).length).toBeGreaterThan(0)

      await pg.getByRole('button', { name: 'New chat' }).click()
      await chat.chatRow(question).click()
      await expect(chat.transcript.getByText(question, { exact: true })).toBeVisible()
      await expect(chat.transcript.getByText(ON_FAKE_ANY)).toHaveCount(0)
    },
  )

  test(
    'Disconnecting the project My model leaves Not set up with Connect',
    { tag: ['@regression'], annotation: caseId('MODELS-MY-MODEL-DISCONNECT-001') },
    async ({ chat }) => {
      // Disconnecting the project's My model (after "Disconnect this project’s model server?")
      // leaves the line "Not set up" with "Connect", and "Show My model models" is gone.
      const pg = chat.page
      await chat.connectMyModel('project')
      const mine = await chat.myModelRegion('project')
      await expect(mine.getByText(hostLine(chat))).toBeVisible()
      await expect(pg.getByRole('button', { name: 'Show My model models' })).toBeVisible()
      await mine.getByRole('button', { name: 'Disconnect' }).click()
      const confirm = pg.getByRole('dialog', { name: 'Disconnect this project’s model server?' })
      await expect(confirm).toContainText('The project then uses the workspace’s.')
      await confirm.getByRole('button', { name: 'Disconnect', exact: true }).click()
      await expect(confirm).toHaveCount(0)
      await expect(mine.getByText('Not set up', { exact: true })).toBeVisible()
      await expect(mine.getByRole('button', { name: 'Connect' })).toBeVisible()
      await expect(pg.getByRole('button', { name: 'Show My model models' })).toHaveCount(0)
    },
  )

  test(
    'An unreachable server reads Not ready and nothing is stored',
    { tag: ['@smoke'], annotation: caseId('MODELS-MY-MODEL-UNREACHABLE-001') },
    async ({ chat }) => {
      // A server nobody listens on reads "Not ready." with a reason starting "Could not reach
      // your server"; Connect stays disabled and after Cancel nothing was stored.
      const dialog = await notReady(chat, { url: UNREACHABLE_URL })
      await expect(dialog.getByRole('alert')).toContainText(
        /Not ready\.\s*Could not reach your server/,
      )
      await cancelStoresNothing(chat, dialog)
    },
  )

  test(
    'A model the server does not list reads Not ready and nothing is stored',
    { tag: ['@smoke'], annotation: caseId('MODELS-FAILED-CHECK-BLOCKS-CONNECT-002') },
    async ({ chat }) => {
      // A model the server does not list reads "Not ready." with a sentence naming it and one
      // failed "Model available" row instead of a grid of checks; Connect stays disabled and
      // after Cancel nothing was stored.
      const typo = `${chat.app.model.name}-typo`
      const dialog = await notReady(chat, { model: typo })
      await expect(dialog.getByRole('alert')).toContainText(`does not list ${typo}`)
      await expect(dialog.getByRole('button', { name: 'Model available Failed' })).toBeVisible()
      await expect(dialog.getByText(/\bPassed\b/)).toHaveCount(0)
      await cancelStoresNothing(chat, dialog)
    },
  )
})
