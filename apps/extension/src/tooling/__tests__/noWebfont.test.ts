import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

/**
 * NO REMOTE FONT, ANYWHERE IN THE SHIPPED ARTIFACT.
 *
 * The approved mock loads Fraunces and IBM Plex from Google Fonts, so this is the departure
 * most likely to be re-introduced by someone matching the mock more literally. Two reasons it
 * must not be:
 *
 *  - THE OVERLAY. It runs inside the customer's page, under the customer's CSP. A blocked
 *    font is a layout that reflows under the designer mid-pick; an ALLOWED one is a request
 *    to a third party on every page they visit, made by us, in their name.
 *  - THE PANEL. It is our own origin and could legally bundle the files, and does not: two
 *    surfaces on different metrics look like two products, and the extension ships no font
 *    bytes at all.
 *
 * Asserted on the EMITTED BUNDLE rather than the source, exactly like the token boundary
 * guard — a stylesheet is assembled from four modules and reading three of them proves
 * nothing.
 */
const root = dirname(dirname(dirname(dirname(fileURLToPath(import.meta.url)))))
const dist = join(root, 'dist')

const BANNED = ['fonts.googleapis.com', 'fonts.gstatic.com', '@font-face', '@import', '.woff', '.ttf', '.otf']

function shippedFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const full = join(dir, e.name)
    if (e.isDirectory()) return shippedFiles(full)
    return /\.(js|html|css|json)$/.test(e.name) && !e.name.endsWith('.map') ? [full] : []
  })
}

describe('the shipped extension loads no font', () => {
  it('names no font host, no @font-face and no font file, in any emitted file', () => {
    if (!existsSync(dist)) execFileSync('node', ['build.mjs'], { cwd: root, stdio: 'pipe', env: { ...process.env, VARIC_ENV: process.env.VARIC_ENV || 'local' } })
    const files = shippedFiles(dist)
    // Guard the guard: an empty dist would pass this vacuously.
    expect(files.length).toBeGreaterThan(3)
    const hits: string[] = []
    for (const file of files) {
      const text = readFileSync(file, 'utf8')
      for (const needle of BANNED) {
        if (text.includes(needle)) hits.push(`${file.slice(dist.length + 1)} -> ${needle}`)
      }
    }
    expect(hits).toEqual([])
  })

  /** The scan reads real bytes: the mock, which DOES load Google Fonts, trips every check. */
  it('would catch the mock itself', () => {
    const mock = readFileSync(
      join(dirname(dirname(root)), 'docs/mocks/chrome-extension-mock.html'),
      'utf8',
    )
    expect(BANNED.filter((needle) => mock.includes(needle))).toContain('fonts.googleapis.com')
  })
})
