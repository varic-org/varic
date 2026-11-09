import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterAll, describe, expect, it } from 'vitest'
import { cleanError, failureSnapshot, failureText, runSpecs } from '../runSpecs.ts'

// A private copy of the site (inside the package, so `e2e-engine` resolves): the smoke test
// runs the shared site's whole specs folder at the same time.
const SITE = mkdtempSync(join(__dirname, '.site-'))
cpSync(join(__dirname, 'site'), SITE, { recursive: true })
const SPEC = join(SITE, 'specs', 'zz-ai.spec.ts')
const body = (name: string) =>
  `import { test, expect } from 'e2e-engine'\ntest('heading', { annotation: { type: 'case', description: 'SITE-001' } }, async ({ page, goto }) => {\n  await goto('/')\n  await expect(page.getByRole('heading', { name: '${name}' })).toBeVisible({ timeout: 2000 })\n})\n`
const out = () => mkdtempSync(join(tmpdir(), 'e2e-runspecs-'))

afterAll(() => rmSync(SITE, { recursive: true, force: true }))

describe('running one spec file for the AI helpers (a real run)', () => {
  it('a passing spec is ok and only that file runs', () => {
    writeFileSync(SPEC, body('Hello site'))
    const r = runSpecs(join(SITE, 'playwright.config.ts'), [SPEC], out())
    expect(r.ok, r.errors.join('\n')).toBe(true)
    expect(r.tests.map((t) => t.file)).toEqual(['specs/zz-ai.spec.ts'])
  }, 120_000)

  it('a failing spec is not ok and says why', () => {
    writeFileSync(SPEC, body('Goodbye site'))
    const r = runSpecs(join(SITE, 'playwright.config.ts'), [SPEC], out())
    expect(r.ok).toBe(false)
    expect(failureText(r)).toContain('Goodbye site')
  }, 120_000)
})

describe('the page a failure saw', () => {
  it('is the page snapshot section of Playwright error context', () => {
    const dir = out()
    mkdirSync(join(dir, 'artifacts', 't'), { recursive: true })
    writeFileSync(join(dir, 'artifacts', 't', 'error-context.md'), '# Error details\nboom\n# Page snapshot\n- button "Workers"\n')
    const t = { artifacts: ['artifacts/t/trace.zip'] } as any
    expect(failureSnapshot(dir, t)).toBe('# Page snapshot\n- button "Workers"\n')
    expect(failureSnapshot(out(), t)).toBe('(no page snapshot)')
  })
})

describe('a failure as the model reads it', () => {
  it('drops the browser launch log and keeps the call log that says why', () => {
    const err = 'Test timeout of 120000ms exceeded.\nError: locator.click: Test ended.\nBrowser logs:\n\n<launching> /x/chrome --a --b\n<launched> pid=1\n\nCall log:\n  - element is not enabled'
    expect(cleanError(err)).toBe('Test timeout of 120000ms exceeded.\nError: locator.click: Test ended.\nCall log:\n  - element is not enabled')
  })
})
