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

/** Agents → New agent → Run on this computer → Start blank for Project "E2E" → Create agent
 * (no wait for the agent: a refused name keeps the form open). */
export async function openNewAgentForm(
  page: Page,
  goto: Goto,
  app: App,
  name: string,
  instructions: string,
) {
  await goto('/devtools?tab=agents')
  await page.getByRole('button', { name: 'New agent' }).click()
  await page
    .getByRole('group', { name: 'Where does this agent run?' })
    .getByRole('button', { name: 'Run on this computer' })
    .click()
  await page.getByRole('button', { name: 'Start blank' }).click()
  await page.getByRole('textbox', { name: 'Name' }).fill(name)
  await page.getByRole('textbox', { name: 'Instructions' }).fill(instructions)
  // An agent is made for a project: the booted one is "E2E".
  await page.getByRole('combobox', { name: 'Project' }).click()
  await page.getByRole('option', { name: 'E2E', exact: true }).click()
  if (app.lane === 'real') {
    // Two AI logins now (the stub's Claude and the lane's model): nothing is preselected
    // (Varic never picks a vendor for you), so pick the lane's model by name.
    await page.getByRole('button', { name: /Provider default/ }).click()
    // A real vendor lists every model it serves (only the tested one is pickable), so the
    // tested one can sit below the fold: search for it by its exact name.
    await page.getByRole('textbox', { name: 'Search models' }).fill(app.state.model)
    await page.getByRole('option', { name: app.state.model, exact: true }).click()
  }
  const create = page.getByRole('button', { name: 'Create agent' })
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
) {
  await openNewAgentForm(page, goto, app, name, instructions)
  await expect(page.getByRole('heading', { level: 1, name })).toBeVisible({ timeout: 15_000 })
}

export async function deleteAgent(page: Page, goto: Goto, name: string) {
  await goto('/devtools?tab=agents')
  const rail = railAgent(page, name)
  await rail.click()
  await page.getByRole('button', { name: 'More', exact: true }).click()
  await page.getByRole('menuitem', { name: 'Delete agent' }).click()
  await page
    .getByRole('alertdialog')
    .getByRole('button', { name: 'Delete', exact: true })
    .click()
  await expect(rail).toHaveCount(0, { timeout: 15_000 })
}
