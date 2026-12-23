// Workflows list and builder on a local project: the empty list, Activate/Deactivate, a schedule
// saved and activated, and a palette that offers only steps that run.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { apply, definition, openBuilder, test } from './helpers/workflows'

async function addGate(page: Page) {
  await apply(page)
  await page.getByRole('button', { name: 'Add a step after this one' }).click()
  await page
    .getByRole('listbox', { name: 'Step palette' })
    .getByRole('option', { name: 'Human gate' })
    .click()
  await page.getByRole('button', { name: 'Close' }).click()
}

test.describe('Workflows list', () => {
  test(
    "A draft's row offers Activate; after it Deactivate (stored active, a new version); Deactivate makes it a Draft again",
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-ACTIVATE-FROM-LIST-001' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('toggle')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await addGate(page)
      await page.getByRole('button', { name: 'Save draft' }).click()
      await expect(page.getByText('Saved draft ✓')).toBeVisible({ timeout: 15_000 })
      await page.getByRole('button', { name: '← Workflows' }).click()
      const drafts = await definition(api, app, name)
      expect(drafts).toHaveLength(1)
      const [draft] = drafts
      expect(draft.is_active).toBe(false)

      const activate = page.getByRole('button', { name: `Activate ${name}`, exact: true })
      const deactivate = page.getByRole('button', { name: `Deactivate ${name}`, exact: true })
      await activate.click()
      await expect(deactivate).toBeVisible({ timeout: 15_000 })
      await expect(activate).toHaveCount(0)
      const ons = await definition(api, app, name)
      expect(ons).toHaveLength(1)
      const [on] = ons
      expect(on.is_active).toBe(true)
      expect(on.version, 'the toggle was saved as a version').toBeGreaterThan(draft.version)

      await deactivate.click()
      await expect(activate).toBeVisible({ timeout: 15_000 })
      await expect(deactivate).toHaveCount(0)
      const offs = await definition(api, app, name)
      expect(offs).toHaveLength(1)
      const [off] = offs
      expect(off.is_active).toBe(false)
      expect(off.version).toBeGreaterThan(on.version)
    },
  )

  test(
    "A workflow's row offers Delete; Cancel keeps it, Delete removes the row and the stored workflow",
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-DELETE-FROM-LIST-001' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('delete')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await addGate(page)
      await page.getByRole('button', { name: 'Save draft' }).click()
      await expect(page.getByText('Saved draft ✓')).toBeVisible({ timeout: 15_000 })
      await page.getByRole('button', { name: '← Workflows' }).click()
      const row = page.getByRole('listitem', { name })
      await expect(row).toBeVisible({ timeout: 15_000 })

      await page.getByRole('button', { name: `Delete ${name}`, exact: true }).click()
      const ask = page.getByRole('dialog', { name: `Delete "${name}"?` })
      await ask.getByRole('button', { name: 'Cancel' }).click()
      await expect(ask).toHaveCount(0)
      await expect(row).toBeVisible()
      expect(await definition(api, app, name)).toHaveLength(1)

      await page.getByRole('button', { name: `Delete ${name}`, exact: true }).click()
      await ask.getByRole('button', { name: 'Delete', exact: true }).click()
      // The open dialog hides the page behind it, so the row is judged once it has closed.
      await expect(ask).toHaveCount(0, { timeout: 15_000 })
      await expect(row).toHaveCount(0, { timeout: 15_000 })
      expect(await definition(api, app, name)).toEqual([])
    },
  )

  test(
    'A project with no workflows shows "No workflows yet" and a Create button, and no row',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-LIST-STARTS-EMPTY-001' },
    },
    async ({ page, goto, api, app }) => {
      const pid = app.state.project_id
      const defs = (await api('GET', `/api/agent/workflow/definitions/?project_id=${pid}`)).json
      expect(defs, 'nothing is stored for the project until a workflow is created').toEqual([])

      await goto('/devtools?tab=workflows')
      await expect(page.getByRole('heading', { name: 'Workflows', level: 2 })).toBeVisible({
        timeout: 15_000,
      })
      await expect(page.getByText('No workflows yet')).toBeVisible({ timeout: 15_000 })
      await expect(page.getByRole('button', { name: '＋ Create workflow' }).first()).toBeVisible()
      await expect(page.getByRole('list', { name: 'Workflows' })).toHaveCount(0)
    },
  )

  // The fire itself, minutes later, is not waited for here.
  test(
    'A workflow on a schedule, activated from the builder, returns to the list with "⏰ Cron" and Deactivate; stored active with a cron trigger',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-SCHEDULE-RUNS-ON-ITS-OWN-002' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('cron')
      await openBuilder(page, goto, api, app, later, name, 'On a schedule (cron)')
      await page.getByRole('combobox', { name: 'Frequency' }).selectOption('Every week')
      await page.getByRole('combobox', { name: 'On', exact: true }).selectOption('Friday')
      await addGate(page)
      await page.getByRole('button', { name: 'Activate', exact: true }).click()
      await expect(page.getByRole('button', { name: `Deactivate ${name}` })).toBeVisible({
        timeout: 15_000,
      })
      await expect(page.getByRole('heading', { name: 'Workflows', level: 2 })).toBeVisible()
      const row = page.getByRole('listitem', { name })
      await expect(row.getByText(/^⏰️? ?Cron$/)).toBeVisible()
      await expect(row.getByText('Active', { exact: true })).toBeVisible()

      const wfs = await definition(api, app, name)
      expect(wfs).toHaveLength(1)
      expect(wfs[0].is_active).toBe(true)
      expect(wfs[0].nodes[0].config.cfg.trigger).toBe('cron')
      expect(wfs[0].nodes[0].config.cfg.freq).toBe('weekly')
      expect(wfs[0].nodes[0].config.cfg.dow).toBe('Fri')
    },
  )

  test(
    'The step palette offers exactly one "Agent" and only steps that run; nothing is tagged "soon"',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-PALETTE-ONLY-RUNNABLE-001' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      await openBuilder(page, goto, api, app, later, unique('palette'), 'Manually')
      await page.getByRole('button', { name: 'Apply changes' }).click()
      await page.getByRole('button', { name: 'Add a step after this one' }).click()
      const palette = page.getByRole('listbox', { name: 'Step palette' })
      await expect(palette.getByRole('option', { name: 'Agent', exact: true })).toHaveCount(1)
      for (const name of ['Create ticket', 'Classify']) {
        await expect(palette.getByRole('option', { name, exact: true })).toHaveCount(1)
      }
      await expect(palette.getByText(/^soon$/i)).toHaveCount(0)

      const search = palette.getByRole('textbox', { name: 'Search steps…' })
      for (const word of [
        'CloudWatch',
        'APM',
        'Sentry',
        'Pipeline retrigger',
        'Notify Slack',
        'Push branch',
        'Open PR',
        'Request changes',
        'Branch',
      ]) {
        await search.fill(word)
        await expect(palette.getByRole('option'), `search '${word}'`).toHaveCount(0)
      }
      await search.fill('Agent')
      await expect(palette.getByRole('option', { name: 'Agent', exact: true })).toHaveCount(1)
    },
  )
})
