// Run: node --test apps/frontend/test/proactive_schedule.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'

const source = readFileSync(new URL('../src/pages/DevToolsPage/AgentsLocalTab/proactiveSchedule.ts', import.meta.url), 'utf8')
const code = transformSync(source, { loader: 'ts', format: 'esm' }).code
const { PROACTIVE_MODES, browserTz, dailyCron, normalizeCron, proactiveLabel, proactiveMode } =
  await import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`)

test('every option with a fixed schedule is recognised from the cron it writes', () => {
  for (const m of PROACTIVE_MODES.filter(m => m.cron !== undefined)) assert.equal(proactiveMode(m.cron).mode, m.value, m.label)
})

test('a daily time round-trips through its cron', () => {
  for (const time of ['00:00', '09:30', '23:59']) assert.deepEqual(proactiveMode(dailyCron(time)), { mode: 'daily', time })
  assert.equal(dailyCron('09:30'), '30 9 * * *')
})

test('a cron the options do not write is custom, whitespace aside', () => {
  for (const cron of ['5 * * * *', '0 9 * * 1-5', '60 9 * * *', '0 24 * * *', '0 9 1 * *']) assert.equal(proactiveMode(cron).mode, 'custom', cron)
  assert.deepEqual(proactiveMode('  30   9 * *  *  '), { mode: 'daily', time: '09:30' })
  assert.equal(normalizeCron(' 0  9 * * 1-5 '), '0 9 * * 1-5')
})

test('the chip says when it looks, and in which zone when that is not the viewer\'s', () => {
  const here = browserTz()
  assert.equal(proactiveLabel('0 * * * *', here), 'hourly')
  assert.equal(proactiveLabel('0 */4 * * *', here), 'every 4 h')
  assert.equal(proactiveLabel('30 9 * * *', here), 'daily at 09:30')
  assert.equal(proactiveLabel('0 9 * * 1-5', here), 'on schedule 0 9 * * 1-5')
  const other = here === 'Asia/Kolkata' ? 'Europe/Berlin' : 'Asia/Kolkata'
  assert.equal(proactiveLabel('30 9 * * *', other), `daily at 09:30 (${other})`)
  if (here !== 'UTC') assert.equal(proactiveLabel('30 9 * * *', ''), 'daily at 09:30 (UTC)')
})
