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
      // also after a reload. Its row offers Rename and no share: a personal workspace is one
      // person's.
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
      await expect(chat.chatRow(question).getByRole('button', { name: 'Rename conversation' })).toBeVisible()
      await expect(chat.page.getByRole('button', { name: /Share conversation/ })).toHaveCount(0)
      await expect(chat.transcript.getByText('pong', { exact: true })).toBeVisible()
    },
  )

  test(
    "Opened from a project, the workspace chat lists only the workspace's chats, even when the project's list answers late",
    { tag: ['@smoke'] },
    async ({ chat }) => {
      // A project's chat list that lands after the person moved on to the workspace chat must
      // not replace the workspace's list, nor stop the workspace's latest chat from opening.
      // The project's chats are the seeded "Pinned plan" and "Older idea".
      const pg = chat.page
      const workspace = `reply with pong [[stub:pong]] ${chat.unique('late')}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await chat.send(workspace)
      await chat.answers(1)

      await pg.route(/\/api\/devtools\/conversations\//, async (route) => {
        await new Promise((r) => setTimeout(r, 1_500))
        await route.continue()
      })
      await chat.goto('/devtools?tab=chat')
      const late = pg.waitForResponse((r) =>
        /\/api\/devtools\/conversations\/(\?|$)/.test(r.url()),
      )
      await chat.rail('Workspace').click()
      await pg
        .getByRole('navigation', { name: 'Workspace' })
        .getByRole('button', { name: 'AI Chat' })
        .click()
      await late
      const side = pg.getByLabel('Chats in this workspace')
      await expect(chat.chatRow(workspace)).toHaveAttribute('aria-current', 'page')
      await expect(chat.transcript.getByText(workspace, { exact: true })).toBeVisible()
      for (const project of ['Pinned plan', 'Older idea'])
        await expect(side.getByText(project, { exact: true })).toHaveCount(0)
    },
  )

  test(
    "Leaving a project as its chat list lands, the workspace chat opens the workspace's latest chat",
    { tag: ['@smoke'] },
    async ({ chat }) => {
      // A person who leaves the project in the very moment its chat list arrives must not find
      // the project's latest chat open in the workspace chat. Workspace is pressed from inside
      // the page, as the next thing it handles after the list: a press sent from here cannot
      // be timed to land before the page renders again.
      const pg = chat.page
      const workspace = `reply with pong [[stub:pong]] ${chat.unique('tick')}`
      await chat.connectMyModel('workspace')
      await chat.workspaceChat()
      await chat.send(workspace)
      await chat.answers(1)

      await pg.addInitScript(() => {
        const send = XMLHttpRequest.prototype.send
        let pressed = false
        XMLHttpRequest.prototype.send = function (...args) {
          this.addEventListener('loadend', () => {
            if (pressed || !/\/api\/devtools\/conversations\/\?project_id=/.test(this.responseURL))
              return
            pressed = true
            const rail = document.querySelector('nav[aria-label="Project"]')
            const buttons = [...(rail?.querySelectorAll('button') ?? [])]
            buttons.find((b) => b.textContent?.trim() === 'Workspace')?.click()
          })
          return send.apply(this, args as [])
        }
      })
      await chat.goto('/devtools?tab=chat')
      await pg
        .getByRole('navigation', { name: 'Workspace' })
        .getByRole('button', { name: 'AI Chat' })
        .click()
      await expect(chat.chatRow(workspace)).toHaveAttribute('aria-current', 'page')
      await expect(chat.transcript.getByText(workspace, { exact: true })).toBeVisible()
    },
  )

  test(
    'With nothing connected a workspace chat opens on its start page and cannot send',
    { tag: ['@smoke'], annotation: caseId('CHAT-NO-PROVIDER-CONNECTED-001') },
    async ({ chat }) => {
      // With nothing connected a workspace chat reads "Connect an AI to start chatting", says the
      // workspace is local, and offers one "Connect an AI provider"; "Add a project" opens the
      // project list with its create window up; a typed question cannot be sent and nothing
      // reaches the transcript or the model server.
      const pg = chat.page
      const u = chat.unique('none')
      await chat.workspaceChat()
      await expect(pg.getByRole('heading', { level: 1, name: NOTHING_CONNECTED })).toBeVisible()
      await expect(chat.transcript.getByText(/This is a local workspace/)).toBeVisible()
      await expect(
        pg.getByRole('button', { name: 'Connect an AI provider', exact: true }),
      ).toHaveCount(1)
      await expect(pg.getByRole('button', { name: 'Runs on this computer' })).toBeVisible()
      // The composer's own "connect" strip gives way to the start page.
      await expect(
        pg.getByRole('status').filter({ hasText: /Nothing is connected|No AI chosen/ }),
      ).toHaveCount(0)
      const box = pg.getByRole('textbox', { name: 'Chat message' })
      await box.fill(`hello ${u}`)
      await expect(pg.getByRole('button', { name: 'Send message' })).toBeDisabled()
      await box.press('Enter')
      await expect(box).toHaveValue(`hello ${u}`)
      await expect(chat.transcript.getByText(`hello ${u}`)).toHaveCount(0)
      await expect(chat.chatRow(`hello ${u}`)).toHaveCount(0)
      expect(await chat.askedFake(u)).toEqual([])

      await chat.transcript.getByRole('button', { name: 'Add a project' }).click()
      const create = pg.getByRole('dialog', { name: 'Create New Project' })
      await expect(create).toBeVisible()
      await pg.reload()
      await expect(pg.getByRole('heading', { level: 2, name: 'Projects' })).toBeVisible()
      await expect(create).toHaveCount(0)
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
