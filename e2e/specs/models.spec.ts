// Models: connect the lane's model server as this project's "My model".
import { caseId, esc } from './helpers/chat'
import { TEST_SERVER_MS, VERDICT, expect, test } from './helpers/models'

test.describe('Models', () => {
  test.beforeEach(({ chat }) => {
    // Disconnect the project's My model again: with two logins the agent form preselects none,
    // so a connected server would change what the other specs see.
    chat.defer(() => chat.disconnectMyModel('project'))
  })

  test(
    'Connecting the lane model server as the project My model tests, saves and lists it',
    { tag: ['@p0', '@smoke'], annotation: caseId('MODELS-MY-MODEL-PROJECT-002') },
    async ({ chat }) => {
      // Project settings → AI → My model → Connect: Test server on the lane's model server reads
      // "Ready." and "Tested <model> — the first model your server lists."; after Connect the
      // dialog closes and the "This project only" line reads "<server> · N models · M pass"
      // with Change and Disconnect; "Show My model models" lists each model with its result.
      const pg = chat.page
      const model = chat.app.model
      await chat.goto('/devtools?tab=settings&section=providers')
      await pg
        .getByRole('region', { name: 'My model' })
        .getByRole('button', { name: 'Connect' })
        .click()
      const dialog = pg.getByRole('dialog', { name: 'Connect My model' })
      await dialog.getByRole('textbox', { name: 'Server URL' }).fill(model.url)
      await dialog.getByRole('textbox', { name: 'API key' }).fill(model.key)
      await dialog.getByRole('button', { name: 'Test server' }).click()

      const verdict = dialog.getByText(VERDICT)
      await expect(verdict).toBeVisible({ timeout: TEST_SERVER_MS })
      const calls = chat.fx.fakeModel.calls(chat.started)
      expect(
        calls.some((c) => c.path.endsWith('/messages') || c.path.endsWith('/chat/completions')),
        `Test server never asked the lane model for an answer; it got ${JSON.stringify(calls.map((c) => c.path))}`,
      ).toBe(true)
      await expect(
        dialog.getByText(/^Tested .+ — the first model your server lists\./),
      ).toBeVisible()
      if ((await verdict.innerText()).startsWith('Not ready')) {
        const failed = await dialog.getByRole('alert').innerText()
        throw new Error(`Test server refused the lane model (${calls.length} requests): ${failed}`)
      }

      const connect = dialog.getByRole('button', { name: 'Connect' })
      await expect(connect).toBeEnabled()
      await connect.click()
      await expect(dialog).toHaveCount(0, { timeout: 30_000 })
      const mine = pg.getByRole('region', { name: 'My model' })
      const host = esc(model.url.split('://')[1].split('/')[0])
      await expect(
        mine.getByText(new RegExp(`${host}.* · \\d+ models? · [1-9]\\d* pass`)),
      ).toBeVisible()
      await expect(mine.getByRole('button', { name: 'Change' })).toBeVisible()
      await expect(mine.getByRole('button', { name: 'Disconnect' })).toBeVisible()

      await pg.getByRole('button', { name: 'Show My model models' }).click()
      await expect(
        pg.getByText('Only models that pass can be picked in AI Chat, agents and workflows.'),
      ).toBeVisible()
      await expect(mine.getByText(model.name, { exact: true }).first()).toBeVisible()
    },
  )
})
