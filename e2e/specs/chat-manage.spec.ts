// AI Chat's list and failed turns: title, pin, search, delete; a refused sign-in's alert.
// `STUB-AUTHFAIL` in a question makes the stub `claude` end the turn as the API refusing the
// credential. Each stub turn writes `<stub_dir>/<pid>.json` holding the prompt it was given.
import { ANSWER, type Chat, caseId, expect, test } from './helpers/chat'

const EXPIRED = 'Your Claude sign-in expired'

async function ask(chat: Chat, question: string) {
  await chat.newChat()
  await chat.send(question)
  await chat.answers(1)
}

test.describe('Chat manage', () => {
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

  test(
    'A renamed chat is found by search; a deleted chat is gone, also after a reload',
    { tag: ['@smoke'], annotation: caseId('CHAT-CONVERSATIONS-MANAGE-001') },
    async ({ chat }) => {
      // A chat renamed to "Commits <id>" is found by the search box, which then shows only it;
      // deleting a second chat (after "Delete conversation?") removes it from the list, also
      // after a reload, and the renamed one remains.
      const pg = chat.page
      const u = chat.unique('manage')
      const first = `what is a commit? ${u}`
      const second = `what is a branch? ${u}`
      const renamed = `Commits ${u}`
      await ask(chat, first)
      await ask(chat, second)
      await chat.rename(first, renamed)

      const search = pg.getByRole('textbox', { name: 'Search chats' })
      await search.fill(renamed)
      await expect(chat.chatRow(renamed)).toBeVisible()
      await expect(chat.chatRow(second)).toHaveCount(0)
      await expect(chat.chatRow('Older idea')).toHaveCount(0)
      await search.fill('')
      await expect(chat.chatRow(second)).toBeVisible()

      await chat.rowAction(second, 'Delete conversation')
      const dialog = pg.getByRole('dialog', { name: 'Delete conversation' })
      await expect(dialog).toContainText('Delete conversation?')
      await dialog.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(chat.chatRow(second)).toHaveCount(0)
      await expect(chat.chatRow(renamed)).toBeVisible()

      await pg.reload()
      await expect(chat.chatRow(renamed)).toBeVisible({ timeout: 15_000 })
      await expect(chat.chatRow(second)).toHaveCount(0)
    },
  )

  test(
    'A refused sign-in shows one alert naming Claude; Retry sends the question again',
    { tag: ['@smoke'], annotation: caseId('CHAT-FAILED-TURN-NAMES-VENDOR-001') },
    async ({ chat }) => {
      // A refused sign-in shows one alert, where the answer would be, naming the vendor that
      // refused (Claude, this project's) and the fix, with no answer bubble. "Retry" sends the
      // same question again without retyping and without repeating it in the transcript; no OS
      // dialog appears.
      const pg = chat.page
      const dialogs: string[] = []
      pg.on('dialog', (d) => {
        dialogs.push(d.message())
        void d.dismiss()
      })
      const u = chat.unique('vendor')
      const question = `say hello STUB-AUTHFAIL ${u}`
      await chat.newChat()
      await chat.send(question)
      const alert = chat.transcript.getByRole('alert')
      await expect(alert).toContainText(EXPIRED, { timeout: 60_000 })
      await expect(alert).toContainText('Reconnect Claude subscription')
      await expect(alert).not.toContainText(/ChatGPT|Gemini|OpenAI/)
      await expect(chat.transcript.getByText(ANSWER)).toHaveCount(0)
      expect(await chat.stubPrompts(u)).toHaveLength(1)

      await alert.getByRole('button', { name: 'Retry last message' }).click()
      expect(await chat.stubPrompts(u, 2), 'Retry did not send the question again').toHaveLength(2)
      await expect(pg.getByRole('button', { name: 'Send message' })).toBeVisible({
        timeout: 60_000,
      })
      await expect(alert).toHaveCount(1, { timeout: 60_000 })
      await expect(alert).toContainText(EXPIRED)
      await expect(chat.transcript.getByText(question, { exact: true })).toHaveCount(1)
      expect(dialogs).toEqual([])
    },
  )

  test(
    'A failed first turn keeps its alert when reopened and the alert never reaches the model',
    { tag: ['@regression'], annotation: caseId('CHAT-FAILED-TURN-KEPT-AFTER-RELOAD-002') },
    async ({ chat }) => {
      // A first turn that failed keeps its alert: the chat stays listed and, reopened, still
      // shows the question with the same alert under it. The alert's sentence never reaches the
      // model with the next question (which the stub fails again: the history still holds
      // STUB-AUTHFAIL).
      const u = chat.unique('kept')
      const question = `say hello STUB-AUTHFAIL ${u}`
      await chat.newChat()
      await chat.send(question)
      await expect(chat.transcript.getByRole('alert')).toContainText(EXPIRED, { timeout: 60_000 })

      await chat.goto('/devtools?tab=chat')
      await chat.chatRow(question).click()
      await expect(chat.transcript.getByText(question, { exact: true })).toBeVisible()
      await expect(chat.transcript.getByText(ANSWER)).toHaveCount(0)
      let kept = true
      try {
        await expect(chat.transcript.getByRole('alert')).toContainText(EXPIRED)
      } catch {
        kept = false
      }

      const followUp = `and now? ${u}`
      await chat.send(followUp)
      const later = await chat.stubPrompts(followUp, 1)
      expect(later).toHaveLength(1)
      expect(later[0]).not.toContain('sign-in expired')
      expect(
        kept,
        'reopened, the failed first turn shows its question but no alert',
      ).toBe(true)
    },
  )
})
