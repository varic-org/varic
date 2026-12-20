// My model on the project or the workspace, the workspace's AI Chat. A workspace chat has no
// `claude` stub behind it: it answers only once a provider is connected, so tests connect the
// lane's model server as "My model" (Only me · this computer) and disconnect it again in
// cleanup — a connected server changes what other specs' pickers preselect.
import type { Locator } from '@playwright/test'
import { Chat, expect, helperTest } from './chat'

export { expect }

export const TEST_SERVER_MS = 8 * 60_000
export const VERDICT = /^(Not ready|Ready)[.,]/
export const ON_FAKE = /^in \d+ · out \d+ · .*endpoint\/fake-model$/
export const NOTHING_CONNECTED = 'Connect an AI to start chatting'

type Scope = 'project' | 'workspace'

export class Models extends Chat {
  /** The My model card on the project's AI settings, or on the workspace's AI providers. */
  async myModelRegion(scope: Scope) {
    await this.goto('/devtools?tab=settings&section=providers')
    if (scope === 'workspace') {
      await this.page.getByRole('button', { name: 'Change in AI providers ›' }).click()
      await expect(
        this.page.getByRole('heading', { level: 2, name: 'AI providers' }),
      ).toBeVisible()
    }
    return this.page.getByRole('region', { name: 'My model' })
  }

  async endpointPath(scope: Scope) {
    const pid = this.app.state.project_id
    if (scope === 'project') return `/api/devtools/projects/${pid}/endpoint/`
    const ws = (await this.fx.api('GET', `/api/devtools/projects/${pid}/`)).json.workspace_id
    return `/api/devtools/workspaces/${ws}/endpoint/`
  }

  /** Whether a My model server is stored at `scope`, read from the API (the card paints
   * "Not set up" before its stored state loads). */
  async storedServer(scope: Scope): Promise<boolean> {
    const resp = await this.fx.api('GET', await this.endpointPath(scope))
    expect(resp.ok, `${resp.status} ${resp.text}`).toBe(true)
    return resp.json.connected
  }

  /** Disconnect My model at `scope` if a server is stored there; returns the card. */
  async disconnectMyModel(scope: Scope) {
    const mine = await this.myModelRegion(scope)
    await expect(mine).toBeVisible()
    if (!(await this.storedServer(scope))) return mine
    await mine.getByRole('button', { name: 'Disconnect' }).click({ timeout: 15_000 })
    const name = /^Disconnect (your|this project’s) model server\?$/
    await this.page
      .getByRole('dialog', { name })
      .getByRole('button', { name: 'Disconnect', exact: true })
      .click()
    await expect(mine.getByRole('button', { name: 'Connect' })).toBeVisible({ timeout: 15_000 })
    expect(await this.storedServer(scope), `My model still stored at ${scope}`).toBe(false)
    return mine
  }

  /** Fill the open "Connect My model" dialog and run Test server; returns the verdict. */
  async runTestServer(dialog: Locator, opts: { model?: string; url?: string } = {}) {
    await dialog.getByRole('textbox', { name: 'Server URL' }).fill(opts.url ?? this.app.model.url)
    if (opts.model) await dialog.getByRole('textbox', { name: 'Model' }).fill(opts.model)
    await dialog.getByRole('textbox', { name: 'API key' }).fill(this.app.model.key)
    await dialog.getByRole('button', { name: 'Test server' }).click()
    const verdict = dialog.getByText(VERDICT)
    await expect(verdict).toBeVisible({ timeout: TEST_SERVER_MS })
    return verdict
  }

  /** Test server passes, Connect saves it; cleanup disconnects at the same level. */
  async finishConnect(scope: Scope, dialog: Locator) {
    this.defer(() => this.disconnectMyModel(scope))
    const verdict = await this.runTestServer(dialog)
    if ((await verdict.innerText()).startsWith('Not ready')) {
      const why = await dialog.getByRole('alert').innerText()
      throw new Error(`Test server refused the lane model: ${why}`)
    }
    await dialog.getByRole('button', { name: 'Connect', exact: true }).click()
    await expect(dialog).toHaveCount(0, { timeout: 30_000 })
  }

  /** My model's Connect → its dialog. The card re-renders once its stored state loads,
   * which can swallow a click that lands just before. */
  async openConnect(region: Locator) {
    const dialog = this.page.getByRole('dialog', { name: 'Connect My model' })
    for (let i = 0; i < 3; i++) {
      await region.getByRole('button', { name: 'Connect' }).click()
      try {
        await expect(dialog).toBeVisible({ timeout: 10_000 })
        return dialog
      } catch {
        // the click was swallowed: click again
      }
    }
    await expect(dialog).toBeVisible()
    return dialog
  }

  async connectMyModel(scope: Scope) {
    // From a card with nothing stored: another spec's teardown may have left a server.
    await this.finishConnect(scope, await this.openConnect(await this.disconnectMyModel(scope)))
  }

  /** Workspace → AI Chat → New chat: a blank chat that belongs to no project. */
  async workspaceChat() {
    const pg = this.page
    await this.goto('/devtools?tab=chat')
    // The list paints "No conversations yet." before it has loaded, so that notice alone
    // does not mean the list settled: wait for the workspace's list to answer first.
    const listed = pg.waitForResponse(
      (r) =>
        r.request().method() === 'GET' &&
        /\/api\/devtools\/workspaces\/\d+\/conversations\/(\?|$)/.test(r.url()),
    )
    await pg
      .getByRole('navigation', { name: 'Project' })
      .getByRole('button', { name: 'Workspace' })
      .click()
    await pg
      .getByRole('navigation', { name: 'Workspace' })
      .getByRole('button', { name: 'AI Chat' })
      .click()
    await listed
    // The latest chat reopens on its own once the list loads and would replace a New chat
    // pressed before it lands: wait for the list to settle (empty, or a row open) first.
    const side = pg.getByLabel('Chats in this workspace')
    const empty = side.getByText('No conversations yet.')
    let settled = false
    for (let i = 0; i < 75 && !settled; i++) {
      settled =
        (await empty.isVisible()) ||
        (await side
          .getByRole('button')
          .evaluateAll((els) => els.some((e) => e.getAttribute('aria-current') === 'page')))
      if (!settled) await pg.waitForTimeout(200)
    }
    if (!settled)
      throw new Error('the workspace chat list never loaded (no row opened, no empty notice)')
    await pg.getByRole('button', { name: 'New chat' }).click()
    // Nothing connected opens on the start page instead.
    await expect(
      this.transcript.getByText(/^(Ask anything|Connect an AI to start chatting)$/),
    ).toBeVisible()
  }

  trigger(label: string) {
    return this.page.getByRole('button', { name: `Model: ${label}`, exact: true })
  }

  async assertOnFake(marker: string) {
    await expect(this.transcript.getByText(ON_FAKE)).toBeVisible()
    expect(
      (await this.askedFake(marker)).length,
      `the fake model never got a turn holding ${marker}`,
    ).toBeGreaterThan(0)
  }
}

export const test = helperTest(Models)
