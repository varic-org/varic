import type { Page } from '@playwright/test'
import { expect } from 'e2e-engine'
import type { Goto, Later } from './settings'

/** A workstream's row in the list beside the chat. */
export const row = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Workstreams' }).getByRole('group', { name, exact: true })

/** The open workstream's name, at the top of its chat. */
export const title = (page: Page, name: string) =>
  page.getByRole('heading', { level: 1, name, exact: true })

/** Discards workstream `name` from its row's menu. */
export async function discard(page: Page, goto: Goto, name: string) {
  await goto('/devtools?tab=streams')
  await row(page, name).getByRole('button', { name: `Workstream options for ${name}` }).click()
  await page.getByRole('menuitem', { name: 'Discard workstream…' }).click()
  const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
  await confirm.getByRole('button', { name: 'Discard workstream' }).click()
  await expect(confirm).toHaveCount(0, { timeout: 15_000 })
  await expect(row(page, name)).toHaveCount(0, { timeout: 15_000 })
}

/** Workstreams → New workstream → name it → Create workstream; its chat opens. Discarded after
 * the test unless `later` is null (the test discards it itself). */
export async function newWorkstream(page: Page, goto: Goto, later: Later | null, name: string) {
  await goto('/devtools?tab=streams')
  await page.getByRole('button', { name: 'New workstream' }).first().click()
  const dialog = page.getByRole('dialog', { name: 'New workstream' })
  await dialog.getByRole('textbox', { name: 'Workstream name' }).fill(name)
  await dialog.getByRole('button', { name: 'Create workstream' }).click()
  await expect(title(page, name)).toBeVisible({ timeout: 30_000 })
  later?.(() => discard(page, goto, name))
}

/** The chat's model, picked by the person: no message goes before one is. */
export async function pickModel(page: Page) {
  const picker = page.getByRole('button', { name: /^Model: / })
  await expect(picker).toBeVisible({ timeout: 15_000 })
  if (!/Choose a model/.test((await picker.getAttribute('aria-label')) ?? '')) return
  await picker.click()
  await page.getByRole('option').first().click()
  await expect(picker).not.toHaveAccessibleName(/Choose a model/, { timeout: 15_000 })
}

/** Sends `text` in the open chat. */
export async function say(page: Page, text: string) {
  await page.getByRole('textbox', { name: 'Message' }).fill(text)
  await page.getByRole('button', { name: 'Send message' }).click()
}
