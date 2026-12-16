// Add database → MongoDB, first save on the desktop: the backend answers 424 (the server Varic
// runs is not on this computer yet), the page fetches it ONCE through the shell, saying so, and
// saves again. Anywhere without the shell's fetch the backend's sentence stands.
//
// EVALUATED, NOT MATCHED: `sendInstalling` and the declarations it reads are lifted out of the
// real install.ts, type-stripped and run against stubs.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')
const SRC = readFileSync(join(here, '../src/pages/DevToolsPage/IntegrationsTab/install.ts'), 'utf8')

/** `export class WriteRefused …` through the end of `sendInstalling`: one contiguous span. */
function lifted() {
  const from = SRC.indexOf('export class WriteRefused')
  const at = SRC.indexOf('async function sendInstalling(')
  assert.ok(from !== -1 && at > from, 'install.ts no longer declares sendInstalling after WriteRefused')
  let i = SRC.indexOf('): Promise<Connection> {', at) + '): Promise<Connection> '.length
  let depth = 0
  for (; i < SRC.length; i++) {
    if (SRC[i] === '{') depth++
    else if (SRC[i] === '}' && --depth === 0) break
  }
  const code = `${SRC.slice(from, i + 1)}\nexport { sendInstalling }\n`
  const file = join(mkdtempSync(join(tmpdir(), 'hosted-install-')), 'install.mjs')
  writeFileSync(file, transformSync(code, { loader: 'ts', format: 'esm' }).code)
  return import(file)
}

const M = await lifted()
const MONGODB = { id: 'mongodb', name: 'MongoDB', preset: { hosted: 'mongodb' } }
const POSTGRES = { id: 'postgres', name: 'Postgres', preset: { engine: 'postgres' } }
const status = (code, detail = 'MongoDB is not installed here yet') =>
  Object.assign(new Error(String(code)), { response: { status: code, data: { detail } } })

/** `answers` in order, one per save; `installed` is the shell's answer, or no shell at all. */
async function save({ answers, entry = MONGODB, installed }) {
  const log = []
  globalThis.window = installed === undefined ? {} : {
    varic: { installHosted: async (id) => { log.push(`install ${id}`); return installed } },
  }
  const send = async () => {
    log.push('save')
    const next = answers.shift()
    if (next instanceof Error) throw next
    return next
  }
  try {
    const row = await M.sendInstalling(send, entry, line => log.push(`note ${line}`))
    return { row, log }
  } catch (error) {
    return { error, log }
  }
}

test('not installed: the one-time line, one download, then the save again', async () => {
  const { row, log } = await save({ answers: [status(424), { id: 3 }], installed: { ok: true, reason: 'installed' } })
  assert.deepEqual(row, { id: 3 })
  assert.deepEqual(log, [
    'save', 'note Setting up MongoDB support (one-time download)…', 'install mongodb', 'save', 'note ',
  ])
})

test('a failed download is a refusal naming why, and nothing is saved again', async () => {
  const { error, log } = await save({ answers: [status(424)], installed: { ok: false, reason: 'download failed: HTTP 404' } })
  assert.ok(error instanceof M.WriteRefused)
  assert.equal(error.message, 'Could not set up MongoDB support: download failed: HTTP 404. Try again.')
  assert.equal(log.filter(l => l === 'save').length, 1)
})

test('retried ONCE: a second 424 is the backend’s sentence, no second download', async () => {
  const { error, log } = await save({ answers: [status(424), status(424)], installed: { ok: true, reason: 'installed' } })
  assert.equal(error.response.status, 424)
  assert.equal(log.filter(l => l.startsWith('install')).length, 1)
})

test('no shell (the web app): the 424 stands, nothing is fetched', async () => {
  const { error, log } = await save({ answers: [status(424)] })
  assert.equal(error.response.status, 424)
  assert.deepEqual(log, ['save', 'note '])
})

test('a refusal (422) or a card that runs nothing is never a download', async () => {
  const refused = await save({ answers: [status(422, 'This user can change data')], installed: { ok: true } })
  assert.equal(refused.error.response.status, 422)
  const sql = await save({ answers: [status(424)], entry: POSTGRES, installed: { ok: true } })
  assert.ok(!sql.log.some(l => l.startsWith('install')))
})
