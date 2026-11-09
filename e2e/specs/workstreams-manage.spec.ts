// Workstreams on a local project, without the runner: readable branch names, discarding one.
import { test, expect } from 'e2e-engine'
import { cleanups } from './helpers/settings'
import { card, newWorkstream } from './helpers/workstreams'

const later = cleanups()

test.describe('WorkstreamsManage', () => {
  test('Branch names are readable', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-BRANCH-NAMES-READABLE-001' },
  }, async ({ page, goto, unique }) => {
    // A workstream's branch is named from its title: "Checkout redesign …" →
    // "runner/feat/checkout-redesign-…-s<n>", "Fix login timeout …" →
    // "runner/fix/fix-login-timeout-…-s<n>"; a title with nothing to slug ("🚀🎉") gets
    // "runner/stream-<n>", never "runner/feat/-s…".
    const tag = unique('c').split('-')[1]
    const feat = `Checkout redesign ${tag}`
    const fix = `Fix login timeout ${tag}`
    for (const name of [feat, fix]) await newWorkstream(page, goto, later, name)
    await goto('/devtools?tab=streams')
    await expect(card(page, feat)).toContainText(
      new RegExp(`runner/feat/checkout-redesign-${tag}-s\\d+\\s*→`),
      { timeout: 15_000 },
    )
    await expect(card(page, fix)).toContainText(
      new RegExp(`runner/fix/fix-login-timeout-${tag}-s\\d+\\s*→`),
    )

    await newWorkstream(page, goto, later, '🚀🎉')
    await goto('/devtools?tab=streams')
    const cards = page.getByRole('button', { name: 'Open workstream 🚀🎉', exact: true })
    await expect(cards.last()).toContainText(/runner\/stream-\d+\s*→/, { timeout: 15_000 })
    await expect(cards.last()).not.toContainText('runner/feat/-s')
  })

  test('Discard a workstream', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-DISCARD-WORKSTREAM-001' },
  }, async ({ page, goto, unique }) => {
    // Workstream options → Discard workstream… asks "Discard “<name>”?" ("This can’t be
    // undone."); confirmed, only that card is gone from Workstreams — the other is unchanged.
    const keep = unique('ws-keep')
    const gone = unique('ws-gone')
    await newWorkstream(page, goto, later, keep)
    await goto('/devtools?tab=streams')
    await expect(card(page, keep)).toBeVisible({ timeout: 15_000 })
    await newWorkstream(page, goto, null, gone)

    await page.getByRole('button', { name: 'Workstream options', exact: true }).click()
    await page
      .getByRole('menu', { name: 'Workstream options' })
      .getByRole('menuitem', { name: 'Discard workstream…' })
      .click()
    const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
    await expect(confirm).toContainText(`Discard “${gone}”?`)
    await expect(confirm).toContainText('This can’t be undone.')
    await confirm.getByRole('button', { name: 'Discard workstream' }).click()
    await expect(confirm).toHaveCount(0, { timeout: 15_000 })

    await goto('/devtools?tab=streams')
    await expect(card(page, keep)).toBeVisible({ timeout: 15_000 })
    await expect(card(page, gone)).toHaveCount(0)
    await expect(card(page, keep)).toContainText(new RegExp(`runner/feat/${keep}-s\\d+`))
    await expect(card(page, keep)).toContainText('No chats yet')
  })

  test('A Home card menu opens Discard and Rename', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSTREAMS-BUG-HOME-CARD-MENU-DEAD' },
  }, async ({ page, goto, unique }) => {
    // The Home card's "Workstream options for <name>" menu offers Rename and Discard
    // workstream…; each opens the same dialog the room's menu opens, by click or by keyboard.
    const name = unique('ws-card')
    await newWorkstream(page, goto, later, name)
    await goto('/devtools?tab=streams')
    const options = page.getByRole('button', { name: `Workstream options for ${name}` })
    await card(page, name).hover()
    await options.click()
    await page.getByRole('menuitem', { name: 'Discard workstream…' }).click()
    const confirm = page.getByRole('dialog', { name: 'Discard workstream' })
    await expect(confirm).toContainText(`Discard “${name}”?`)
    await page.waitForTimeout(500)
    await expect(confirm).toBeVisible()
    await confirm.getByRole('button', { name: 'Cancel' }).click()
    await expect(confirm).toHaveCount(0)

    await options.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('menuitem', { name: 'Rename' })).toHaveAttribute('data-highlighted', '')
    await page.keyboard.press('Enter')
    const rename = page.getByRole('dialog', { name: 'Rename workstream' })
    await expect(rename.getByRole('textbox', { name: 'Workstream name' })).toHaveValue(name)
    await page.waitForTimeout(500)
    await expect(rename).toBeVisible()
    await rename.getByRole('button', { name: 'Cancel' }).click()
    await expect(rename).toHaveCount(0)
    await expect(card(page, name)).toBeVisible()
  })
})
