import { describe, expect, it } from 'vitest'
import { expectCount, extractFiles, extractVerdict, inventedText, safeSpecName, specProblems } from '../aiGuard.ts'

const GOOD = `import { test, expect } from 'e2e-engine'

test('refund shows', { annotation: { type: 'case', description: 'REFUND-001' } }, async ({ page, goto }) => {
  await goto('/orders/1')
  await expect(page.getByRole('button', { name: 'Refund' })).toBeVisible()
})
`

describe('reading what the model wrote', () => {
  it('takes every ts block that names a file, and nothing else', () => {
    const files = extractFiles('Here:\n```ts file=refund.spec.ts\n' + GOOD + '```\n```ts\nno name\n```\n```typescript file=b.spec.ts\nx\n```')
    expect(files.map((f) => f.name)).toEqual(['refund.spec.ts', 'b.spec.ts'])
    expect(files[0].body).toBe(GOOD)
  })

  it('a spec block without a file name still counts; other unnamed code does not', () => {
    expect(extractFiles('```ts\n' + GOOD + '```\n```ts\nconst x = 1\n```').map((f) => f.name)).toEqual(['spec-1.spec.ts'])
  })

  it('reads a verdict, and an unreadable answer is unsure', () => {
    expect(extractVerdict('VERDICT: stale\nREASON: the PR renamed Box to Worker')).toEqual({ verdict: 'stale', reason: 'the PR renamed Box to Worker' })
    expect(extractVerdict('**VERDICT:** Bug\nREASON: checkout empties the address')).toMatchObject({ verdict: 'bug' })
    expect(extractVerdict('I think it is fine')).toEqual({ verdict: 'unsure', reason: 'the model gave no verdict' })
  })

  it('a spec name is a new ai- file straight in the specs folder', () => {
    expect(safeSpecName('../../etc/Refund Button.spec.ts')).toBe('ai-refund-button.spec.ts')
    expect(safeSpecName('ai-x.spec.ts')).toBe('ai-x.spec.ts')
    expect(safeSpecName('...')).toBeUndefined()
  })
})

describe('the rules a written spec must keep', () => {
  it('a clean spec has no problem', () => {
    expect(specProblems(GOOD)).toEqual([])
    expect(expectCount(GOOD + 'await expect.poll(() => 1).toBe(1)')).toBe(2)
  })

  it.each([
    ['skip', GOOD.replace("test('", "test.skip('"), 'skips'],
    ['sleep', GOOD.replace("await goto('/orders/1')", 'await page.waitForTimeout(500)'), 'sleeps'],
    ['css', GOOD.replace("page.getByRole('button', { name: 'Refund' })", "page.locator('.refund')"), 'CSS'],
    ['catch', GOOD.replace('toBeVisible()', 'toBeVisible().catch(() => {})'), 'catches'],
    ['no case', GOOD.replace("annotation: { type: 'case', description: 'REFUND-001' }", ''), 'names no written case'],
    ['no check', GOOD.replace(/await expect[^\n]*\n/, ''), 'checks nothing'],
    ['wrong import', GOOD.replace("'e2e-engine'", "'@playwright/test'"), 'e2e-engine'],
  ])('refuses a spec that %s', (_, body, why) => {
    expect(specProblems(body).join(' ')).toContain(why)
  })
})

describe('a repair may only follow what the PR changed', () => {
  const diff = "+++ b/Nav.tsx\n-  runner: 'Boxes',\n+  runner: 'Workers',\n"
  it('new expected text the PR added is fine', () => {
    expect(inventedText("name: 'Boxes'", "name: 'Workers'", diff)).toEqual([])
  })
  it('new expected text the PR did not add is invented', () => {
    expect(inventedText("name: 'Boxes'", "name: 'Machines'", diff)).toEqual(['Machines'])
  })
  it('a regex counts too', () => {
    expect(inventedText("name: /^Boxes$/", 'name: /^Fleet$/', diff)).toEqual(['^Fleet$'])
  })
})
