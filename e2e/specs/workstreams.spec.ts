// Workstreams on a local project: make one, build in its chat, find it again.
import { test, expect } from 'e2e-engine'
import { cleanups } from './helpers/settings'
import { newWorkstream, pickModel, row, say, title } from './helpers/workstreams'

const EMPTY_CHAT = 'Say what to build.'
const later = cleanups()

test.describe('Workstreams', () => {
  test('Create a workstream', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-CREATE-WORKSTREAM-001' },
  }, async ({ page, goto, unique }) => {
    // A new workstream opens on its chat, empty, with its name at the top and its row in the
    // list beside it; Ship is not offered before a step exists, and it has no board or tickets.
    const name = unique('ws')
    await newWorkstream(page, goto, later, name)
    await expect(page.getByText(EMPTY_CHAT)).toBeVisible({ timeout: 15_000 })
    await expect(row(page, name)).toBeVisible()
    await expect(page.getByRole('button', { name: /^Ship\b/ })).toHaveCount(0)
    await expect(page.getByRole('tab', { name: 'Board' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Add ticket' })).toHaveCount(0)
  })

  test('A message is built as a step, and the tab opens the workstream last open', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-HOME-LATEST-CHAT-003' },
  }, async ({ page, goto, unique }) => {
    // A message that changes a file is answered and saved as a step ("1 file changed"); the
    // other workstream's chat stays empty; Workstreams opens the one that was open last.
    const a = unique('ws-a')
    const c = unique('ws-c')
    await newWorkstream(page, goto, later, c)
    await newWorkstream(page, goto, later, a)
    await pickModel(page)
    await say(page, `write ${a}.txt: alpha`)
    await expect(page.getByText(`Wrote ${a}.txt.`)).toBeVisible({ timeout: 90_000 })
    await expect(page.getByRole('group', { name: 'Step: 1 file changed' })).toBeVisible({ timeout: 30_000 })
    await expect(page.getByRole('button', { name: /^Ship\b/ })).toBeEnabled({ timeout: 15_000 })

    await row(page, c).click()
    await expect(title(page, c)).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText(EMPTY_CHAT)).toBeVisible({ timeout: 15_000 })
    await expect(page.getByText(`Wrote ${a}.txt.`)).toHaveCount(0)

    await row(page, a).click()
    await expect(page.getByText(`Wrote ${a}.txt.`)).toBeVisible({ timeout: 15_000 })
    await goto('/devtools?tab=agents')
    await goto('/devtools?tab=streams')
    await expect(title(page, a)).toBeVisible({ timeout: 15_000 })
  })
})
