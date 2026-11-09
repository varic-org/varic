import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { basename, dirname, join, resolve } from 'node:path'

/** `init`: a working starter folder for any web app. Never overwrites a file. */

export class InitError extends Error {}

const ADAPTER = `import type { Adapter } from 'e2e-engine'

/** Optional hooks the engine calls. Delete what you do not need. */
const adapter: Adapter = {
  // async newContext(browser, app) {
  //   return browser.newContext({ baseURL: app.baseURL })   // e.g. sign in from app.state
  // },
  // url(app, path) {
  //   return app.baseURL + path
  // },
}

export default adapter
`

const SMOKE = `import { test, expect } from 'e2e-engine'

test('the home page loads with a title or a heading', {
  tag: ['@p0', '@smoke'],
  annotation: { type: 'case', description: 'SMOKE-001' },
}, async ({ page, goto }) => {
  await goto('/')
  if ((await page.title()).trim()) await expect(page).toHaveTitle(/\\S/)
  else await expect(page.getByRole('heading').first()).toBeVisible()
})
`

const CASES = 'id,title,priority,status\nSMOKE-001,The home page loads with a title or a heading,P0,ready\n'
const EXAMPLE_SCRIPT = { text: 'pong', delay_s: 0, chunks: 3 }
const GITIGNORE = '.out/\ndrafts/\n'

const readme = (name: string, rel: string) => `# ${name} end-to-end tests

Playwright Test specs on \`e2e-engine\` (see its README for the whole contract).

    npx playwright test -c ${rel}/playwright.config.ts                 # every fake-lane spec
    npx playwright test -c ${rel}/playwright.config.ts --grep @p0      # just the p0 ones

- \`playwright.config.ts\` — how to boot the app and where everything lives.
- \`specs/*.spec.ts\` — the tests; select by role and accessible name.
- \`cases/*.csv\` — the written cases (\`id,title,priority\`); the summary lists ones with no test.
- \`model_scripts/*.json\` — fake-model answers a test plays with \`[[stub:NAME]]\`.
- \`adapter.ts\` — optional hooks (sign-in, URLs).
- Set \`ai.command\` (any CLI that reads a prompt on stdin) for \`write-cases\` and \`triage\`.
`

export interface InitOptions {
  dir: string
  url?: string
  boot?: string[]
  ready?: string
}

export function configText(name: string, o: InitOptions): string {
  const boot: Record<string, unknown> = o.url ? { url: o.url, timeoutS: 120 } : { ready: o.ready, timeoutS: 300 }
  if (o.boot?.length) boot.command = o.boot
  const opts = {
    name,
    boot,
    adapter: './adapter.ts',
    cases: './cases/*.csv',
    fakeModel: { scripts: './model_scripts' },
    lanes: { real: { requires: ['E2E_REAL_BASE_URL', 'E2E_REAL_API_KEY', 'E2E_REAL_MODEL'] } },
    ai: { command: [] },
  }
  return `import { defineE2EConfig } from 'e2e-engine'\n\nexport default defineE2EConfig(${JSON.stringify(opts, null, 2)})\n`
}

/** Write the starter under `dir` (relative to `root`). Returns the written paths. */
export function init(o: InitOptions, root = process.cwd()): string[] {
  if (!o.url && !(o.boot?.length && o.ready)) throw new InitError('give --url, or --boot with --ready')
  if (o.ready && !o.url && !o.ready.includes('(?<baseURL>')) {
    throw new InitError('--ready needs a (?<baseURL>…) group, or also give --url')
  }
  const base = resolve(root, o.dir)
  const name = basename(resolve(root))
  const files: Record<string, string> = {
    'playwright.config.ts': configText(name, o),
    'adapter.ts': ADAPTER,
    'specs/smoke.spec.ts': SMOKE,
    'cases/cases.csv': CASES,
    'model_scripts/example.json': JSON.stringify(EXAMPLE_SCRIPT, null, 2) + '\n',
    '.gitignore': GITIGNORE,
    'README.md': readme(name, o.dir),
  }
  const clash = Object.keys(files).filter((p) => existsSync(join(base, p)))
  if (clash.length) throw new InitError(`refusing to overwrite in ${base}: ${clash.join(', ')}`)
  return Object.entries(files).map(([p, text]) => {
    const target = join(base, p)
    mkdirSync(dirname(target), { recursive: true })
    writeFileSync(target, text)
    return target
  })
}
