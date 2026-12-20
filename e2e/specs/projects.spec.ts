// Projects: the booted local project's card, opening it, and the agents its card names.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { deleteAgent, newAgent, railAgent } from './helpers/agents'
import {
  type Goto,
  MASK,
  addOne,
  cleanups,
  envName,
  listed,
  openEnv,
  removeEnvLater,
} from './helpers/settings'

const PROJECT = 'E2E'
const later = cleanups()
const card = (page: Page) => page.getByRole('button', { name: `Open project ${PROJECT}`, exact: true })

/** Top bar → Workspace home → Projects. */
async function projects(page: Page, goto: Goto) {
  await goto('/devtools?tab=chat')
  await page.getByRole('button', { name: 'Workspace home' }).click()
  await page
    .getByRole('navigation', { name: 'Workspace', exact: true })
    .getByRole('button', { name: 'Projects', exact: true })
    .click()
  await expect(page.getByRole('heading', { level: 2, name: 'Projects' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(card(page)).toBeVisible({ timeout: 15_000 })
}

/** The card's "Agents: …" caption. */
const agentsLine = (page: Page) => page.getByText(/^Agents: /)

function deleteAgentLater(page: Page, goto: Goto, name: string) {
  // The agent page's delete asks in a dialog named after the agent (`deleteAgent`).
  later(() => deleteAgent(page, goto, name))
}

test.describe('Projects', () => {
  test('Open the local project', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'PROJECTS-OPEN-LOCAL-PROJECT-001' },
  }, async ({ page, goto }) => {
    // Under "Projects" the E2E card shows a date and no Local/Cloud chip of its own; its "Open project
    // E2E" button, pressed from the keyboard, opens the project on AI Chat with E2E in the top
    // bar, where the one label is the workspace's.
    await projects(page, goto)
    const top = page.getByRole('navigation').first()
    await expect(page.getByText('Local', { exact: true })).toHaveCount(1) // the header's
    await expect(top.getByText('Local', { exact: true })).toBeVisible()
    await expect(page.getByText('Cloud', { exact: true })).toHaveCount(0)
    await expect(
      page.getByText(/^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{1,2}$/),
    ).toHaveCount(1)
    await expect(page.getByRole('button', { name: `Project actions for ${PROJECT}` })).toBeVisible()

    await card(page).focus()
    await page.keyboard.press('Enter')
    await expect(top.getByRole('button', { name: PROJECT, exact: true })).toBeVisible({
      timeout: 15_000,
    })
    await expect(top.getByText('Local', { exact: true })).toHaveCount(1)
    await expect(page.getByRole('navigation', { name: 'Project' })).toBeVisible()
    await expect(page.getByRole('textbox', { name: 'Chat message' })).toBeVisible()
  })

  test('The project card leaves off General', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'PROJECTS-CARD-LEAVES-OFF-GENERAL-001' },
  }, async ({ page, goto, app, unique }) => {
    // The card never names the built-in General among its agents; after a new agent it names
    // that one; the "Delete project?" dialog lists that agent alone under "Its agents" (General
    // is the workspace's, on no project, so the delete leaves it), and Cancel closes it with the
    // card still there.
    await projects(page, goto)
    const line = agentsLine(page)
    await expect(line.filter({ hasText: 'General' })).toHaveCount(0)

    const name = unique('Helper')
    deleteAgentLater(page, goto, name)
    await newAgent(page, goto, app, name)

    await projects(page, goto)
    await expect(line).toContainText(name, { timeout: 15_000 })
    await expect(line).not.toContainText('General')

    await page.getByRole('button', { name: `Project actions for ${PROJECT}` }).click()
    await page.getByRole('menuitem', { name: 'Delete' }).click()
    const dialog = page.getByRole('dialog', { name: 'Delete project' })
    await expect(dialog.getByRole('heading', { name: 'Delete project?' })).toBeVisible()
    const listedAgents = dialog.getByRole('list', { name: 'Its agents' })
    await expect(listedAgents.getByRole('listitem')).toHaveText([name])
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(dialog).toHaveCount(0)
    await expect(card(page)).toBeVisible()
    await expect(line).toContainText(name)
    await goto('/devtools?tab=agents')
    await expect(railAgent(page, 'General')).toBeVisible({ timeout: 15_000 })
  })
})

test.describe('ProjectEnv', () => {
  test('A local env var survives a relaunch', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'PROJECTS-LOCAL-ENV-SURVIVES-RELAUNCH-003' },
  }, async ({ page, goto, unique }) => {
    // The Environment pane says its variables are "stored encrypted on this computer"; an added
    // variable is listed masked with no error, and is still listed after the app reloads (the
    // reload stands in for a relaunch: the value lives in the app's database).
    const name = envName(unique, 'RELAUNCH_KEEP')
    removeEnvLater(later, page, goto, name)
    await openEnv(page, goto)
    await expect(page.getByText('They’re stored encrypted on this computer')).toBeVisible()
    await addOne(page, name, 'kept-across-relaunch')
    await expect(listed(page, name)).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, name).getByText(MASK)).toHaveCount(1)
    await expect(page.getByRole('alert')).toHaveCount(0)

    await page.reload()
    await expect(listed(page, name)).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText(/^[1-9]\d* variables? · values hidden$/)).toBeVisible()
    await expect(page.getByText('kept-across-relaunch')).toHaveCount(0)
  })
})
