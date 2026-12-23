// Naming: the workspace's branch and PR templates, read-only on a project.
// Each test puts the workspace back the way the boot left it, so no other spec sees its choice.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { type Goto, cleanups, openSection, section } from './helpers/settings'

const later = cleanups()

test.describe('ProjectSettings', () => {
  test('Naming templates are checked and saved', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'SETTINGS-NAMING-TEMPLATES-001' },
  }, async ({ page, goto, api, app }) => {
    // Naming is the workspace's: the project's pane is read-only, every row "From workspace".
    // In Workspace settings › Branches & PRs a misspelt variable reads "varic doesn’t know {tikcet}. Did
    // you mean {ticket}?"; agents/{slug} clears it and previews a branch starting "agents/";
    // after Save the pane says "Saved ✓", the Branches & PRs caption reads "agents/{slug}", and the
    // project inherits it.
    const template = async (): Promise<string> => {
      const res = await api('GET', `/api/devtools/projects/${app.state.project_id}/`)
      expect(res.ok, `${res.status} ${res.text}`).toBe(true)
      return res.json.branch_template
    }
    const original = await template()

    later(async () => {
      await openWorkspaceNaming(page, goto)
      const branch = page.getByRole('textbox', { name: 'Branch name' })
      // The field paints empty before the stored template loads: wait for what this test saved,
      // or every later branch in the run is named agents/… (workstream specs read it).
      await expect(branch).toHaveValue('agents/{slug}', { timeout: 10_000 })
      await branch.fill(original)
      await page.getByRole('button', { name: 'Save', exact: true }).click()
      await expect.poll(template, { timeout: 10_000 }).toBe(original)
    })

    await openWorkspaceNaming(page, goto)
    const branch = page.getByRole('textbox', { name: 'Branch name' })
    await branch.fill('agents/{tikcet}')
    await expect(
      page
        .getByRole('alert')
        .filter({ hasText: 'varic doesn’t know {tikcet}. Did you mean {ticket}?' }),
    ).toBeVisible()
    await expect(branch).toHaveAttribute('aria-invalid', 'true')

    await branch.fill('agents/{slug}')
    await expect(page.getByRole('alert').filter({ hasText: 'doesn’t know' })).toHaveCount(0)
    const preview = page.getByRole('status')
    await expect(preview.getByText(/^agents\//).first()).toBeVisible()
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByText('Saved ✓', { exact: true })).toBeVisible()
    await expect(
      page.getByRole('navigation', { name: 'Workspace settings' }).getByRole('button', { name: /^Branches & PRs/ }),
    ).toHaveAccessibleName(/agents\/\{slug\}/)
    await expect.poll(template, { timeout: 10_000 }).toBe('agents/{slug}')
  })

  test('Naming fallback note names the case it is about', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'SETTINGS-NAMING-FALLBACK-NOTE-001' },
  }, async ({ page, goto }) => {
    // In Workspace settings › Branches & PRs, agents/{slug} previews "agents/checkout-redesign-s58" for
    // the sample; the note under it is about a workstream with no name and no ticket — it never
    // says that this preview renders to nothing. agents/{date} can always render, so no note at
    // all. Nothing saved.
    await openWorkspaceNaming(page, goto)
    const branch = page.getByRole('textbox', { name: 'Branch name' })
    const preview = page.getByRole('status').filter({ hasText: 'PR title' }).first()
    const note = page.getByText(/renders to nothing but the run id/)
    await branch.fill('agents/{slug}')
    await expect(preview).toContainText('agents/checkout-redesign-s58')
    await expect(note).toHaveText(
      'When a workstream’s name and ticket give this template nothing to use, it renders to ' +
        'nothing but the run id, so varic uses its own name for that workstream instead.',
    )
    await expect(page.getByText('This renders to nothing but the run id')).toHaveCount(0)

    await branch.fill('agents/{date}')
    await expect(preview).toContainText(/agents\/\d{4}-\d{2}-\d{2}/)
    await expect(note).toHaveCount(0)
  })
})

/** Project settings › Branches & PRs is read-only — "From workspace" on every row, no field to type
 *  in — and its "Edit in workspace settings" opens Workspace settings › Branches & PRs. */
async function openWorkspaceNaming(page: Page, goto: Goto) {
  await openSection(page, goto, 'Branches & PRs')
  await expect(section(page, 'Branches & PRs')).toHaveAccessibleName(/From workspace/)
  await expect(page.getByText('Set once for the whole workspace.')).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Branch name' })).toHaveCount(0)
  await page.getByRole('button', { name: 'Edit in workspace settings' }).click()
  await expect(page.getByRole('navigation', { name: 'Workspace settings' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByRole('heading', { level: 2, name: 'Branches & PRs' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Branch name' })).toBeVisible({ timeout: 15_000 })
}
