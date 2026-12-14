import { test as base, expect } from 'e2e-engine'
import type { Page } from '@playwright/test'

type Goto = (path: string) => Promise<unknown>
type App = { lane: string; state: Record<string, any> }

export const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** `later(fn)`: run `fn` after the test (pass or fail), newest first; a cleanup that throws
 * fails the test. */
export const test = base.extend<{ later: (fn: () => Promise<unknown>) => void }>({
  // Needs the page, so it is torn down before the page closes.
  later: async ({ page }, use) => {
    void page
    const fns: (() => Promise<unknown>)[] = []
    await use((fn) => void fns.push(fn))
    const errors: unknown[] = []
    for (const fn of fns.reverse()) await fn().catch((e) => errors.push(e))
    if (errors.length) throw errors[0]
  },
})

export const railAgent = (page: Page, name: string) =>
  page.getByRole('button', { name: new RegExp('^' + escape(name) + ' ') })

/** Agents (Home) → New agent → Run on this computer → Start blank, which makes "Untitled agent"
 * and opens its setup (the inspector on the right) → Works on "Project · E2E" → name, "What
 * should it do?" → Skip for now,
 * or with `start` Save and start, which also runs it once (no wait for the agent: a refused name
 * keeps the setup open). The inspector prefills the model with the first one ready here. */
export async function openNewAgentForm(
  page: Page,
  goto: Goto,
  app: App,
  name: string,
  instructions: string,
  start = false,
) {
  await goto('/devtools?tab=agents')
  await page.getByRole('button', { name: 'New agent' }).click()
  await page
    .getByRole('group', { name: 'Where does this agent run?' })
    .getByRole('button', { name: 'Run on this computer' })
    .click()
  await page.getByRole('button', { name: 'Start blank' }).click()
  await expect(page.getByRole('heading', { level: 1, name: 'Set up' })).toBeVisible({ timeout: 15_000 })
  const details = page.getByRole('complementary', { name: 'Capabilities' })
  // An agent is made for a project: the booted one is "E2E", picked in Works on while the agent
  // is still untouched. Its model is saved in place as soon as one is ready there.
  await details.getByRole('combobox', { name: 'Works on' }).click()
  await page.getByRole('option', { name: 'Project · E2E', exact: true }).click()
  await expect(details.getByRole('combobox', { name: 'Works on' })).toContainText('Project · E2E', {
    timeout: 15_000,
  })
  await expect(details.getByRole('button', { name: /^Model: / })).not.toHaveAccessibleName(
    /^Model: (Choose a model|Connect an AI provider)/,
    { timeout: 15_000 },
  )
  if (app.lane === 'real') {
    // Two AI logins now (the stub's Claude and the lane's model): the setup starts on the first
    // model ready here, which may be the stub's, so pick the lane's model by name.
    await details.getByRole('button', { name: /^Model: / }).click()
    // A real vendor lists every model it serves (only the tested one is pickable), so the
    // tested one can sit below the fold: search for it by its exact name.
    await page.getByRole('textbox', { name: 'Search models' }).fill(app.state.model)
    await page.getByRole('option', { name: app.state.model, exact: true }).click()
  }
  await page.getByRole('textbox', { name: 'Name' }).fill(name)
  await page.getByRole('textbox', { name: /^What should .* do\?$/ }).fill(instructions)
  const create = page.getByRole('button', { name: start ? 'Save and start' : 'Skip for now' })
  await expect(create).toBeEnabled({ timeout: 15_000 })
  await create.click()
}

/** A blank agent on this computer for the booted project; the caller deletes it. */
export async function newAgent(
  page: Page,
  goto: Goto,
  app: App,
  name: string,
  instructions = 'Answer in as few words as possible, exactly as the person asks.',
  start = false,
) {
  await openNewAgentForm(page, goto, app, name, instructions, start)
  await expect(page.getByRole('heading', { level: 1, name })).toBeVisible({ timeout: 15_000 })
}

export async function deleteAgent(page: Page, goto: Goto, name: string) {
  await goto('/devtools?tab=agents')
  const rail = railAgent(page, name)
  await rail.click()
  await page.getByRole('button', { name: 'More actions', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Delete agent' }).click()
  await page
    .getByRole('dialog', { name: `Delete ${name} and all its chats?` })
    .getByRole('button', { name: 'Delete', exact: true })
    .click()
  await expect(rail).toHaveCount(0, { timeout: 15_000 })
}
