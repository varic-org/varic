// AI Chat in a project: ask, Stop.
// Answers come from the stub `claude` (see helpers/chat.ts).
import { ANSWER, caseId, expect, test } from './helpers/chat'

/** The composer's context ring, by its accessible name: a share of a known window, or the
 * amount alone when the window is unknown — never empty, never zero. */
const CONTEXT_RING =
  /^Context \d{1,3}% used, [1-9][\d.]*[kM]? of [1-9][\d.]*[kM]?(, compresses soon)?$|^[1-9][\d.]*[kM]? context used, window unknown$/

test.describe('Chat', () => {
  test(
    'A question in the project chat gets an answer, its context and cost show by the model picker, kept on reopen',
    { tag: ['@p0', '@smoke', '@real'], annotation: caseId('CHAT-ASK-IN-PROJECT-001') },
    async ({ chat, app }) => {
      // A question in the project chat gets an answer under it with an `in N · out N · <model>`
      // line; by the model picker the context ring names how full the chat is ("Context N% used,
      // X of Y", or "X context used, window unknown") and "Cost $…" shows; reopened, the chat
      // still holds the question, the answer and the ring.
      const pg = chat.page
      const question = `what is a commit? ${chat.unique('ask')}`
      await chat.newChat()
      await chat.send(question)
      await chat.answers(1)
      if (app.lane === 'fake') await expect(chat.transcript.getByText(ANSWER)).toBeVisible()
      await expect(chat.transcript.getByText(/^in [1-9]\d* · out [1-9]\d* · /)).toBeVisible()
      await expect(pg.getByText('Cost', { exact: true }).locator('..')).toHaveText(
        /^Cost\s*\$\d+\.\d\d$/,
      )
      await expect(pg.getByRole('button', { name: CONTEXT_RING })).toBeVisible()

      await chat.goto('/devtools?tab=chat')
      await chat.chatRow(question).click()
      await expect(chat.transcript.getByText(question, { exact: true })).toBeVisible()
      await chat.answers(1)
      if (app.lane === 'fake') await expect(chat.transcript.getByText(ANSWER)).toBeVisible()
      await expect(pg.getByRole('button', { name: CONTEXT_RING })).toBeVisible()
    },
  )

  test(
    'Stop generation ends a running reply and nothing is saved; leaving does not stop another chat',
    { tag: ['@smoke'], annotation: caseId('CHAT-STOP-IN-PROJECT-001') },
    async ({ chat }) => {
      // "Stop generation" ends a running reply at once: the turn reads stopped, the chat stays
      // listed and no answer is saved. While a second chat's reply runs the box takes no new
      // message; leaving and coming back does not stop it — it finishes and is kept.
      const pg = chat.page
      const { gate, question: first } = chat.slowTurn('stop')
      const { question: second } = chat.slowTurn('leave')

      await chat.newChat()
      await chat.send(first)
      await expect(chat.transcript.getByText('Reading README.md...')).not.toHaveCount(0)
      await chat.pressStop()
      await expect(chat.chatRow(first)).toBeVisible()

      await pg.getByRole('button', { name: 'New chat' }).click()
      await chat.send(second)
      await expect(pg.getByRole('button', { name: 'Stop generation' })).toBeVisible()
      await expect(pg.getByRole('textbox', { name: 'Chat message' })).toBeDisabled()
      await expect(pg.getByRole('button', { name: 'Send message' })).toHaveCount(0)

      await chat.rail('Workstreams').click()
      await expect(pg.getByRole('button', { name: 'New workstream' })).toBeVisible()
      await chat.rail('AI Chat').click()
      chat.release(gate)
      await chat.chatRow(second).click()
      await expect(chat.transcript.getByText(second, { exact: true })).toBeVisible()
      await chat.answers(1)
      await expect(chat.transcript.getByText(ANSWER)).toBeVisible()

      // The release let the first turn's stub go too, had Stop not ended it: wait it out, then
      // read the chat as stored.
      await chat.waitStubExit(first)
      await pg.reload()
      await expect(chat.chatRow(first)).toBeVisible({ timeout: 15_000 })
      await chat.chatRow(first).click()
      await expect(chat.transcript.getByText(first, { exact: true })).toBeVisible()
      await expect(
        chat.transcript.getByText(ANSWER),
        'PRODUCT BUG: the stopped reply was saved once the model finished — Stop ended it ' +
          'on screen only',
      ).toHaveCount(0)
    },
  )

  test(
    'Stop pressed the moment it appears ends the reply too',
    { tag: ['@regression'], annotation: caseId('CHAT-STOP-IN-PROJECT-BUG-001') },
    async ({ chat }) => {
      // Stop pressed the moment it appears ends the reply too. It used to be silently ignored
      // for the first ~0.6 s of a reply: the turn ran on, Stop stayed shown.
      const { question } = chat.slowTurn('early')
      const stop = chat.page.getByRole('button', { name: 'Stop generation' })
      chat.defer(async () => {
        if (await stop.isVisible()) await stop.click()
      })
      await chat.newChat()
      await chat.send(question)
      await stop.click()
      await expect(
        chat.page.getByRole('button', { name: 'Send message' }),
        'a Stop pressed right after Send was ignored — the reply kept running',
      ).toBeVisible({ timeout: 10_000 })
    },
  )
})
