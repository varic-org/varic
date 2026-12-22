// Workstreams on a local project: readable branch names, renaming and discarding one.
import { test, expect } from 'e2e-engine'
import { cleanups } from './helpers/settings'
import { newWorkstream, row, title } from './helpers/workstreams'

const later = cleanups()

test.describe('WorkstreamsManage', () => {
  test('Branch names are readable', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-BRANCH-NAMES-READABLE-001' },
  }, async ({ page, goto, unique }) => {
    // A workstream's branch is named from its title and shown in its row and at the top of its
    // chat: "Checkout redesign …" → "feat/checkout-redesign-…", "Fix login timeout …" →
    // "fix/fix-login-timeout-…".
    const tag = unique('c').split('-')[1]
    const feat = `Checkout redesign ${tag}`
    const fix = `Fix login timeout ${tag}`
    for (const name of [feat, fix]) await newWorkstream(page, goto, later, name)
    await expect(row(page, feat)).toContainText(new RegExp(`feat/checkout-redesign-${tag}`), { timeout: 15_000 })
    await expect(row(page, fix)).toContainText(new RegExp(`fix/fix-login-timeout-${tag}`))
    await expect(page.getByRole('button', { name: new RegExp(`^Branch .*fix/fix-login-timeout-${tag}`) })).toBeVisible()
  })

  test('Discard a workstream', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-DISCARD-WORKSTREAM-001' },
  }, async ({ page, goto, unique }) => {
    // Workstream options → Discard workstream… asks "Discard “<name>”?" ("This can’t be
    // undone."); confirmed, only that row is gone and the other workstream opens in its place.
    const keep = unique('ws-keep')
    const gone = unique('ws-gone')
    await newWorkstream(page, goto, later, keep)
    await newWorkstream(page, goto, null, gone)

    await row(page, gone).getByRole('button', { name: `Workstream options for ${gone}` }).click()
    await page.getByRole('menuitem', { name: 'Discard workstream…' }).click()
    const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
    await expect(confirm).toContainText(`Discard “${gone}”?`)
    await expect(confirm).toContainText('This can’t be undone.')
    await confirm.getByRole('button', { name: 'Discard workstream' }).click()
    await expect(confirm).toHaveCount(0, { timeout: 15_000 })

    await expect(row(page, gone)).toHaveCount(0, { timeout: 15_000 })
    await expect(row(page, keep)).toBeVisible()
    await expect(page.getByRole('heading', { level: 1 })).not.toHaveText(gone)
    await goto('/devtools?tab=streams')
    await expect(row(page, gone)).toHaveCount(0)
    await expect(row(page, keep)).toBeVisible({ timeout: 15_000 })
  })

  test('A row menu opens Discard and Rename, and the name is renamed in place', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-BUG-HOME-CARD-MENU-DEAD' },
  }, async ({ page, goto, unique }) => {
    // The row's "Workstream options for <name>" menu offers Rename and Discard workstream…, by
    // click or by keyboard; the pencil by the name at the top renames it in place.
    const name = unique('ws-row')
    await newWorkstream(page, goto, null, name)
    const options = row(page, name).getByRole('button', { name: `Workstream options for ${name}` })
    await options.click()
    await page.getByRole('menuitem', { name: 'Discard workstream…' }).click()
    const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
    await expect(confirm).toContainText(`Discard “${name}”?`)
    await confirm.getByRole('button', { name: 'Cancel' }).click()
    await expect(confirm).toHaveCount(0)

    await options.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('menuitem', { name: 'Rename' })).toHaveAttribute('data-highlighted', '')
    await page.keyboard.press('Enter')
    const rename = page.getByRole('dialog', { name: 'Rename workstream' })
    await expect(rename.getByRole('textbox', { name: 'Workstream name' })).toHaveValue(name)
    await rename.getByRole('button', { name: 'Cancel' }).click()
    await expect(rename).toHaveCount(0)

    const renamed = `${name} two`
    await page.getByRole('button', { name: 'Rename this workstream' }).click()
    await page.getByRole('textbox', { name: 'Workstream name' }).fill(renamed)
    await page.keyboard.press('Enter')
    await expect(title(page, renamed)).toBeVisible({ timeout: 15_000 })
    await expect(row(page, renamed)).toBeVisible({ timeout: 15_000 })
    later(() => import('./helpers/workstreams').then(h => h.discard(page, goto, renamed)))
  })
})
