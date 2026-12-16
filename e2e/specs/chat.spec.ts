// AI Chat in a project: ask, the General chat vs a workstream's, Plan's prose notice, Stop.
// Answers come from the stub `claude` (see helpers/chat.ts).
import { ANSWER, type Chat, PROSE_NOTICE, caseId, expect, test } from './helpers/chat'

/** In a new workstream: a Plan turn the stub answers in prose, then a plain turn. */
async function planThenPlain(chat: Chat, u: string) {
  await chat.newWorkstream(u)
  await chat.page.getByRole('button', { name: 'Plan', exact: true }).click()
  await chat.send(`Do not write a plan. Reply with only OK. ${u}`)
  await chat.answers(1)
  await chat.page.getByRole('button', { name: 'Remove Plan mode' }).click()
  await chat.send(`Reply with the word hi. plain-${u}`)
  await chat.answers(2)
}

async function assertOneProseNotice(chat: Chat) {
  const notice = chat.transcript.getByText(PROSE_NOTICE)
  await expect(notice).toHaveCount(1)
  await expect(notice).toContainText(
    'so there’s no plan card — the answer above is it. Ran on claude-',
  )
  await expect(chat.transcript.getByText('Created plan')).toHaveCount(0)
}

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

  // No case id: CHAT-GENERAL-PLAIN-ANSWER-001 is the wording difference, which the stub (it
  // answers both chats alike) cannot show; this checks only that both chats answer.
  test('The same question answers in the General chat and in a workstream chat', async ({ chat }) => {
    // The same question answers in the General chat and in a workstream's chat; the General
    // answer shows no code block. (The stub answers both alike: the wording difference the case
    // wants needs a real model.)
    const u = chat.unique('plain')
    const question = `what does this product do? ${u}`
    await chat.newChat()
    await chat.send(question)
    await chat.answers(1)
    await expect(chat.transcript.getByRole('code')).toHaveCount(0)
    await expect(chat.transcript.getByText(ANSWER)).toBeVisible()

    await chat.newWorkstream(u)
    await chat.send(question)
    await chat.answers(1)
    await expect(chat.transcript.getByText(ANSWER)).toBeVisible()
  })

  test(
    'General offers no build actions; a workstream has Plan, Review, Extract tickets and the + menu',
    { tag: ['@smoke'], annotation: caseId('CHAT-GENERAL-NO-BUILD-ACTIONS-001') },
    async ({ chat }) => {
      // General's blank screen reads "Ask anything" over one line and offers no build actions —
      // no "+", no Plan or Review; a workstream's blank screen reads "What should the agents
      // do?", has Plan and Review, Extract tickets beside Send, and its "+" holds Ask the consul.
      const pg = chat.page
      await chat.newChat()
      await expect(
        chat.transcript.getByText(
          "Answered from your code, whatever you've connected, and files you upload. " +
            'Building happens in a workstream.',
        ),
      ).toBeVisible()
      for (const name of [
        'More composer actions', 'Extract tickets from this conversation',
        'Plan', 'Review', 'Plan mode', 'Review mode',
      ])
        await expect(pg.getByRole('button', { name, exact: true })).toHaveCount(0)
      await expect(chat.transcript.getByText(/agents/i)).toHaveCount(0)

      await chat.newWorkstream(chat.unique('room'))
      await expect(
        chat.transcript.getByText('What should the agents do?', { exact: true }),
      ).toBeVisible()
      for (const name of ['Plan mode', 'Review mode'])
        await expect(chat.transcript.getByRole('button', { name })).toBeVisible()
      for (const name of ['Plan', 'Review'])
        await expect(pg.getByRole('button', { name, exact: true })).toBeVisible()
      await expect(
        pg.getByRole('button', { name: 'Extract tickets from this conversation', exact: true }),
      ).toBeVisible()
      await pg.getByRole('button', { name: 'More composer actions' }).click()
      const menu = pg.getByRole('menu', { name: 'More composer actions' })
      await expect(menu.getByRole('menuitem').filter({ hasText: 'Ask the consul' })).toBeVisible()
      await expect(menu.getByRole('menuitem').filter({ hasText: 'Extract tickets' })).toHaveCount(0)
    },
  )

  test(
    'A Plan reply that is not a plan gets one notice naming its model and no plan card',
    { tag: ['@smoke'], annotation: caseId('CHAT-PLAN-PROSE-NOTICE-001') },
    async ({ chat }) => {
      // A Plan reply that is not a plan gets one muted notice naming the model it ran on and no
      // "Created plan" card; the ordinary turn after it gets no notice.
      await planThenPlain(chat, chat.unique('prose'))
      await assertOneProseNotice(chat)
      await expect(chat.transcript.getByRole('alert')).toHaveCount(0)
    },
  )

  test(
    'After a reload the Plan reply still carries its notice and the plain reply has none',
    { tag: ['@smoke'], annotation: caseId('CHAT-PLAN-NOTICE-SURVIVES-RELOAD-001') },
    async ({ chat }) => {
      // After a reload the Plan reply still carries its notice, naming the same model, and the
      // plain reply still has none.
      await planThenPlain(chat, chat.unique('keep'))
      await chat.page.reload()
      await expect(chat.transcript.getByText(/^Do not write a plan/)).toBeVisible({
        timeout: 15_000,
      })
      await chat.answers(2)
      await assertOneProseNotice(chat)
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
