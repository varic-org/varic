// Workstreams on a local project, without the runner: make one, chat in it, find it again.
import { test, expect } from 'e2e-engine'
import { cleanups, escape } from './helpers/settings'
import { card, newWorkstream } from './helpers/workstreams'

const EMPTY_ROOM = 'What should the agents do?'
// What the boot's stub CLI answers a project chat with on the fake lane.
const STUB_ANSWER = /STUB ANSWER/
const later = cleanups()

test.describe('Workstreams', () => {
  test('Create a workstream', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-CREATE-WORKSTREAM-001' },
  }, async ({ page, goto, unique }) => {
    // A new workstream opens its room with the pill "Workstream <name>"; its board says "No
    // tickets on this board" with "Add ticket" and "Open chat" and offers neither "Ship this
    // stream" nor "Sync with main"; back on Workstreams its card is listed.
    const name = unique('ws')
    await newWorkstream(page, goto, later, name)
    await page.getByRole('tab', { name: 'Board' }).click()
    await expect(page.getByText('No tickets on this board')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole('button', { name: 'Add ticket' }).first()).toBeVisible()
    await expect(page.getByRole('button', { name: 'Open chat' })).toBeVisible()
    await expect(page.getByRole('button', { name: /Ship this stream/ })).toHaveCount(0)
    await expect(page.getByRole('button', { name: /Sync with main/ })).toHaveCount(0)

    await goto('/devtools?tab=streams')
    await expect(card(page, name)).toBeVisible({ timeout: 15_000 })
    await expect(card(page, name)).toContainText('No chats yet')
  })

  test('A Home card opens its latest chat', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'WORKSTREAMS-WS-HOME-LATEST-CHAT-003' },
  }, async ({ page, goto, unique }) => {
    // On Home a workstream with a chat reads "Continue · <chat title>" and opens straight on
    // that chat's exchange; one with no chat reads "No chats yet" and opens on "What should the
    // agents do?". Each card shows its branch line "runner/feat/<name>-s<n> → main".
    const a = unique('ws-a')
    const c = unique('ws-c')
    await newWorkstream(page, goto, later, c)
    await newWorkstream(page, goto, later, a)
    await expect(page.getByText(EMPTY_ROOM)).toBeVisible()
    await page.getByRole('textbox', { name: 'Chat message' }).fill(`alpha ${a}`)
    await page.getByRole('button', { name: 'Send message' }).click()
    const transcript = page.getByRole('log', { name: 'Conversation transcript' })
    await expect(transcript.getByText(`alpha ${a}`)).toBeVisible({ timeout: 15_000 })
    await expect(transcript.getByText(STUB_ANSWER)).toBeVisible({ timeout: 90_000 })

    await goto('/devtools?tab=streams')
    await expect(card(page, a)).toContainText(/Continue · /, { timeout: 15_000 })
    await expect(card(page, c)).toContainText('No chats yet')
    for (const name of [a, c])
      await expect(card(page, name)).toContainText(
        new RegExp(`runner/feat/${escape(name)}-s\\d+\\s*→\\s*main`),
      )
    await expect(page.getByRole('button', { name: 'New workstream' })).toBeVisible()

    await card(page, a).click()
    await expect(transcript.getByText(`alpha ${a}`)).toBeVisible({ timeout: 15_000 })
    await expect(transcript.getByText(STUB_ANSWER)).toBeVisible()
    await expect(page.getByText(EMPTY_ROOM)).toHaveCount(0)

    await goto('/devtools?tab=streams')
    await card(page, c).click()
    await expect(page.getByRole('button', { name: 'Switch workstream' })).toContainText(c)
    await expect(page.getByText(EMPTY_ROOM)).toBeVisible({ timeout: 15_000 })
  })
})
