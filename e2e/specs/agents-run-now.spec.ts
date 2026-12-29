// Run it now, on an agent's Activity: always there, one press is one run, and off with its reason
// when the agent cannot run.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { deleteAgent, escape, newAgent, railAgent, test } from './helpers/agents'

const JOB = 'Do your job once now, as your instructions say.'
const STARTS = /\/api\/agents\/(\d+\/turns|triggers\/\d+\/test)\/$/

const runNow = (page: Page) => page.getByRole('button', { name: 'Run it now', exact: true })
const runs = (page: Page) => page.getByRole('table', { name: 'Runs' }).getByRole('row', { name: /^(You|Trigger|Every) / })
const toList = (page: Page) => page.getByRole('button', { name: 'All runs' }).click()

const allEnded = (page: Page) =>
  expect(runs(page).filter({ hasText: /Working…|Queued/ })).toHaveCount(0, { timeout: 90_000 })

/** One button, in the Runs heading's own row. */
async function onTheRunsHeading(page: Page) {
  await expect(runNow(page)).toHaveCount(1)
  const row = page.getByRole('heading', { level: 2, name: 'Runs', exact: true }).locator('..')
  await expect(runNow(page).and(row.getByRole('button'))).toBeEnabled({ timeout: 15_000 })
}

/** Every request that starts a run, held for a moment as a slow server would. */
async function slowStarts(page: Page) {
  const sent: string[] = []
  await page.route(url => STARTS.test(url.pathname), async route => {
    if (route.request().method() === 'POST') {
      sent.push(route.request().url())
      await new Promise(r => setTimeout(r, 1_000))
    }
    await route.continue()
  })
  return sent
}

test.describe('Run it now', () => {
  test(
    'Run it now is there before any run, after a finished one and after a failed one, and a double-click starts one run and opens it',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'AGENTS-RUN-NOW-001' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Runner')
      await newAgent(page, goto, app, name)
      later(() => deleteAgent(page, goto, name))
      await expect(page.getByText('No runs yet', { exact: true })).toBeVisible()
      await onTheRunsHeading(page)

      const sent = await slowStarts(page)
      await runNow(page).dblclick()
      await expect(runNow(page)).toBeDisabled()
      await expect(page.getByRole('button', { name: 'All runs' })).toBeVisible({ timeout: 15_000 })
      expect(sent).toHaveLength(1)
      await expect(page.getByText(JOB).first()).toBeVisible()
      await toList(page)
      await expect(runs(page)).toHaveCount(1)
      await allEnded(page)
      await onTheRunsHeading(page)

      await page.getByRole('button', { name: `Message ${name}` }).click()
      await page.getByRole('textbox', { name: 'Start a new chat' }).fill('STUB-FAIL')
      await page.getByRole('button', { name: 'Start chat' }).click()
      await expect(page.getByText('failed', { exact: true }).first()).toBeVisible({ timeout: 90_000 })
      await page.getByRole('button', { name: 'All chats' }).click()
      await page.getByRole('tab', { name: 'Activity' }).click()
      await expect(page.getByRole('radio', { name: 'Failed · 1' })).toBeVisible({ timeout: 15_000 })
      await onTheRunsHeading(page)

      await runNow(page).click()
      await expect(page.getByRole('button', { name: 'All runs' })).toBeVisible({ timeout: 15_000 })
      await toList(page)
      await expect(runs(page)).toHaveCount(3, { timeout: 15_000 })
      await allEnded(page)
    },
  )

  test(
    'With no AI login, Run it now is off and the reason is written beside it',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'AGENTS-RUN-NOW-002' },
    },
    async ({ page, goto, unique, later }) => {
      const why = 'Sign in to an AI provider to message this agent'
      const name = unique('Idle')
      // Tests share one app and may sign it in to an AI provider, so this page is told there is none.
      await page.route(url => url.pathname === '/api/agents/providers/', route => route.fulfill({ json: [] }))
      await goto('/devtools?tab=agents')
      await page.getByRole('button', { name: 'New agent' }).click()
      await page.getByRole('button', { name: 'Start blank' }).click()
      await page.getByRole('textbox', { name: 'Name' }).fill(name)
      await page.getByRole('button', { name: 'Skip for now' }).click()
      await expect(page.getByRole('heading', { level: 1, name })).toBeVisible({ timeout: 15_000 })
      later(() => deleteAgent(page, goto, name))
      await expect(page.getByText(why, { exact: true })).toBeVisible({ timeout: 15_000 })
      await expect(runNow(page)).toBeDisabled()
      await expect(runNow(page)).toHaveAccessibleDescription(why)
    },
  )

  test(
    'An agent with a schedule on runs that schedule’s prompt; the moment the schedule is switched off it is asked to do its job once',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'AGENTS-RUN-NOW-003' },
    },
    async ({ page, goto, app, unique, later }) => {
      const name = unique('Clock')
      await newAgent(page, goto, app, name)
      later(() => deleteAgent(page, goto, name))
      const details = page.getByRole('complementary', { name: 'Capabilities' })
      await details.getByRole('button', { name: 'Add trigger' }).click()
      await page.getByRole('menuitem', { name: /^On a schedule Every/ }).click()
      await details.getByRole('textbox', { name: 'Prompt' }).fill('Count the open orders.')
      await details.getByRole('button', { name: 'Add', exact: true }).click()
      await details.getByRole('button', { name: 'Done' }).click()
      const on = details.getByRole('switch', { name: new RegExp(`^Every weekday at 09:00 for ${escape(name)}`) })
      await expect(on).toBeChecked()

      await runNow(page).click()
      await expect(page.getByRole('button', { name: 'All runs' })).toBeVisible({ timeout: 15_000 })
      await expect(page.getByText('Count the open orders.').first()).toBeVisible()
      await expect(page.getByText(JOB)).toHaveCount(0)
      await toList(page)

      // A refused change goes back to on, and says so.
      const saves = (url: URL) => /\/api\/agents\/triggers\/\d+\/$/.test(url.pathname)
      await page.route(saves, route => route.fulfill({ status: 500, json: {} }), { times: 1 })
      await on.press('Space')
      await expect(details.getByRole('alert')).toBeVisible()
      await expect(on).toBeChecked()

      // Off counts from the press: the save is held, so the server still has the schedule on.
      let saved = false
      await page.route(saves, async route => {
        await new Promise(r => setTimeout(r, 3_000))
        saved = true
        await route.continue()
      })
      await on.press('Space')
      await expect(on).not.toBeChecked()
      await expect(railAgent(page, name)).toContainText('paused')
      await runNow(page).click()
      expect(saved).toBe(false)
      await expect(page.getByRole('button', { name: 'All runs' })).toBeVisible({ timeout: 15_000 })
      await expect(page.getByText(JOB).first()).toBeVisible()
      await toList(page)
      await allEnded(page) // an agent with a run going cannot be deleted
      await expect.poll(() => saved).toBe(true)
      await expect(on).not.toBeChecked()
    },
  )
})
