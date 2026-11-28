// Agents on this computer: make one, chat with it, schedule it, delete it.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { deleteAgent, escape, newAgent, railAgent, test } from './helpers/agents'

const WORKS_OFFLINE = 'Only you · uses this computer’s keys · works offline'
const STUB_REPLY = /^stub answer:/

/** The `n`th answer arrived: the lane model's bare word, or the stub's `stub answer: …` (the
 * user's own prompt holds the word too, so the fake lane counts the stub's replies). */
async function expectReply(page: Page, lane: string, word: string, n: number) {
  if (lane === 'real') {
    await expect(page.getByText(word, { exact: true })).toBeVisible({ timeout: 90_000 })
  } else {
    await expect(page.getByText(STUB_REPLY)).toHaveCount(n, { timeout: 90_000 })
  }
}

async function deleteTrigger(
  page: Page,
  goto: (path: string) => Promise<unknown>,
  name: string,
  sentence: string,
) {
  await goto('/devtools?tab=agents')
  await railAgent(page, name).click()
  await page.getByRole('button', { name: /^Triggers \d+ on$/ }).click()
  await page.getByRole('button', { name: sentence }).click()
  await page.getByRole('button', { name: 'Delete trigger' }).click()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('button', { name: sentence })).toHaveCount(0, { timeout: 15_000 })
}

test.describe('Agents', () => {
  test(
    'A blank agent made for this computer answers two messages in one chat, and its chat list shows that chat with 2 turns started by You',
    {
      tag: ['@p0', '@smoke', '@real'],
      annotation: { type: 'case', description: 'AGENTS-CREATE-BLANK-AND-CHAT-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Helper')
      await newAgent(page, goto, app, name)
      later(() => deleteAgent(page, goto, name))
      await expect(page.getByText('Runs on this computer', { exact: true }).first()).toBeVisible()
      await expect(page.getByText(WORKS_OFFLINE)).toBeVisible()
      const rail = railAgent(page, name)
      await expect(rail).toBeVisible()
      await expect(rail).toContainText('This computer')
      await expect(
        page.getByRole('heading', { level: 3, name: 'Runs on this computer' }),
      ).toBeVisible()

      await page
        .getByRole('textbox', { name: 'Start a new chat' })
        .fill('Reply with only the word PINEAPPLE.')
      await page.getByRole('button', { name: 'Start chat' }).click()
      await expect(page.getByText(/^Started by you/)).toBeVisible({ timeout: 15_000 })
      await expectReply(page, app.lane, 'PINEAPPLE', 1)
      await expect(page.getByText('done', { exact: true }).first()).toBeVisible({
        timeout: 90_000,
      })

      await page.getByRole('textbox', { name: 'Message' }).fill('Now reply with only the word PAPAYA.')
      await page.getByRole('button', { name: 'Send message' }).click()
      await expect(page.getByText('done', { exact: true })).toHaveCount(2, { timeout: 90_000 })
      await expectReply(page, app.lane, 'PAPAYA', 2)

      await page.getByRole('button', { name: `${name} · all chats` }).click()
      await expect(page.getByRole('tab', { name: 'Chats 1' })).toBeVisible({ timeout: 15_000 })
      const chat = page.getByRole('button', { name: /^Reply with only the word PINEAPPLE\./ })
      await expect(chat).toHaveCount(1)
      await expect(chat).toContainText('2 turns')
      await expect(chat).toContainText('You')
    },
  )

  test(
    'Deleting an agent asks first, then the agent is gone from the left list; the built-in General agent has no More menu',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'AGENTS-DELETE-AGENT-001' },
    },
    async ({ page, goto, app, unique }) => {
      const name = unique('Throwaway')
      await newAgent(page, goto, app, name, 'Answer in as few words as possible.')
      await expect(railAgent(page, name)).toBeVisible()

      await page.getByRole('button', { name: 'More', exact: true }).click()
      await page.getByRole('menuitem', { name: 'Delete agent' }).click()
      const confirm = page.getByRole('alertdialog')
      await expect(confirm).toContainText(`Delete ${name} and all its chats?`)
      await expect(confirm.getByRole('button', { name: 'Keep it' })).toBeVisible()
      await confirm.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(railAgent(page, name)).toHaveCount(0, { timeout: 15_000 })

      await page.getByRole('button', { name: /^General Built in/ }).click()
      await expect(page.getByRole('heading', { level: 1, name: 'General' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'More', exact: true })).toHaveCount(0)
    },
  )

  test(
    'A weekday 09:00 schedule is listed under Triggers as on; Test it runs the agent once, listed under Recent fires',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'AGENTS-SCHEDULE-TRIGGER-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Helper')
      await newAgent(page, goto, app, name)
      later(() => deleteAgent(page, goto, name))
      await page.getByRole('button', { name: 'Add trigger' }).click()
      await expect(page.getByRole('radio', { name: /^Schedule/ })).toBeChecked()
      await expect(page.getByRole('combobox', { name: 'Agent' })).toContainText(name)
      await page.getByRole('textbox', { name: 'Prompt' }).fill('Reply with only the word MANGO.')
      await page.getByRole('button', { name: 'Turn on' }).click()

      await expect(page.getByRole('heading', { level: 1, name: 'Triggers' })).toBeVisible({
        timeout: 15_000,
      })
      const sentence = `Every weekday at 09:00, run ${name} with “Reply with only the word MANGO.”`
      const row = page.getByRole('button', { name: sentence })
      await expect(row).toHaveCount(1)
      later(() => deleteTrigger(page, goto, name, sentence))
      await expect(
        page.getByRole('tab', { name: `For ${name} · 1`, selected: true }),
      ).toBeVisible()
      await expect(page.getByText(/^Next: .*9:00/)).toBeVisible()
      await expect(page.getByText('Not run yet')).toBeVisible()
      await expect(page.getByText('On', { exact: true })).toBeVisible()
      await expect(
        page.getByRole('switch', {
          name: new RegExp(`^Pause Every weekday at 09:00 for ${name}`),
        }),
      ).toBeChecked()
      await expect(page.getByRole('button', { name: /^Triggers \d+ on$/ })).toBeVisible()

      await row.click()
      await page.getByRole('button', { name: 'Test it' }).click()
      await expect(
        page.getByRole('heading', { level: 1, name: 'Reply with only the word MANGO.' }),
      ).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('Trigger · test', { exact: true })).toBeVisible()
      await expect(page.getByText(/^Started by your trigger ".*09:00.*" · /)).toBeVisible()
      await expect(page.getByText('done', { exact: true })).toBeVisible({ timeout: 90_000 })
      await expectReply(page, app.lane, 'MANGO', 1)

      await page.getByRole('button', { name: /^Triggers \d+ on$/ }).click()
      await expect(page.getByText('Recent fires', { exact: true })).toBeVisible({
        timeout: 15_000,
      })
      const fire = page.getByRole('button', {
        name: new RegExp(`schedule → ${escape(name)} test`),
      })
      await expect(fire).toHaveCount(1)
      await expect(page.getByRole('button', { name: sentence })).toBeVisible()
    },
  )
})
