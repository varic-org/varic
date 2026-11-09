// Project settings → Knowledge: product-intent entries, one line each, under a budget.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { type Goto, cleanups } from './helpers/settings'

const NONE_YET = 'No product intent yet'
const later = cleanups()

async function openKnowledge(page: Page, goto: Goto) {
  await goto('/devtools?tab=settings')
  await page
    .getByRole('navigation', { name: 'Project settings' })
    .getByRole('button', { name: 'Knowledge' })
    .click()
  await expect(page.getByRole('heading', { level: 2, name: 'Knowledge' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByText('of 30 entries')).toBeVisible({ timeout: 15_000 })
}

/** Retires every entry shown: a test's entries are its own, the boot seeds none. */
async function retireAll(page: Page, goto: Goto) {
  await openKnowledge(page, goto)
  const retire = page.getByRole('button', { name: 'Retire', exact: true })
  for (let n = await retire.count(); n; n = await retire.count()) {
    await retire.first().click()
    await expect(retire).toHaveCount(n - 1, { timeout: 15_000 })
  }
}

async function editor(page: Page) {
  await page.getByRole('button', { name: 'Add entry' }).click()
  return page.getByRole('textbox', { name: 'Markdown editor' })
}

test.describe('Knowledge', () => {
  test.beforeEach(({ page, goto }) => later(() => retireAll(page, goto)))

  test('Knowledge entries are listed and retired', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'SETTINGS-KNOWLEDGE-ENTRIES-001' },
  }, async ({ page, goto, unique }) => {
    // A saved entry is listed under Intent with Move up, Move down, Edit and Retire; after
    // Retire the list is back to "No product intent yet".
    const text = `Built for small clinics in ${unique('town')}.`
    await openKnowledge(page, goto)
    await expect(page.getByText(NONE_YET, { exact: true })).toBeVisible()

    const box = await editor(page)
    await box.fill(text)
    await expect(page.getByText(`${text.length}/300`, { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Add entry' }).click()
    await expect(box).toHaveCount(0, { timeout: 15_000 })
    const entry = page.getByRole('group', { name: text, exact: true })
    await expect(entry).toBeVisible({ timeout: 15_000 })
    for (const name of ['Move up', 'Move down', 'Edit', 'Retire'])
      await expect(entry.getByRole('button', { name, exact: true })).toHaveCount(1)
    await expect(page.getByText(NONE_YET, { exact: true })).toHaveCount(0)
    await expect(page.getByText('1 of 30 entries', { exact: true })).toBeVisible()

    await entry.getByRole('button', { name: 'Retire', exact: true }).click()
    await expect(page.getByText(NONE_YET, { exact: true })).toBeVisible({ timeout: 15_000 })
    await expect(entry).toHaveCount(0)

    await openKnowledge(page, goto)
    await expect(page.getByText(NONE_YET, { exact: true })).toBeVisible()
  })

  test('A Knowledge entry is one line', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'SETTINGS-KNOWLEDGE-ONE-LINE-001' },
  }, async ({ page, goto, unique }) => {
    // Leaving the editor folds a two-line "- " text into one line and says "Line breaks removed
    // — an entry is one line in the prompt. Check it still reads right."; the preview shows
    // **never** in bold while the counter counts the asterisks; the saved row is bold too; over
    // 300 the counter reads "N/300 · M over" and Add entry is disabled; the budget help says
    // "Order decides what survives.".
    const tag = unique('orders')
    const source = `Orders on ${tag} must **never** be shared with a third party.`
    await openKnowledge(page, goto)

    let box = await editor(page)
    await box.fill(`- Orders on ${tag} must **never** be shared\nwith a third party.`)
    await page.getByRole('heading', { level: 2, name: 'Knowledge' }).click()
    await expect(box).toHaveValue(source)
    await expect(
      page.getByText(
        'Line breaks removed — an entry is one line in the prompt. Check it still reads right.',
        { exact: true },
      ),
    ).toBeVisible()
    await expect(page.getByText(`${source.length}/300`, { exact: true })).toBeVisible()
    await expect(page.getByRole('strong').filter({ hasText: 'never' })).toBeVisible()

    await page.getByRole('button', { name: 'Add entry' }).click()
    await expect(box).toHaveCount(0, { timeout: 15_000 })
    const saved = page.getByRole('group', { name: source.replaceAll('**', ''), exact: true })
    await expect(saved).toBeVisible()
    await expect(saved.getByRole('strong')).toHaveText('never')
    await expect(page.getByText('**never**')).toHaveCount(0)

    box = await editor(page)
    await box.fill('x'.repeat(320))
    await expect(page.getByText('320/300 · 20 over', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Add entry' })).toBeDisabled()
    await page.getByRole('button', { name: 'Cancel' }).click()

    await page.getByRole('button', { name: 'About Injection budget' }).click()
    await expect(page.getByText('Order decides what survives.', { exact: true })).toBeVisible()
    await expect(
      page.getByText("The block fills top-down and stops at the first entry that doesn't fit"),
    ).toBeVisible()
    await expect(
      page.getByText(/Use\s+Move up and Move down\s+to put what matters most at the top\./),
    ).toBeAttached()
  })
})
