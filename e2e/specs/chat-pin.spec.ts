// AI Chat's pin. R23's gate: every test in this file is `@smoke`.
import { type Chat, expect, test } from './helpers/chat'

async function ask(chat: Chat, question: string) {
  await chat.newChat()
  await chat.send(question)
  await chat.answers(1)
}

test.describe('Chat pin', () => {
  // No case id: CHAT-LANDING-SYNC-TITLE-PIN-001 is a workspace chat's sync (a project chat never
  // syncs) — workspace-chat.spec.ts "title and pin on workspace chat" claims it.
  test('On a project chat an emoji title and a pin show at once under Pinned; unpinned it goes back', { tag: ['@smoke'] }, async ({ chat }) => {
    // On a project chat an emoji title and a pin show in the chat list at once — under
    // "Pinned" — with no "not synced" or "over 1 MB" notice; unpinned, the chat goes back under
    // "Chats".
    const pg = chat.page
    const u = chat.unique('sync')
    const question = `say ok. ${u}`
    const title = `Trip 🚀 ${u}`
    await ask(chat, question)
    await chat.rename(question, title)
    await chat.rowAction(title, 'Pin conversation')
    await expect(
      chat.chatRow(title).getByRole('button', { name: 'Unpin conversation' }),
    ).toBeAttached({ timeout: 10_000 })
    await chat.expectSection(title, 'Pinned')
    await expect(pg.getByText(/not synced/i)).toHaveCount(0)
    await expect(pg.getByText(/over 1 MB/)).toHaveCount(0)

    await pg.reload()
    await expect(chat.chatRow(title)).toBeVisible({ timeout: 15_000 })
    await chat.expectSection(title, 'Pinned')
    await chat.rowAction(title, 'Unpin conversation')
    await expect(
      chat.chatRow(title).getByRole('button', { name: 'Pin conversation' }),
    ).toBeAttached()
    await chat.expectSection(title, 'Chats')
  })
})
