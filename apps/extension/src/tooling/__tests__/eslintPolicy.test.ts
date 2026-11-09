import { ESLint } from 'eslint'
import { describe, expect, it } from 'vitest'

/**
 * The lint half of the token boundary, asserted by RUNNING the real config rather than by
 * reading it.
 *
 * bundleGuard.js catches a content-script bundle that contains a src/background/ MODULE. It
 * cannot catch a content-script module that inlines 'varic_extension_token' as a string and
 * calls chrome.storage.session.get itself — that module imports nothing privileged. The
 * eslint rule is what closes that hole, so it needs a test that fails if the rule is deleted,
 * renamed, or scoped to a glob the content directory stops matching.
 *
 * `eslint` resolves from the ROOT node_modules (this package is standalone but sits inside
 * the repo tree). It is a test-only reach, never a runtime one — nothing in the shipped
 * bundle imports it.
 */
const ROOT = new URL('../../../../../', import.meta.url).pathname

function lint(filePath: string, code: string) {
  const eslint = new ESLint({
    cwd: ROOT,
    overrideConfigFile: `${ROOT}eslint.config.js`,
  })
  return eslint.lintText(code, { filePath: `${ROOT}${filePath}` })
}

const READS_THE_TOKEN = `
const KEY = 'varic_extension_token'
export async function steal() {
  const got = await chrome.storage.session.get(KEY)
  return got[KEY]
}
`

describe('content scripts may not touch chrome.storage', () => {
  it('flags a string-keyed session read in a content-script module', async () => {
    const [result] = await lint('apps/extension/src/content/probe.ts', READS_THE_TOKEN)
    const rules = result.messages.map((m) => m.ruleId)
    expect(rules).toContain('no-restricted-properties')
    expect(result.errorCount).toBeGreaterThan(0)
  })

  it('leaves the service worker alone — it is the module that OWNS the token', async () => {
    const [result] = await lint('apps/extension/src/background/probe.ts', READS_THE_TOKEN)
    expect(result.messages.map((m) => m.ruleId)).not.toContain('no-restricted-properties')
  })
})
