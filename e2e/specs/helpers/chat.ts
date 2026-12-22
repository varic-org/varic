// Helpers shared by the chat specs. Answers come from the stub `claude`: a project chat reads
// README.md and says `STUB ANSWER. README starts: seed`; `STUB-SLOW` in the question holds the
// answer until the test makes `<stub_dir>/release`. Each stub turn writes `<stub_dir>/<pid>.json`
// holding the prompt it was given.
import fs from 'node:fs'
import path from 'node:path'
import type { Page } from '@playwright/test'
import { type ApiResponse, type App, type FakeModelHandle, test as base, expect } from 'e2e-engine'

export { expect }

export const ANSWER = 'STUB ANSWER. README starts: seed'
export const TOKENS = /^in \d+ · out \d+ · /
export const PROSE_NOTICE = 'This reply didn’t come back in the shape Plan mode needs'
export const ANSWER_S = 60_000

export const caseId = (id: string) => ({ type: 'case', description: id })

export const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')

export interface Fx {
  page: Page
  goto: (path: string) => Promise<unknown>
  api: (method: string, path: string, body?: unknown) => Promise<ApiResponse>
  app: App
  fakeModel: FakeModelHandle
  unique: (prefix: string) => string
}

function alive(pid: number) {
  try {
    process.kill(pid, 0)
  } catch (e) {
    return (e as NodeJS.ErrnoException).code !== 'ESRCH'
  }
  return true
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export class Chat {
  readonly started = Date.now()
  private cleanups: Array<() => unknown> = []

  constructor(readonly fx: Fx) {}

  get page() {
    return this.fx.page
  }
  get app() {
    return this.fx.app
  }
  unique(prefix: string) {
    return this.fx.unique(prefix)
  }
  goto(p: string) {
    return this.fx.goto(p)
  }

  /** Runs after the test, last added first, also when the test failed. */
  defer(fn: () => unknown) {
    this.cleanups.push(fn)
  }

  async runCleanups() {
    const errors: unknown[] = []
    for (const fn of this.cleanups.reverse()) {
      try {
        await fn()
      } catch (e) {
        errors.push(e)
      }
    }
    if (errors.length) throw errors[0]
  }

  get transcript() {
    return this.page.getByRole('log', { name: 'Conversation transcript', exact: true })
  }

  rail(name: string) {
    return this.page.getByRole('navigation', { name: 'Project' }).getByRole('button', { name })
  }

  /** AI Chat → New chat: the blank General chat of the booted project. */
  async newChat() {
    await this.goto('/devtools?tab=chat')
    const blank = this.transcript.getByText('Ask anything', { exact: true })
    // The page reopens the last chat a moment after it loads; on a loaded box that can land
    // after New chat and replace the blank one. Press again until the blank chat holds.
    for (let i = 0; i < 4; i++) {
      await this.page.getByRole('button', { name: 'New chat' }).click()
      try {
        await expect(blank).toBeVisible({ timeout: 5_000 })
        await this.page.waitForTimeout(500)
        if (await blank.isVisible()) return
      } catch {
        // pressed too early: press again
      }
    }
    await expect(blank).toBeVisible()
  }

  async send(text: string) {
    await this.page.getByRole('textbox', { name: 'Chat message' }).fill(text)
    await this.page.getByRole('button', { name: 'Send message' }).click()
    await expect(this.transcript.getByText(text, { exact: true })).toBeVisible()
  }

  /** Waits until `n` turns have finished (each ends in its `in N · out N · model` line). */
  async answers(n = 1) {
    const line = this.transcript.getByText(TOKENS)
    await expect(line).toHaveCount(n, { timeout: ANSWER_S })
    return line
  }

  /** A chat in the left list, by the start of its title. */
  chatRow(title: string) {
    return this.page.getByRole('button', { name: new RegExp('^' + esc(title) + ' ') })
  }

  /** "Pinned" or "Chats": the list heading the chat sits under; null while not listed.
   * A list with nothing pinned has no "Pinned" heading. */
  async sectionNow(title: string) {
    const texts = (await this.page.getByRole('paragraph').allTextContents()).map((t) => t.trim())
    const at = texts.indexOf(title)
    if (at < 0) return null
    const chats = texts.includes('Chats') ? texts.indexOf('Chats') : texts.length
    const pinned = texts.indexOf('Pinned')
    return pinned >= 0 && pinned < at && at < chats ? 'Pinned' : 'Chats'
  }

  /** Waits (≤10 s) until the chat `title` is listed under `want`. */
  async expectSection(title: string, want: string) {
    let now: string | null = null
    for (let i = 0; i < 50; i++) {
      now = await this.sectionNow(title)
      if (now === want) return
      await this.page.waitForTimeout(200)
    }
    throw new Error(`chat ${JSON.stringify(title)} is under ${now}, not ${want}`)
  }

  /** A workstream built from tickets, open on its Chat tab. The app's own dialog makes one built
   * by chatting, so this one is made through the API and opened by its address. */
  async newWorkstream(name: string) {
    const pg = this.page
    const csrf = (await pg.context().cookies()).find((c) => c.name === 'csrftoken')!.value
    const made = await pg.context().request.post(
      `${this.app.baseURL}/api/devtools/streams/?project_id=${this.app.state.project_id}`,
      { data: { name }, headers: { 'X-CSRFToken': csrf, Referer: this.app.baseURL } },
    )
    expect(made.ok(), `new workstream: ${made.status()} ${await made.text()}`).toBe(true)
    await this.goto(`/devtools?stream=${(await made.json()).id}`)
    await expect(pg.getByRole('button', { name: 'Switch workstream' })).toContainText(name)
    await expect(pg.getByRole('tab', { name: 'Chat' })).toHaveAttribute('aria-selected', 'true')
  }

  /** The open chat's row shows its actions; hover alone is lost when the list re-renders. */
  async rowAction(title: string, action: string) {
    const row = this.chatRow(title)
    await row.click()
    await row.hover()
    await row.getByRole('button', { name: action }).click()
  }

  async rename(title: string, newTitle: string) {
    await this.rowAction(title, 'Rename conversation')
    const box = this.page.getByRole('textbox', { name: title, exact: true })
    await box.fill(newTitle)
    await box.press('Enter')
    await expect(this.chatRow(newTitle)).toBeVisible()
  }

  private stubFiles() {
    const dir = this.app.state.stub_dir as string
    return fs
      .readdirSync(dir)
      .filter((f) => f.endsWith('.json'))
      .map((f) => ({
        pid: Number(path.basename(f, '.json')),
        prompt: (JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')).prompt ?? '') as string,
      }))
  }

  /** The prompts of the stub turns whose prompt holds `marker`; with `n`, waits (≤60 s)
   * until there are that many. */
  async stubPrompts(marker: string, n?: number) {
    let out: string[] = []
    for (let i = 0; i < 300; i++) {
      out = this.stubFiles()
        .map((f) => f.prompt)
        .filter((p) => p.includes(marker))
      if (n === undefined || out.length >= n) return out
      await this.page.waitForTimeout(200)
    }
    return out
  }

  /** A turn the stub holds until `release` exists. Afterwards every held turn is let go —
   * a Stop does not always end the stub's process, and a held one slows the next tests. */
  slowTurn(prefix: string) {
    const gate = path.join(this.app.state.stub_dir as string, 'release')
    fs.rmSync(gate, { force: true })
    this.defer(() => fs.rmSync(gate, { force: true }))
    this.defer(() => sleep(1_000))
    this.defer(() => fs.writeFileSync(gate, ''))
    return { gate, question: `Write a long essay. STUB-SLOW ${this.unique(prefix)}` }
  }

  release(gate: string) {
    fs.writeFileSync(gate, '')
  }

  /** Waits (≤15 s) until every stub process whose prompt holds `marker` has exited, plus a
   * second for the backend to store what it said. */
  async waitStubExit(marker: string) {
    const pids = this.stubFiles()
      .filter((f) => f.prompt.includes(marker))
      .map((f) => f.pid)
    for (let i = 0; i < 75; i++) {
      if (!pids.some(alive)) break
      await this.page.waitForTimeout(200)
    }
    await this.page.waitForTimeout(1_000)
  }

  /** Stop generation until the composer offers Send again. A Stop in a reply's first
   * ~0.5 s is lost (the stop-right-after-send test covers that bug) and nothing on screen says
   * when that window ends, so a lost press is pressed again. */
  async pressStop() {
    const stop = this.page.getByRole('button', { name: 'Stop generation' })
    const send = this.page.getByRole('button', { name: 'Send message' })
    // One press: Stop works the moment it shows (an early press used to be dropped).
    await stop.click()
    await expect(send).toBeVisible({ timeout: 10_000 })
    await expect(this.transcript.getByText(/stopped/i)).not.toHaveCount(0)
  }

  /** The fake model's chat requests (since the test began) whose messages hold `marker`. */
  async askedFake(marker: string) {
    const calls = this.fx.fakeModel.calls(this.started)
    return calls.filter(
      (c) =>
        (c.path.endsWith('/messages') || c.path.endsWith('/chat/completions')) &&
        JSON.stringify(c.body?.messages ?? null).includes(marker),
    )
  }
}

export function helperTest<T extends Chat>(Cls: new (fx: Fx) => T) {
  return base.extend<{ chat: T }>({
    chat: async ({ page, goto, api, app, fakeModel, unique }, use) => {
      const c = new Cls({ page, goto, api, app, fakeModel, unique })
      try {
        await use(c)
      } finally {
        await c.runCleanups()
      }
    },
  })
}

export const test = helperTest(Chat)
