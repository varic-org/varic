// Workflows: build one on the canvas and keep it as a draft.
import { expect } from 'e2e-engine'
import { definition, deleteWorkflow, test } from './helpers/workflows'

test.describe('Workflows', () => {
  test(
    'A workflow of a Manual trigger and one Human gate, saved as a draft, is listed as a 2-step Draft that was never run',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-BUILD-AND-SAVE-DRAFT-002' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('orders')
      await goto('/devtools?tab=workflows')
      // The empty list (still loading) offers a second Create button; either starts one.
      await page.getByRole('button', { name: '＋ Create workflow' }).first().click()
      const title = page.getByRole('textbox', { name: 'Workflow name' })
      await expect(title).toHaveValue('Untitled workflow', { timeout: 15_000 })
      await expect(page.getByRole('combobox', { name: 'Template' })).toHaveValue('')
      await title.fill(name)
      later(() => deleteWorkflow(page, api, app, name))

      await page.getByText('Pick a trigger').click()
      await page.getByRole('combobox', { name: 'Run when' }).selectOption('Manually')
      await page.getByRole('button', { name: 'Apply changes' }).click()
      await expect(page.getByRole('button', { name: 'Applied' })).toBeDisabled()
      await page.getByRole('button', { name: 'Add a step after this one' }).click()
      await page
        .getByRole('listbox', { name: 'Step palette' })
        .getByRole('option', { name: 'Human gate' })
        .click()
      await expect(page.getByRole('group').filter({ hasText: 'Human gate' }).first()).toBeVisible()
      await page.getByRole('button', { name: 'Close' }).click()
      await page.getByRole('button', { name: 'Save draft' }).click()
      await expect(page.getByText('Saved draft ✓')).toBeVisible({ timeout: 15_000 })

      await page.getByRole('button', { name: '← Workflows' }).click()
      const row = page.getByRole('listitem', { name })
      await expect(row).toBeVisible({ timeout: 15_000 })
      await expect(row.getByRole('button', { name: `Activate ${name}` })).toBeVisible()
      await expect(row.getByRole('button', { name: `Deactivate ${name}` })).toHaveCount(0)
      await expect(row.getByRole('button', { name: `Run ${name}` })).toBeVisible()
      await expect(row).toContainText('2 steps · v1')
      await expect(row.getByText('Draft', { exact: true })).toBeVisible()

      const mine = await definition(api, app, name)
      expect(mine.length, `one stored workflow named ${name}: ${JSON.stringify(mine)}`).toBe(1)
      const wf = mine[0]
      expect(wf.is_active, 'saved as a draft, not active').toBe(false)
      expect(wf.version).toBe(1)
      expect(wf.kind).toBe('user')
      expect(wf.nodes.map((n: any) => n.type)).toEqual(['trigger', 'gate'])
      expect(wf.nodes[0].config.cfg.trigger).toBe('manual')
      expect(wf.last_run).toBeNull()
    },
  )
})
