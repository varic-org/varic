import { describe, expect, it } from 'vitest'
import { applyStatus, reviveSessions } from '../sessions'
import type { PanelSession } from '../sessions'

/**
 * WHICH PLANE THE BUILD RUNS ON. `local: true` means a desktop-local project: the run
 * lives in the desktop app, so the web-app run link is the wrong door. The flag rides
 * the poll (additive — an older backend never sends it), is folded into the row, and
 * must survive storage like everything else the row learned.
 *
 * Its own file rather than the tail of sessions.test.ts: that suite sits at the
 * 500-line ceiling, and the local-plane rules are one topic.
 */

const session = (over: Partial<PanelSession> = {}): PanelSession => ({
  id: 'bld_1',
  name: 'Pricing — Test Co',
  named: false,
  created_at: '2026-08-24T10:00:00.000Z',
  sent_at: '',
  marks: 2,
  pages: ['/', '/demo.html'],
  status: '',
  failure_reason: '',
  ...over,
})

describe('the local plane rides the poll into the row', () => {
  it('applyStatus folds `local` in', () => {
    const list = applyStatus([session({ sent_at: 'x', status: 'accepted' })], {
      ok: true, build_id: 'bld_1', status: 'running', failure_reason: '', local: true,
    })
    expect(list[0].local).toBe(true)
  })

  it('an answer without the field leaves the row unclaimed (older backend)', () => {
    const list = applyStatus([session({ sent_at: 'x', status: 'accepted' })], {
      ok: true, build_id: 'bld_1', status: 'running', failure_reason: '',
    })
    expect(list[0].local).toBeUndefined()
  })

  it('revive keeps a boolean local and drops anything else', () => {
    const rows = reviveSessions([
      { ...session(), local: true },
      { ...session({ id: 'bld_2' }), local: 'yes' as unknown as boolean },
    ])
    expect(rows[0].local).toBe(true)
    expect(rows[1].local).toBeUndefined()
  })
})
