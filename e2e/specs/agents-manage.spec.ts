// Agents on this computer, after they exist: edit one, a taken name, pause and delete a trigger,
// rename and delete a chat.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { deleteAgent, escape, newAgent, openNewAgentForm, railAgent, test } from './helpers/agents'

const FIXED_HELP =
  'Where an agent runs is set when it’s made and can’t be changed. ' +
  'To move one, make a new agent there.'
const BRIEF = 'Answer in as few words as possible.'

async function chat(page: Page, prompt: string) {
  await page.getByRole('textbox', { name: 'Start a new chat' }).fill(prompt)
  await page.getByRole('button', { name: 'Start chat' }).click()
  await expect(page.getByText('done', { exact: true }).first()).toBeVisible({ timeout: 90_000 })
}

test.describe('Agents manage', () => {
  test(
    'Edit → new instructions and Internet access off → Save changes: the header shows them and Edit again shows Internet access off',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-EDIT-AGENT-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Editor')
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      await page.getByRole('button', { name: 'Edit', exact: true }).click()
      await expect(page.getByRole('heading', { level: 1, name: `Edit ${name}` })).toBeVisible()
      const net = page.getByRole('switch', { name: 'Internet access' })
      await expect(net).toBeChecked()
      await page.getByRole('textbox', { name: 'Instructions' }).fill('Summarise what changed today.')
      await net.press('Space')
      await expect(net).not.toBeChecked()
      await page.getByRole('button', { name: 'Save changes' }).click()

      await expect(page.getByRole('heading', { level: 1, name })).toBeVisible({ timeout: 15_000 })
      await expect(
        page.getByText('Summarise what changed today. · repo', { exact: true }),
      ).toBeVisible()
      await expect(railAgent(page, name)).toContainText('Summarise what changed today.')
      await page.getByRole('button', { name: 'Edit', exact: true }).click()
      await expect(page.getByRole('switch', { name: 'Internet access' })).not.toBeChecked()
      await expect(page.getByRole('textbox', { name: 'Instructions' })).toHaveValue(
        'Summarise what changed today.',
      )
      await page.getByRole('button', { name: 'Cancel' }).click()
    },
  )

  test(
    'Creating an agent named like an existing one (any case) is refused and no second agent appears',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-DUPLICATE-NAME-REFUSED-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Helper')
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      const taken = name.toUpperCase()
      await openNewAgentForm(page, goto, app, taken, 'Answer briefly.')
      await expect(page.getByRole('alert').filter({ hasText: 'already has' })).toHaveText(
        `This workspace already has an agent named "${taken}". Pick another name.`,
        { timeout: 15_000 },
      )
      await expect(page.getByRole('heading', { level: 1, name: 'New agent' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Create agent' })).toBeVisible()
      await expect(railAgent(page, name)).toHaveCount(1)
      await expect(railAgent(page, taken)).toHaveCount(0)
      await page.getByRole('button', { name: 'Cancel' }).click()
    },
  )

  test(
    'Pausing a schedule drops its Next line and the on count; deleting it keeps its test run under Recent fires',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-PAUSE-AND-DELETE-TRIGGER-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Helper')
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      // A second trigger stays, so the Triggers page keeps its list (and Recent fires) after
      // the first is deleted — with none left it shows only "No triggers yet".
      for (const word of ['LIME', 'KIWI']) {
        await railAgent(page, name).click()
        await page.getByRole('button', { name: 'Add trigger' }).click()
        await page.getByRole('textbox', { name: 'Prompt' }).fill(`Reply with only the word ${word}.`)
        await page.getByRole('button', { name: 'Turn on' }).click()
        await expect(page.getByRole('heading', { level: 1, name: 'Triggers' })).toBeVisible({
          timeout: 15_000,
        })
      }
      const sentence = `Every weekday at 09:00, run ${name} with “Reply with only the word KIWI.”`
      const row = page.getByRole('button', { name: sentence })
      await expect(row).toHaveCount(1, { timeout: 15_000 })
      await row.click()
      await page.getByRole('button', { name: 'Test it' }).click()
      await expect(page.getByText('done', { exact: true })).toBeVisible({ timeout: 90_000 })

      const counter = page.getByRole('button', { name: /^Triggers \d+ on$/ })
      const on = Number((await counter.innerText()).replace(/\n/g, ' ').match(/\d+/)![0])
      await counter.click()
      await expect(page.getByText('Recent fires', { exact: true })).toBeVisible({
        timeout: 15_000,
      })
      const kiwi = `Every weekday at 09:00 for ${escape(name)}, trigger \\d+: Reply with only the word KIWI`
      const kiwiRow = page.getByRole('listitem', { name: new RegExp(`^${kiwi}`) })
      await expect(kiwiRow.getByText(/^Next: /)).toBeVisible()
      await kiwiRow.getByRole('switch', { name: new RegExp(`^Pause ${kiwi}`) }).click()
      await expect(kiwiRow.getByRole('switch', { name: new RegExp(`^Resume ${kiwi}`) })).not.toBeChecked(
        { timeout: 15_000 },
      )
      await expect(kiwiRow.getByText('Paused', { exact: true })).toBeVisible()
      await expect(kiwiRow.getByText(/^Next: /)).toHaveCount(0)
      await expect(
        page.getByRole('button', { name: new RegExp(`^Triggers ${on - 1} on$`) }),
      ).toBeVisible()

      await page.getByRole('button', { name: sentence }).click()
      await page.getByRole('button', { name: 'Delete trigger' }).click()
      const confirm = page.getByRole('alertdialog', { name: 'Delete this trigger?' })
      await expect(confirm.getByRole('button', { name: 'Keep it' })).toBeVisible()
      await confirm.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(page.getByRole('button', { name: sentence })).toHaveCount(0, {
        timeout: 15_000,
      })
      await expect(page.getByText('Recent fires', { exact: true })).toBeVisible()
      await expect(
        page.getByRole('button', { name: new RegExp(`deleted trigger → ${escape(name)}`) }),
      ).toHaveCount(1)
    },
  )

  test(
    'A renamed chat is found by search; Delete asks first and after it the search finds nothing',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-CHAT-RENAME-AND-DELETE-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Helper')
      const title = `Fruit check ${unique('t')}`
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      await chat(page, 'Name a fruit.')
      await page.getByRole('button', { name: `${name} · all chats` }).click()
      await expect(page.getByRole('tab', { name: 'Chats 1' })).toBeVisible({ timeout: 15_000 })

      await page
        .getByRole('group', { name: 'Name a fruit.' })
        .getByRole('button', { name: 'Chat actions' })
        .click()
      await page
        .getByRole('menu', { name: 'Chat actions' })
        .getByRole('menuitem', { name: 'Rename' })
        .click()
      await page.getByRole('textbox', { name: 'Chat title' }).fill(title)
      await page.getByRole('button', { name: 'Save', exact: true }).click()
      const chatRow = page.getByRole('button', { name: new RegExp('^' + escape(title)) })
      await expect(chatRow).toHaveCount(1, { timeout: 15_000 })

      await page.getByRole('textbox', { name: 'Search chats' }).fill(title)
      await expect(page.getByText(`1 chat mentions “${title}”`)).toBeVisible({ timeout: 15_000 })
      await page
        .getByRole('group', { name: title })
        .getByRole('button', { name: 'Chat actions' })
        .click()
      await page
        .getByRole('menu', { name: 'Chat actions' })
        .getByRole('menuitem', { name: 'Delete' })
        .click()
      const confirm = page.getByRole('alertdialog')
      await expect(confirm).toContainText(
        'Delete this chat and everything in it? This can’t be undone.',
      )
      await confirm.getByRole('button', { name: /^Delete/ }).click()
      await expect(page.getByText(`No chats mention “${title}”`)).toBeVisible({ timeout: 15_000 })
      await expect(chatRow).toHaveCount(0)
    },
  )

  // Run in the cloud opening the server's New agent page needs a cloud server — not here.
  test(
    'New agent asks where it runs first; a computer agent says where it runs and that it cannot change',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-RUNS-WHERE-ASKED-FIRST-003' },
    },
    async ({ page, goto, app, unique, later }) => {
      await goto('/devtools?tab=agents')
      await page.getByRole('button', { name: 'New agent' }).click()
      const ask = page.getByRole('group', { name: 'Where does this agent run?' })
      const choices = ask.getByRole('button', { name: /^Run (in the cloud|on this computer)/ })
      await expect(choices).toHaveCount(2, { timeout: 15_000 })
      await expect(choices.nth(0)).toHaveAccessibleName(
        /^Run in the cloud On .+’s worker · your team can see and use it$/,
      )
      await expect(choices.nth(1)).toHaveAccessibleName(
        'Run on this computer Only you · uses this computer’s keys · works offline',
      )
      await expect(ask).toContainText(FIXED_HELP)
      await expect(ask.getByRole('button', { name: 'Cancel' })).toBeVisible()
      await expect(page.getByRole('textbox', { name: 'Name' })).toHaveCount(0)
      await ask.getByRole('button', { name: 'Cancel' }).click()
      await expect(ask).toHaveCount(0)

      const name = unique('Where')
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      await expect(page.getByText('Runs on this computer', { exact: true }).first()).toBeVisible()
      await page.getByRole('button', { name: 'About Where it runs' }).click()
      await expect(page.getByText(FIXED_HELP).first()).toBeVisible()
      for (const rail of [railAgent(page, name), railAgent(page, 'General')]) {
        await expect(rail).toContainText('This computer')
      }
    },
  )
})
