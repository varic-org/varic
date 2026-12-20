// What a workspace page imports to tell a personal workspace from a team's, for a component
// loaded with test-support/hook_runtime.mjs: the real pure helpers, the host, and an address.
import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'

const { transformSync } = createRequire(import.meta.url)('esbuild')
const file = join(mkdtempSync(join(tmpdir(), 'team-modules-')), 'teamRows.mjs')
writeFileSync(file, transformSync(readFileSync(new URL('../src/utils/teamRows.ts', import.meta.url), 'utf8'), { loader: 'ts', format: 'esm' }).code)
const teamRows = await import(pathToFileURL(file).href)

export const teamModules = (where = 'web', search = '') => ({
  '../../../utils/teamRows': teamRows,
  '../../../hooks/useTeamRows': { hostWhere: () => where },
  'react-router-dom': { useNavigate: () => () => {}, useSearchParams: () => [new URLSearchParams(search), () => {}] },
})
