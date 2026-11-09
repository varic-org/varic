import type { Page } from '@playwright/test'
import { expect } from 'e2e-engine'
import type { Goto, Later } from './settings'

export const card = (page: Page, name: string) =>
  page.getByRole('button', { name: `Open workstream ${name}`, exact: true })

/** Opens workstream `name` from Workstreams and discards it from the room's menu. */
export async function discard(page: Page, goto: Goto, name: string) {
  await goto('/devtools?tab=streams')
  await card(page, name).click({ timeout: 15_000 })
  await expect(page.getByRole('button', { name: 'Switch workstream' })).toContainText(name)
  await page.getByRole('button', { name: 'Workstream options', exact: true }).click()
  await page
    .getByRole('menu', { name: 'Workstream options' })
    .getByRole('menuitem', { name: 'Discard workstream…' })
    .click()
  const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
  await confirm.getByRole('button', { name: 'Discard workstream' }).click()
  await expect(confirm).toHaveCount(0, { timeout: 15_000 })
  await goto('/devtools?tab=streams')
  await expect(card(page, name)).toHaveCount(0, { timeout: 15_000 })
}

/** Workstreams → New workstream → name it → Create workstream; the room opens. Discarded after
 * the test unless `later` is null (the test discards it itself). */
export async function newWorkstream(page: Page, goto: Goto, later: Later | null, name: string) {
  await goto('/devtools?tab=streams')
  await page.getByRole('button', { name: 'New workstream' }).click()
  const dialog = page.getByRole('dialog', { name: 'New workstream' })
  await dialog.getByRole('textbox', { name: 'Workstream name' }).fill(name)
  await dialog.getByRole('button', { name: 'Create workstream' }).click()
  await expect(page.getByRole('button', { name: 'Switch workstream' })).toContainText(name, {
    timeout: 30_000,
  })
  later?.(() => discard(page, goto, name))
}
