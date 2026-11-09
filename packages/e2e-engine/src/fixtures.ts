import { randomBytes } from 'node:crypto'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, resolve } from 'node:path'
import { test as base, expect, type Browser, type BrowserContext, type Page } from '@playwright/test'
import { Boot, BootError, waitUrl } from './boot.ts'
import { laneModel, type E2EUse, type Lane } from './config.ts'
import { FakeModel, type Call } from './fakeModel.ts'

export interface App {
  baseURL: string
  state: Record<string, any>
  lane: Lane
  model: { url: string; key: string; name: string }
  out: string
  workerIndex: number
}

export interface Adapter {
  newContext?(browser: Browser, app: App): Promise<BrowserContext>
  url?(app: App, path: string): string
  beforeEach?(page: Page, app: App): Promise<void> | void
  afterEach?(page: Page, app: App): Promise<void> | void
}

export interface FakeModelHandle {
  url: string
  calls(sinceMs?: number): Call[]
}

export interface ApiResponse {
  status: number
  ok: boolean
  json: any
  text: string
}

interface WorkerFixtures {
  _booted: { app: App; boot?: Boot }
  e2e: E2EUse
  e2eRoot: string
  adapter: Adapter
  fakeModel: FakeModelHandle
  app: App
}

interface TestFixtures {
  _alive: void
  goto(path: string): Promise<void>
  api(method: string, path: string, body?: unknown): Promise<ApiResponse>
  unique(prefix: string): string
  newContext(): Promise<BrowserContext>
}

/** The boot's env: this run's lane, without the event sink's or the AI helpers' settings (the app under test never sees the AI key). */
export function bootEnv(lane: Lane, model: App['model'], worker: number, out: string, env = process.env): NodeJS.ProcessEnv {
  const base = Object.fromEntries(Object.entries(env).filter(([k]) => !k.startsWith('E2E_EVENTS_') && !k.startsWith('E2E_AI_')))
  return {
    ...base,
    E2E_LANE: lane,
    E2E_MODEL_URL: model.url,
    E2E_MODEL_KEY: model.key,
    E2E_MODEL_NAME: model.name,
    E2E_WORKER: String(worker),
    E2E_OUT: out,
  }
}

const rel = (root: string, p: string) => (isAbsolute(p) ? p : resolve(root, p))

async function newContext(adapter: Adapter, browser: Browser, app: App): Promise<BrowserContext> {
  return adapter.newContext ? adapter.newContext(browser, app) : browser.newContext({ baseURL: app.baseURL })
}

export const test = base.extend<TestFixtures, WorkerFixtures>({
  e2e: [undefined as unknown as E2EUse, { option: true, scope: 'worker' }],

  e2eRoot: [
    async ({}, use, info) => {
      await use(info.config.configFile ? dirname(info.config.configFile) : process.cwd())
    },
    { scope: 'worker' },
  ],

  adapter: [
    async ({ e2e, e2eRoot }, use) => {
      // require, not import(): Playwright's TS transform hooks require in a CommonJS project
      const mod = e2e?.adapter ? require(rel(e2eRoot, e2e.adapter)) : {}
      await use((mod.default ?? mod) as Adapter)
    },
    { scope: 'worker' },
  ],

  fakeModel: [
    async ({ e2e, e2eRoot }, use, info) => {
      const fm = e2e?.fakeModel ?? {}
      const out = rel(e2eRoot, e2e?.out ?? '.out')
      const model = await new FakeModel({
        scripts: fm.scripts && rel(e2eRoot, fm.scripts),
        rules: fm.rules && rel(e2eRoot, fm.rules),
        responder: fm.responder,
        cwd: e2eRoot,
        log: join(out, `fake_model-worker-${info.workerIndex}.jsonl`),
      }).start()
      await use({ url: model.url, calls: (since) => model.calls(since) })
      await model.stop()
    },
    { scope: 'worker' },
  ],

  _booted: [
    async ({ e2e, e2eRoot, fakeModel }, use, info) => {
      if (!e2e) throw new Error('no e2e options: build the config with defineE2EConfig')
      const lane = e2e.lane
      const model = laneModel(lane, fakeModel.url)
      const runOut = rel(e2eRoot, e2e.out)
      const out = join(runOut, `worker-${info.workerIndex}`)
      const b = e2e.boot ?? {}
      const timeoutS = b.timeoutS ?? 120
      let boot: Boot | undefined
      let found: Record<string, string> = {}
      try {
        const earlier = join(runOut, 'boot-error.txt')
        if (existsSync(earlier)) throw new BootError(`an earlier worker could not boot the app:\n${readFileSync(earlier, 'utf8')}`)
        try {
          if (b.command?.length) {
            boot = new Boot(b.command, bootEnv(lane, model, info.workerIndex, out), out, e2eRoot)
            if (b.ready) found = await boot.ready(b.ready, timeoutS)
          }
          if (b.url && !b.ready) await (boot ? boot.waitUrl(b.url, timeoutS) : waitUrl(b.url, timeoutS))
        } catch (e) {
          if (e instanceof BootError && !existsSync(earlier)) writeFileSync(earlier, e.message)
          throw e
        }
        const baseURL = found.baseURL ?? b.url
        if (!baseURL) throw new BootError('boot gave no baseURL: set boot.url or a (?<baseURL>…) group in boot.ready')
        const state = found.state ? JSON.parse(readFileSync(rel(e2eRoot, found.state), 'utf8')) : {}
        const app = { baseURL: baseURL.replace(/\/+$/, ''), state, lane, model, out, workerIndex: info.workerIndex }
        await use({ app, boot })
      } finally {
        await boot?.stop(b.stopGraceS ?? 10)
      }
    },
    { scope: 'worker', timeout: 0 },
  ],

  app: [async ({ _booted }, use) => use(_booted.app), { scope: 'worker' }],

  _alive: [
    async ({ _booted }, use) => {
      _booted.boot?.assertAlive()
      await use()
    },
    { auto: true },
  ],

  context: async ({ browser, adapter, app }, use) => {
    const ctx = await newContext(adapter, browser, app)
    await use(ctx)
    await ctx.close()
  },

  page: async ({ context, adapter, app }, use) => {
    const page = await context.newPage()
    await adapter.beforeEach?.(page, app)
    await use(page)
    await adapter.afterEach?.(page, app)
  },

  goto: async ({ page, adapter, app }, use) => {
    await use(async (path) => {
      await page.goto(adapter.url ? adapter.url(app, path) : app.baseURL + path)
    })
  },

  api: async ({ page, app }, use) => {
    await use(async (method, path, body) => {
      const res = await page.request.fetch(app.baseURL + path, { method, data: body })
      const text = await res.text()
      let json: any = null
      try {
        json = JSON.parse(text)
      } catch {
        // not JSON: the caller reads `text`
      }
      return { status: res.status(), ok: res.ok(), json, text }
    })
  },

  unique: async ({}, use) => {
    await use((prefix) => `${prefix}-${randomBytes(4).toString('hex')}`)
  },

  newContext: async ({ browser, adapter, app }, use) => {
    const made: BrowserContext[] = []
    await use(async () => {
      const ctx = await newContext(adapter, browser, app)
      made.push(ctx)
      return ctx
    })
    for (const c of made) await c.close()
  },
})

export { expect }
