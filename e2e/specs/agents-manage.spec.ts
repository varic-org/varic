// Agents on this computer, after they exist: edit one in place, a taken name, pause and delete a trigger,
// rename and delete a chat.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { deleteAgent, escape, newAgent, openNewAgentForm, railAgent, test } from './helpers/agents'

const SKILL = '---\nname: release-notes\ndescription: How to write the notes\n---\nList what shipped.'

const FIXED_HELP =
  'Where an agent runs is set when it’s made and can’t be changed. ' +
  'To move one, make a new agent there.'
const BRIEF = 'Answer in as few words as possible.'

async function chat(page: Page, name: string, prompt: string) {
  await page.getByRole('button', { name: `Message ${name}` }).click()
  await page.getByRole('textbox', { name: 'Start a new chat' }).fill(prompt)
  await page.getByRole('button', { name: 'Start chat' }).click()
  await expect(page.getByText('done', { exact: true }).first()).toBeVisible({ timeout: 90_000 })
}

test.describe('Agents manage', () => {
  test(
    'Edit → new instructions → Save; Internet access off in the details: both show, and stay after a reload',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-EDIT-AGENT-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Editor')
      await newAgent(page, goto, app, name, BRIEF)
      later(() => deleteAgent(page, goto, name))
      const details = page.getByRole('complementary', { name: 'Capabilities' })
      await details.getByRole('button', { name: 'Edit', exact: true }).click()
      await expect(page.getByRole('heading', { level: 2, name: 'Edit instructions' })).toBeVisible()
      await page.getByRole('textbox', { name: 'Instructions' }).fill('Summarise what changed today.')
      await page.getByRole('button', { name: 'Save', exact: true }).click()
      await expect(details.getByText('Summarise what changed today.', { exact: true })).toBeVisible({ timeout: 15_000 })

      const net = details.getByRole('switch', { name: 'Internet access' })
      await expect(net).toBeChecked()
      // The switch shows off while it saves: reload only once the server has it.
      const saved = page.waitForResponse(r => r.request().method() === 'PATCH' && /\/api\/agents\/\d+\/$/.test(new URL(r.url()).pathname))
      await net.press('Space')
      expect((await saved).ok()).toBe(true)
      await expect(details).toContainText('no internet', { timeout: 15_000 })

      await page.reload()
      await railAgent(page, name).click()
      await expect(details.getByRole('switch', { name: 'Internet access' })).not.toBeChecked({ timeout: 15_000 })
      await expect(details.getByText('Summarise what changed today.', { exact: true })).toBeVisible()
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
      await expect(page.getByRole('heading', { level: 1, name: 'Set up' })).toBeVisible()
      await expect(page.getByRole('button', { name: 'Save and start' })).toBeVisible()
      await expect(railAgent(page, name)).toHaveCount(1)
      await expect(railAgent(page, taken)).toHaveCount(0)
      // Nothing was saved to it, so Cancel takes the new agent back.
      await page.getByRole('button', { name: 'Cancel' }).click()
      await expect(railAgent(page, 'Untitled agent')).toHaveCount(0, { timeout: 15_000 })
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
      // Each is added from the agent's Starts when: Add trigger → Schedule (every weekday at 09:00).
      const details = page.getByRole('complementary', { name: 'Capabilities' })
      for (const word of ['LIME', 'KIWI']) {
        await details.getByRole('button', { name: 'Add trigger' }).click()
        await page.getByRole('menuitem', { name: /^On a schedule Every/ }).click()
        await details.getByRole('textbox', { name: 'Prompt' }).fill(`Reply with only the word ${word}.`)
        await details.getByRole('button', { name: 'Add', exact: true }).click()
        await expect(details.getByText('Added: Every weekday at 09:00. It is on.')).toBeVisible({
          timeout: 15_000,
        })
        await details.getByRole('button', { name: 'Done' }).click()
      }
      await page.getByRole('button', { name: /^Triggers \d+ on$/ }).click()
      await expect(page.getByRole('heading', { level: 1, name: 'Triggers' })).toBeVisible({
        timeout: 15_000,
      })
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
      const confirm = page.getByRole('dialog', { name: 'Delete this trigger?' })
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
      await chat(page, name, 'Name a fruit.')
      await page.getByRole('button', { name: 'All chats' }).click()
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
      // Said once, by the group: no badge on each row (R612 as amended).
      const group = page.getByRole('heading', { level: 3, name: 'Runs on this computer' })
      await expect(group).toBeVisible()
      await expect(railAgent(page, name)).not.toContainText('This computer')
    },
  )

  test(
    'Usage’s recent runs say who started each and what it came to; Memory shows each skill’s uses and size; Add trigger offers a GitHub event in a repo',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'AGENTS-DESIGN-BACKEND-BITS-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Usage')
      await newAgent(page, goto, app, name, BRIEF, true)
      later(() => deleteAgent(page, goto, name))
      const run = page.getByRole('table', { name: 'Runs' }).getByRole('row', { name: /^You / })
      await expect(run).not.toContainText(/Working…|Queued/, { timeout: 90_000 })

      await page.getByRole('tab', { name: 'Usage' }).click()
      const recent = page.getByRole('region', { name: 'Recent runs' })
      const said = app.lane === 'real' ? /^You \S/ : /^You stub answer:/
      await expect(recent.getByRole('button', { name: said })).toHaveCount(1, { timeout: 15_000 })

      // A skill, as the agent would save one; no run has used it yet.
      const agents = await (await page.context().request.get(`${app.baseURL}/api/agents/`)).json()
      const id = agents.find((a: { name: string }) => a.name === name).id
      const csrf = (await page.context().cookies()).find((c) => c.name === 'csrftoken')!.value
      const put = await page.context().request.put(`${app.baseURL}/api/agents/${id}/memory/`, {
        data: { path: 'skills/release-notes/SKILL.md', text: SKILL },
        headers: { 'X-CSRFToken': csrf, Referer: app.baseURL },
      })
      expect(put.ok(), await put.text()).toBe(true)
      await page.getByRole('button', { name: 'More actions', exact: true }).click()
      await page.getByRole('menuitem', { name: 'Memory' }).click()
      await expect(page.getByText('0.0 KB of 2.1 KB')).toBeVisible({ timeout: 15_000 })
      await expect(page.getByRole('button', { name: 'Skills · 1' })).toHaveAttribute('aria-expanded', 'true')
      await expect(page.getByRole('button', { name: /^release-notes ?Used 0 times · 0\.1 KB$/ })).toBeVisible()

      await railAgent(page, name).click()
      const details = page.getByRole('complementary', { name: 'Capabilities' })
      await details.getByRole('button', { name: 'Add trigger' }).click()
      await page.getByRole('menuitem', { name: /^When something happens on GitHub/ }).click()
      const card = details.getByRole('group', { name: 'New GitHub trigger' })
      await expect(card.getByRole('combobox', { name: 'Event' })).toContainText('a pull request opened')
      await expect(card.getByRole('combobox', { name: 'Repository' })).toBeVisible()
      await card.getByRole('button', { name: 'Cancel' }).click()
      await expect(card).toHaveCount(0)
    },
  )
})
