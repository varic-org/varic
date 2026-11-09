import { existsSync, mkdtempSync, readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { init, InitError } from '../init.ts'

describe('init', () => {
  it('writes a starter project', () => {
    const root = mkdtempSync(join(tmpdir(), 'e2e-init-'))
    const written = init({ dir: 'e2e', url: 'http://127.0.0.1:3000' }, root)
    expect(written).toHaveLength(7)
    expect(readFileSync(join(root, 'e2e/playwright.config.ts'), 'utf8')).toContain('"url": "http://127.0.0.1:3000"')
    expect(existsSync(join(root, 'e2e/specs/smoke.spec.ts'))).toBe(true)
  })

  it('refuses to overwrite, and writes nothing', () => {
    const root = mkdtempSync(join(tmpdir(), 'e2e-init-'))
    mkdirSync(join(root, 'e2e/cases'), { recursive: true })
    writeFileSync(join(root, 'e2e/cases/cases.csv'), 'mine')
    expect(() => init({ dir: 'e2e', url: 'http://x' }, root)).toThrow(/refusing to overwrite.*cases\/cases.csv/)
    expect(readFileSync(join(root, 'e2e/cases/cases.csv'), 'utf8')).toBe('mine')
    expect(existsSync(join(root, 'e2e/playwright.config.ts'))).toBe(false)
  })

  it('needs a url, or a boot with a ready line that names baseURL', () => {
    expect(() => init({ dir: 'e2e' }, '/tmp')).toThrow(InitError)
    expect(() => init({ dir: 'e2e', boot: ['npm', 'start'], ready: 'READY' }, '/tmp')).toThrow(/baseURL/)
  })
})
