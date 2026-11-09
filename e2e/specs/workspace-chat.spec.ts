// AI Chat at the workspace level (no project): answer, title and pin, Stop, a downloadable file,
// and the chat with nothing connected. A workspace chat answers only once a provider is
// connected (see helpers/models.ts). `[[stub:NAME]]` in a question makes the fake model play
// `e2e/model_scripts/NAME.json`.
import fs from 'node:fs'
import { caseId } from './helpers/chat'
import { type Models, NOTHING_CONNECTED, expect, test } from './helpers/models'

const ESSAY = /long essay about tents/

/** A long reply on a workspace chat, stopped, then the chat reopened; returns the question. */
async function stoppedAndReopened(chat: Models, prefix: string) {
  const pg = chat.page
  const question = `write a long essay [[stub:slow_essay]] ${chat.unique(prefix)}`
  await chat.connectMyModel('workspace')
  await chat.workspaceChat()
  await chat.send(question)
  await expect(pg.getByRole('button', { name: 'Stop generation' })).toBeVisible()
  await chat.pressStop()
  await expect(chat.transcript.getByText('Stopped', { exact: true })).toBeVisible()
  await expect(chat.transcript.getByRole('alert')).toHaveCount(0)
  await expect(chat.chatRow(question)).toBeVisible()

  // slow_essay streams for 10 s: past that, an essay the Stop did not end has been saved.
  await pg.waitForTimeout(11_000)
  await pg.reload()
  await expect(chat.chatRow(question)).toBeVisible({ timeout: 15_000 })
  await chat.chatRow(question).click()
  await expect(chat.transcript.getByText(question, { exact: true })).toBeVisible()
  await expect(chat.transcript.getByText(ESSAY)).toHaveCount(0)
  return question
}

test.describe('Workspace chat', () => {
  test(
    'With My model connected a workspace chat preselects it and is answered by that server',
    { tag: ['@smoke'], annotation: caseId('CHAT-WORKSPACE-CHAT-001') },
    async ({ chat }) => {
      // With My model connected, a new workspace chat preselects it ("fake-model from My
      // model"); the question is answered by that server (the turn's line names
      // endpoint/fake-model, the server got the question) and the chat is listed on the left,
      // also after a reload.
      const u = chat.unique('ws')
      const question = `reply with pong [[stub:pong]] ${u}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await expect(chat.trigger('fake-model from My model')).toBeVisible()
      await chat.send(question)
      await chat.answers(1)
      await expect(chat.transcript.getByText('pong', { exact: true })).toBeVisible()
      await expect(chat.transcript.getByRole('alert')).toHaveCount(0)
      await chat.assertOnFake(u)
      await expect(chat.chatRow(question)).toBeVisible()

      await chat.page.reload()
      await expect(chat.chatRow(question)).toBeVisible({ timeout: 15_000 })
      await chat.chatRow(question).click()
      await expect(chat.transcript.getByText('pong', { exact: true })).toBeVisible()
    },
  )

  test(
    'With nothing connected a workspace chat says so and cannot send',
    { tag: ['@smoke'], annotation: caseId('CHAT-NO-PROVIDER-CONNECTED-001') },
    async ({ chat }) => {
      // With nothing connected a workspace chat reads "Nothing is connected yet." with a
      // "Connect an AI provider" button; the model trigger says the same; a typed question
      // cannot be sent and nothing reaches the transcript or the model server.
      const pg = chat.page
      const u = chat.unique('none')
      await chat.workspaceChat()
      const status = pg.getByRole('status').filter({ hasText: NOTHING_CONNECTED })
      await expect(status).toBeVisible()
      await expect(pg.getByText(/No AI chosen for this project/)).toHaveCount(0)
      const box = pg.getByRole('textbox', { name: 'Chat message' })
      await box.fill(`hello ${u}`)
      await expect(pg.getByRole('button', { name: 'Send message' })).toBeDisabled()
      await box.press('Enter')
      await expect(box).toHaveValue(`hello ${u}`)
      await expect(chat.transcript.getByText(`hello ${u}`)).toHaveCount(0)
      await expect(chat.chatRow(`hello ${u}`)).toHaveCount(0)
      expect(await chat.askedFake(u)).toEqual([])
    },
  )

  test(
    'On a workspace chat an emoji title and a pin show at once under Pinned; unpinned it goes back',
    { tag: ['@smoke'], annotation: caseId('CHAT-LANDING-SYNC-TITLE-PIN-001') },
    async ({ chat }) => {
      // On a workspace chat an emoji title and a pin show in the list at once — under "Pinned"
      // — with no "not synced" or "over 1 MB" notice, also after a reload; unpinned, it goes
      // back under "Chats".
      const pg = chat.page
      const u = chat.unique('sync')
      const question = `say ok [[stub:pong]] ${u}`
      const title = `Trip 🚀 ${u}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await chat.send(question)
      await chat.answers(1)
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
    },
  )

  test(
    'Stop generation ends a workspace chat reply at once and no essay is saved',
    { tag: ['@smoke'], annotation: caseId('CHAT-STOP-MID-ANSWER-001') },
    async ({ chat }) => {
      // "Stop generation" on a workspace chat's long reply ends it at once: "Send message" is
      // back, the turn reads "Stopped", no error shows, and the chat stays listed; reopened, it
      // holds the question and no essay was saved behind it.
      await stoppedAndReopened(chat, 'stop')
    },
  )

  test(
    'Reopened, a stopped workspace chat still reads Stopped',
    { tag: ['@regression'], annotation: caseId('CHAT-STOP-MID-ANSWER-BUG-001') },
    async ({ chat }) => {
      // Reopened, a stopped workspace chat still reads "Stopped" under the question, as it did
      // when Stop was pressed -- never the bare question, as if never answered.
      await stoppedAndReopened(chat, 'kept')
      await expect(
        chat.transcript.getByText('Stopped', { exact: true }),
        'reopened, a stopped workspace chat shows its question with no "Stopped" — the stop ' +
          'was not kept',
      ).toBeVisible()
    },
  )

  test(
    'An answer that writes a PDF offers a download that still shows after coming back',
    { tag: ['@regression'], annotation: caseId('CHAT-PDF-DOWNLOAD-001') },
    async ({ chat }) => {
      // An answer that writes a PDF offers "Download as PDF pdf-… · <size>" under it; the click
      // downloads a non-empty pdf-….pdf, and the link is still there after coming back. This
      // boot's backend gets no PLAYWRIGHT_BROWSERS_PATH (the desktop app passes one), so it
      // stores HTML instead: the download is checked, the PDF part then skips.
      const pg = chat.page
      const u = chat.unique('pdf')
      const question = `make me a one-page PDF packing list [[stub:packing_pdf]] ${u}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await chat.send(question)
      await chat.answers(1)
      const link = chat.transcript.getByRole('link', {
        name: /^Download as (PDF|HTML) pdf-packing .* · \d+ (B|KB|MB)$/,
      })
      await expect(link).toBeVisible()
      const [download] = await Promise.all([pg.waitForEvent('download'), link.click()])
      expect(download.suggestedFilename().startsWith('pdf-packing.')).toBe(true)
      const body = fs.readFileSync(await download.path())
      expect(body.length, 'the downloaded file is empty').toBeGreaterThan(0)

      await pg.getByRole('button', { name: 'New chat' }).click()
      await chat.chatRow(question).click()
      await expect(link).toBeVisible({ timeout: 15_000 })
      test.skip(
        (await link.innerText()).startsWith('Download as HTML'),
        'no browser to render PDFs in this boot: the answer stored HTML',
      )
      expect(download.suggestedFilename()).toBe('pdf-packing.pdf')
      expect(body.subarray(0, 4).toString(), 'the download is not a PDF').toBe('%PDF')
    },
  )
})
