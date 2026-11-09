// Skills: write one, change it, delete it. Edit and delete have no catalog row yet, so they
// carry no case id.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { test } from './helpers/agents'

type Goto = (path: string) => Promise<unknown>

const NAME_BOX = 'e.g. Security review'
const DESCRIPTION_BOX = 'One line on what this skill does'

/** Skills → fill the New skill form → Create skill; the editor turns into Edit skill. */
async function newSkill(page: Page, goto: Goto, name: string, description = 'Summarise changes for users') {
  await goto('/devtools?tab=skills')
  await expect(page.getByText('New skill', { exact: true })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('textbox', { name: NAME_BOX }).fill(name)
  await page.getByRole('textbox', { name: DESCRIPTION_BOX }).fill(description)
  await page
    .getByRole('textbox', { name: 'Markdown editor' })
    .fill('Write release notes from the merged changes.')
  await page.getByRole('button', { name: 'Create skill' }).click()
  await expect(page.getByText('Edit skill', { exact: true })).toBeVisible({ timeout: 15_000 })
}

async function deleteSkill(page: Page, goto: Goto, name: string) {
  await goto('/devtools?tab=skills')
  await page.getByText(name, { exact: true }).click({ timeout: 15_000 })
  await expect(page.getByRole('textbox', { name: NAME_BOX })).toHaveValue(name)
  await page.getByRole('button', { name: 'Delete' }).click()
  await page.getByRole('button', { name: 'Confirm' }).click()
  await expect(page.getByText(name, { exact: true })).toHaveCount(0, { timeout: 15_000 })
}

test.describe('Skills', () => {
  test(
    'A new skill appears in the left list with its description; the editor switches to "Edit skill" with Save changes (disabled) and Delete',
    {
      tag: ['@smoke'],
      annotation: { type: 'case', description: 'SKILLS-CREATE-001' },
    },
    async ({ page, goto, unique, later }) => {
      const name = unique('Release notes')
      await goto('/devtools?tab=skills')
      await expect(page.getByRole('button', { name: 'Create skill' })).toBeDisabled({
        timeout: 15_000,
      })
      await newSkill(page, goto, name, `Summarise changes for users ${name}`)
      later(() => deleteSkill(page, goto, name))
      await expect(page.getByText(name, { exact: true })).toBeVisible()
      await expect(
        page.getByText(`Summarise changes for users ${name}`, { exact: true }),
      ).toBeVisible()
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()
      await expect(page.getByRole('button', { name: 'Delete' })).toBeVisible()
      await expect(page.getByRole('textbox', { name: NAME_BOX })).toHaveValue(name)

      await goto('/devtools?tab=skills')
      await expect(page.getByText(name, { exact: true })).toHaveCount(1, { timeout: 15_000 })
    },
  )

  test(
    "Changing a skill's description enables Save changes; after saving it is disabled again and a reload shows the new description",
    { tag: ['@smoke'] },
    async ({ page, goto, unique, later }) => {
      const name = unique('Release notes')
      const after = `Summarise changes for customers ${name}`
      await newSkill(page, goto, name)
      later(() => deleteSkill(page, goto, name))
      await page.getByRole('textbox', { name: DESCRIPTION_BOX }).fill(after)
      const save = page.getByRole('button', { name: 'Save changes' })
      await expect(save).toBeEnabled()
      await save.click()
      await expect(save).toBeDisabled({ timeout: 15_000 })
      // Disabled also means "saving": the list re-reads the skill only once the save landed.
      await expect(page.getByText(after, { exact: true })).toBeVisible({ timeout: 15_000 })

      await goto('/devtools?tab=skills')
      await page.getByText(name, { exact: true }).click()
      await expect(page.getByText('Edit skill', { exact: true })).toBeVisible()
      await expect(page.getByRole('textbox', { name: NAME_BOX })).toHaveValue(name)
      await expect(page.getByRole('textbox', { name: DESCRIPTION_BOX })).toHaveValue(after)
      await expect(page.getByRole('button', { name: 'Save changes' })).toBeDisabled()
    },
  )

  test(
    'Delete asks "Delete skill?"; Cancel keeps the skill, Confirm removes it, also after a reload',
    { tag: ['@smoke'] },
    async ({ page, goto, unique }) => {
      const name = unique('Release notes')
      await newSkill(page, goto, name)
      await page.getByRole('button', { name: 'Delete' }).click()
      await expect(page.getByText('Delete skill?', { exact: true })).toBeVisible()
      await page.getByRole('button', { name: 'Cancel' }).click()
      await expect(page.getByText(name, { exact: true })).toBeVisible()

      await page.getByRole('button', { name: 'Delete' }).click()
      await page.getByRole('button', { name: 'Confirm' }).click()
      await expect(page.getByText(name, { exact: true })).toHaveCount(0, { timeout: 15_000 })
      await goto('/devtools?tab=skills')
      await expect(page.getByText('New skill', { exact: true })).toBeVisible({ timeout: 15_000 })
      await expect(page.getByText(name, { exact: true })).toHaveCount(0)
    },
  )
})
