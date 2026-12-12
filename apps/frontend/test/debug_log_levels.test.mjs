// Run: node --test apps/frontend/test/debug_log_levels.test.mjs
// The developer log colours a line by the level its own logger wrote, wherever the logger put it:
// the backend writes `[date] INFO name: …`, gunicorn `[date] [pid] [INFO] …`, the box agent
// `date time,ms INFO …`. Python sends all of them to stderr, which alone used to mean red with "!".
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { load } from '../test-support/hook_runtime.mjs'

const SRC = fileURLToPath(new URL('../src/', import.meta.url))
const { levelForLine } = await load(`${SRC}pages/DebugPage/LogRow.tsx`, { './StatusStrip': { runnerLabel: () => '' } })

test('a level after a timestamp or bracket prefix is the line’s level, on stderr too', () => {
  const lines = {
    '[2026-12-11 15:26:52,643] INFO varic.scheduler: firing x': 'normal',
    '[2026-12-11 15:26:52,643] DEBUG varic.background: done y': 'normal',
    '[2026-12-11 15:26:52,643] WARNING varic.devtools: work 5 ended: oom': 'warning',
    '[2026-12-11 15:26:52,643] ERROR django.request: Internal Server Error': 'error',
    '[2026-12-11 15:26:52 +0000] [42] [INFO] Booting worker with pid: 42': 'normal',
    '[2026-12-11 15:26:52 +0000] [42] [ERROR] Worker timeout': 'error',
    '2026-12-11 15:26:52,643 INFO varic.host_agent: started x': 'normal',
    '2026-12-11 15:26:52,643 WARNING varic.host_agent: work 41 ended': 'warning',
    'INFO plain token first': 'normal',
    'CRITICAL plain token first': 'error',
  }
  for (const [line, want] of Object.entries(lines)) assert.equal(levelForLine(line, 'stderr'), want, line)
})

test('a line with no level keeps the stream rule, and a level word inside the message is not a level', () => {
  assert.equal(levelForLine('Traceback (most recent call last):', 'stderr'), 'error')
  assert.equal(levelForLine('compiled 3 files', 'stdout'), 'normal')
  assert.equal(levelForLine('[2026-12-11] varic: saw an ERROR in the payload', 'stderr'), 'error')
  assert.equal(levelForLine('Warning: prose is not a level', 'stdout'), 'normal')
})
