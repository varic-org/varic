import { describe, expect, it } from 'vitest'
import {
  applyStatus,
  autoName,
  explain,
  isSettled,
  outcomeOf,
  linkFor,
  markSent,
  newestFirst,
  polling,
  rename,
  reviveSessions,
  syncCurrent,
} from '../sessions'
import type { PanelSession } from '../sessions'
import type { DraftSession } from '../../types/messages'

const draft = (over: Partial<DraftSession> = {}): DraftSession => ({
  build_id: 'bld_1',
  title: 'Pricing — Test Co',
  created_at: '2026-08-24T10:00:00.000Z',
  sent_at: '',
  pages: ['/'],
  ...over,
})

const session = (over: Partial<PanelSession> = {}): PanelSession => ({
  id: 'bld_1',
  name: 'Pricing — Test Co',
  named: false,
  created_at: '2026-08-24T10:00:00.000Z',
  sent_at: '',
  marks: 1,
  pages: ['/'],
  status: '',
  failure_reason: '',
  ...over,
})

describe('one session is one build', () => {
  it('folds the same draft into the SAME row, however many times it is seen', () => {
    // The panel re-reads the draft on every mark, every broadcast and every focus. If each
    // read appended a row the list would be a log of repaints rather than of sessions.
    let list = syncCurrent([], draft(), 1, 'test.co/')
    list = syncCurrent(list, draft(), 2, 'test.co/')
    list = syncCurrent(list, draft(), 3, 'test.co/')
    expect(list).toHaveLength(1)
    expect(list[0].marks).toBe(3)
  })

  it('opens a NEW row for a new draft — the next build is the next session', () => {
    const first = syncCurrent([], draft({ sent_at: '2026-08-24T10:05:00.000Z' }), 2, 'test.co/')
    const both = syncCurrent(first, draft({ build_id: 'bld_2', title: 'Demo — Test Co' }), 1, 'test.co/demo.html')
    expect(both.map((s) => s.id)).toEqual(['bld_2', 'bld_1'])
  })
})

describe('naming', () => {
  it('names a session after the page it began on', () => {
    expect(autoName('Pricing — Test Co', 'test.co/')).toBe('Pricing — Test Co')
  })

  it('falls back to the route, then to a word — never to an empty row', () => {
    expect(autoName('   ', 'test.co/pricing')).toBe('test.co/pricing')
    expect(autoName('', '')).toBe('Untitled session')
  })

  it('never overwrites a name the designer typed', () => {
    const named = rename(syncCurrent([], draft(), 1, 'test.co/'), 'bld_1', 'The pricing tidy-up')
    const after = syncCurrent(named, draft({ title: 'Something Else' }), 2, 'test.co/other')
    expect(after[0].name).toBe('The pricing tidy-up')
  })

  it('refreshes the auto-name while the session is still empty, and freezes it at the first mark', () => {
    // A designer who opens the panel on /pricing and walks to /demo before marking anything
    // has not started a session about pricing.
    const empty = syncCurrent([], draft(), 0, 'test.co/')
    const moved = syncCurrent(empty, draft({ title: 'Demo — Test Co' }), 0, 'test.co/demo.html')
    expect(moved[0].name).toBe('Demo — Test Co')
    const marked = syncCurrent(moved, draft({ title: 'Demo — Test Co' }), 1, 'test.co/demo.html')
    const wandered = syncCurrent(marked, draft({ title: 'Settings — Test Co' }), 1, 'test.co/settings.html')
    expect(wandered[0].name).toBe('Demo — Test Co')
  })

  it('refuses a blank rename rather than storing one', () => {
    const list = rename([session({ name: 'Kept' })], 'bld_1', '   ')
    expect(list[0].name).toBe('Kept')
  })
})

describe('sending', () => {
  it('adopts the id the SERVER acknowledged, so the poll asks about the right build', () => {
    const list = markSent([session()], 'bld_1', 'bld_server', '2026-08-24T10:05:00.000Z')
    expect(list[0].id).toBe('bld_server')
    expect(list[0].status).toBe('accepted')
  })

  it('reads as sent when the draft comes back stamped — a build accepted while the panel was closed', () => {
    const list = syncCurrent([session()], draft({ sent_at: '2026-08-24T10:05:00.000Z' }), 1, 'test.co/')
    expect(list[0].sent_at).not.toBe('')
    expect(list[0].status).toBe('accepted')
  })
})

describe('following a build', () => {
  it('takes the status, the reason and the ids the poll answered with', () => {
    const list = applyStatus([session({ sent_at: 'x', status: 'accepted' })], {
      ok: true,
      build_id: 'bld_1',
      status: 'failed',
      failure_reason: 'Varic could not check out this project’s repository.',
      project_id: 3,
    })
    expect(list[0].status).toBe('failed')
    expect(list[0].project_id).toBe(3)
    expect(list[0].failure_reason).toMatch(/could not check out/)
  })

  it('CHANGES NOTHING on a failed poll', () => {
    // It runs on a timer. A dead network must not rewrite a row that was fine a second ago.
    const before = [session({ sent_at: 'x', status: 'running' })]
    expect(applyStatus(before, { ok: false, error: 'network_unreachable', detail: '' })).toBe(before)
  })

  /**
   * IDENTITY IS THE SIGNAL. `sessionController.pollOnce` decides whether to write
   * `chrome.storage.session` and repaint the whole list by comparing the array it got back
   * with the one it passed in. `sessions.map(...)` returns a fresh array unconditionally, so
   * that comparison was true on the first live row of EVERY tick: a storage write and a full
   * repaint every 5 seconds, forever, for an answer that said nothing new. The repaint
   * replaces `listwrap` wholesale, re-resolves the tab and re-messages the worker for crop
   * bytes — the comment above `moved` says why it is meant to be conditional.
   */
  it('returns the SAME array when the answer changed nothing', () => {
    const before = [session({ sent_at: 'x', status: 'running', project_id: 3, run_id: 9 })]
    const answer = {
      ok: true as const,
      build_id: 'bld_1',
      status: 'running',
      failure_reason: '',
      project_id: 3,
      run_id: 9,
    }
    expect(applyStatus(before, answer)).toBe(before)
    // And twice in a row, because the poll runs on a timer.
    expect(applyStatus(applyStatus(before, answer), answer)).toBe(before)
  })

  it('returns the same array when the answer is about a build this tab does not have', () => {
    const before = [session({ sent_at: 'x', status: 'running' })]
    expect(
      applyStatus(before, { ok: true, build_id: 'bld_elsewhere', status: 'done', failure_reason: '' }),
    ).toBe(before)
  })

  it('returns a NEW array the moment one field actually moves', () => {
    const before = [session({ sent_at: 'x', status: 'running' })]
    const after = applyStatus(before, {
      ok: true, build_id: 'bld_1', status: 'done', failure_reason: '',
    })
    expect(after).not.toBe(before)
    expect(after[0].status).toBe('done')
    // The row that did not answer is the SAME object, so nothing downstream re-renders it.
    expect(before[0].status).toBe('running')
  })

  it('counts a first-time optional field as a change', () => {
    // `run_id` arrives on a later poll than the first. A row that gains a key is not the row
    // it was, even though every key it already had still matches.
    const before = [session({ sent_at: 'x', status: 'running' })]
    const after = applyStatus(before, {
      ok: true, build_id: 'bld_1', status: 'running', failure_reason: '', run_id: 9,
    })
    expect(after).not.toBe(before)
    expect(after[0].run_id).toBe(9)
  })

  it('does not repaint for a pr_url the poll stopped reporting', () => {
    // `pr_url` is never cleared once seen. That must not read as a change either, or the
    // deliberate stickiness becomes a repaint on every tick instead.
    const before = applyStatus([session({ sent_at: 'x', status: 'done' })], {
      ok: true, build_id: 'bld_1', status: 'done', failure_reason: '', pr_url: 'http://pr/1',
    })
    expect(applyStatus(before, {
      ok: true, build_id: 'bld_1', status: 'done', failure_reason: '',
    })).toBe(before)
    expect(before[0].pr_url).toBe('http://pr/1')
  })

  it('never clears a run id it already has', () => {
    // The run is created AFTER the 202, so the first poll legitimately has none and a later
    // one does. A poll that omits it must not un-link the build.
    const withRun = applyStatus([session({ sent_at: 'x' })], {
      ok: true, build_id: 'bld_1', status: 'running', failure_reason: '', project_id: 3, run_id: 9,
    })
    const later = applyStatus(withRun, {
      ok: true, build_id: 'bld_1', status: 'done', failure_reason: '',
    })
    expect(later[0].run_id).toBe(9)
  })

  it('polls what is sent and unsettled, and nothing else', () => {
    const now = Date.parse('2026-08-24T10:06:00.000Z')
    const sent = '2026-08-24T10:05:00.000Z'
    const list = [
      session({ id: 'a', sent_at: '', status: '' }),
      session({ id: 'b', sent_at: sent, status: 'running' }),
      session({ id: 'c', sent_at: sent, status: 'done', changed: 2, pr_url: 'http://pr/1' }),
      session({ id: 'd', sent_at: sent, status: 'failed' }),
      session({ id: 'e', sent_at: sent, status: 'done', changed: 0, skipped: 2 }),
    ]
    expect(polling(list, now).map((s) => s.id)).toEqual(['b'])
    expect(isSettled(list[0], now)).toBe(false)
  })

  it('KEEPS asking after a done build until its pull request appears', () => {
    // The arc finishes minutes before the runner opens the PR, and the PR arrives on this
    // same poll. Stopping at `done` is stopping one poll before the answer.
    const now = Date.parse('2026-08-24T10:06:00.000Z')
    const done = session({ sent_at: '2026-08-24T10:05:00.000Z', status: 'done', changed: 2 })
    expect(isSettled(done, now)).toBe(false)
    expect(isSettled({ ...done, pr_url: 'http://pr/1' }, now)).toBe(true)
  })

  it('stops waiting for a pull request that is not coming', () => {
    // A build that changed nothing has no PR to wait for; and a panel left open must not
    // poll until the browser closes when no runner ever claims the tickets.
    const now = Date.parse('2026-08-24T10:06:00.000Z')
    const sent = '2026-08-24T10:05:00.000Z'
    expect(isSettled(session({ sent_at: sent, status: 'done', changed: 0 }), now)).toBe(true)
    expect(isSettled(session({ sent_at: sent, status: 'failed' }), now)).toBe(true)
    const waited = Date.parse('2026-08-24T10:20:00.000Z')
    expect(isSettled(session({ sent_at: sent, status: 'done', changed: 1 }), waited)).toBe(true)
  })
})

describe('what a build actually did', () => {
  const sent = { sent_at: '2026-08-24T10:05:00.000Z' }

  it('is `done` only when something was CHANGED', () => {
    expect(outcomeOf(session({ ...sent, status: 'done', changed: 2, pr_url: 'u' }))).toBe('done')
  })

  it('does NOT say done for a build that changed nothing', () => {
    // THE REPORTED AFTERNOON. Two marks came back class C, both questions were
    // undeliverable, the arc skipped honestly, the workflow went five-for-five green and
    // the panel said `done`. They went looking for a pull request that never existed.
    const nothing = session({ ...sent, status: 'done', changed: 0, skipped: 2 })
    expect(outcomeOf(nothing)).toBe('nothing')
    expect(explain(nothing)).toMatch(/Nothing was changed/)
    // And it says what to do about it, or it is the same dead end as a green tick.
    expect(explain(nothing)).toMatch(/Region and drawing marks are always questions/)
  })

  it('says the pull request is still coming, rather than saying nothing', () => {
    // The row was silent here, so pressing it opened the workflow run and read as a missing
    // PR link. The build ends at "tickets queued"; the runner opens the PR minutes later.
    // Sent JUST NOW: still inside the window where a runner is expected to claim it.
    const queued = session({ sent_at: new Date().toISOString(), status: 'done', changed: 2 })
    // NOT `done` — done means delivered, and the pull request is not open yet.
    expect(outcomeOf(queued)).toBe('delivering')
    expect(explain(queued)).toMatch(/2 changes queued\. The pull request appears here/)
  })

  it('and says it is NOT coming once nothing has claimed the tickets', () => {
    const stale = session({ sent_at: '2026-08-24T10:05:00.000Z', status: 'done', changed: 1 })
    // isSettled uses the real clock here, and this build was sent well over PR_WAIT_MS ago.
    expect(explain(stale)).toMatch(/no runner has opened a pull request/)
  })

  it('says nothing once the pull request is actually there', () => {
    expect(explain(session({ ...sent, status: 'done', changed: 2, pr_url: 'http://pr/1' }))).toBe('')
  })

  it('says a question is waiting when one was actually raised', () => {
    const asked = session({ ...sent, status: 'done', changed: 0, asked: 1 })
    expect(outcomeOf(asked)).toBe('needs-you')
    expect(explain(asked)).toMatch(/1 mark came back as a question/)
  })

  it('never claims "no changes" from a server that did not send the tallies', () => {
    // Absent is not zero. An older backend sends neither, and inventing a nothing-happened
    // verdict from a missing field is exactly the confident wrongness this row is for.
    expect(outcomeOf(session({ ...sent, status: 'done' }))).toBe('done')
    expect(explain(session({ ...sent, status: 'done' }))).toBe('')
  })

  it('reports a failure in the server`s own sentence', () => {
    const failed = session({ ...sent, status: 'failed', failure_reason: 'no repository.' })
    expect(outcomeOf(failed)).toBe('failed')
    expect(explain(failed)).toBe('no repository.')
  })
})

describe('the way back to the build', () => {
  // Since the desktop-only pivot these point at `/open`, the hand-off interstitial, because
  // the browser app no longer has a DevTools page to land on. The QUERY is unchanged on
  // purpose: the same vocabulary reaches the desktop's varic:// parser.
  it('opens the run when there is one', () => {
    expect(linkFor('http://localhost:5175', session({ project_id: 1, run_id: 42 }))).toBe(
      'http://localhost:5175/open?project_id=1&tab=workflows&run=42',
    )
  })

  it('opens the Workflows tab with no run selected when the build has none', () => {
    // Either the run does not exist YET, or it never will: with no active Pointer workflow
    // the build runs down the arc's own celery task and no WorkflowRun row is ever written.
    expect(linkFor('http://localhost:5175', session({ project_id: 1 }))).toBe(
      'http://localhost:5175/open?project_id=1&tab=workflows',
    )
  })

  it('refuses to invent a link before anything has been polled', () => {
    // A URL built from an undefined project id lands on somebody else's Workflows tab and
    // looks like it worked.
    expect(linkFor('http://localhost:5175', session())).toBeNull()
  })

  it('keys a LOCAL-plane build by its cloud twin — never project_id', () => {
    // The poll's project_id is the CLOUD twin's id. Desktop ids and cloud ids both count
    // from 1, so `project_id=33` would open whichever desktop project happens to be #33;
    // `twin=33` is what the desktop resolves to the local project.
    expect(linkFor('http://localhost:5175', session({ project_id: 33, run_id: 42, local: true }))).toBe(
      'http://localhost:5175/open?twin=33&tab=workflows&run=42',
    )
    expect(linkFor('http://localhost:5175', session({ project_id: 33, local: true }))).toBe(
      'http://localhost:5175/open?twin=33&tab=workflows',
    )
  })
})

describe('the list itself', () => {
  it('is newest first', () => {
    const list = newestFirst([
      session({ id: 'a', created_at: '2026-08-24T10:00:00.000Z' }),
      session({ id: 'c', created_at: '2026-08-24T12:00:00.000Z' }),
      session({ id: 'b', created_at: '2026-08-24T11:00:00.000Z' }),
    ])
    expect(list.map((s) => s.id)).toEqual(['c', 'b', 'a'])
  })

  it('drops rows that came back from storage in a shape this build does not know', () => {
    const revived = reviveSessions([
      { id: 'ok', name: 'A session', created_at: 'x', marks: 2, pages: ['/'], status: 'done' },
      { name: 'no id' },
      'not an object',
      null,
    ])
    expect(revived).toHaveLength(1)
    expect(revived[0].id).toBe('ok')
    expect(revived[0].named).toBe(false)
  })
})

describe('the per-mark ledger on the poll', () => {
  const rows = [
    { key: 'e1', mode: 'pick', label: 'the title', outcome: 'placed', reason: '', commit: 'abc1234' },
    { key: 'e2', mode: 'draw', label: 'wider card', outcome: 'could_not_place', reason: 'two candidates', commit: '' },
  ]
  const answered = (marks?: typeof rows) => ({
    ok: true as const, build_id: 'bld_1', status: 'done', failure_reason: '',
    ...(marks !== undefined ? { marks } : {}),
  })

  it('folds the ledger onto the row', () => {
    const list = applyStatus([session({ sent_at: 'x', status: 'running' })], answered(rows))
    expect(list[0].ledger).toEqual(rows)
  })

  it('leaves the row exactly as it was when the poll carries no marks field', () => {
    // An older backend. Absent is "not known", and the row must keep rendering what it
    // rendered before the ledger existed — not gain an empty list that reads as 0 of 0.
    const list = applyStatus([session({ sent_at: 'x', status: 'running' })], answered())
    expect('ledger' in list[0]).toBe(false)
  })

  it('returns the SAME array when a later poll repeats the same ledger', () => {
    // The ledger is an array, so every poll delivers a fresh copy; folded in by reference
    // it would defeat the identity signal and cost a storage write and a full repaint
    // every five seconds.
    const once = applyStatus([session({ sent_at: 'x', status: 'done' })], answered(rows))
    expect(applyStatus(once, answered(rows.map((r) => ({ ...r }))))).toBe(once)
  })

  it('returns a NEW array the moment an outcome moves', () => {
    const once = applyStatus([session({ sent_at: 'x', status: 'done' })], answered(rows))
    const moved = rows.map((r) => (r.key === 'e2' ? { ...r, outcome: 'placed', commit: 'def5678' } : r))
    const after = applyStatus(once, answered(moved))
    expect(after).not.toBe(once)
    expect(after[0].ledger?.[1].outcome).toBe('placed')
  })

  it('survives storage — revived field by field, junk rows dropped', () => {
    const revived = reviveSessions([
      { id: 'ok', ledger: [rows[0], { key: 'e9', outcome: 42 }, 'junk', null] },
    ])
    expect(revived[0].ledger).toEqual([
      rows[0],
      { key: 'e9', mode: '', label: '', outcome: '', reason: '', commit: '' },
    ])
    // And a stored row with no ledger comes back without one.
    expect('ledger' in reviveSessions([{ id: 'ok' }])[0]).toBe(false)
  })

  it('reads as BUILDING while any mark is pending, whatever the status and tallies claim', () => {
    // THE REPORTED ROW. The build status settles at the report step and the tallies land
    // with it — so a build still visibly working (every mark pending) wore the amber
    // "no changes" pill, "0 of 5 changed" and "Nothing was changed". A pending mark is the
    // build saying it is not finished; terminal words wait for it.
    const pending = rows.map((r) => ({ ...r, outcome: 'pending', reason: '', commit: '' }))
    const row = session({ sent_at: 'x', status: 'done', changed: 0, skipped: 2, ledger: pending })
    expect(outcomeOf(row)).toBe('building')
    expect(explain(row)).toBe('')
    // One settled mark does not end it — ANY pending mark holds the terminal words back.
    expect(outcomeOf({ ...row, ledger: [rows[1], pending[0]] })).toBe('building')
    // A failure is terminal even over pending marks: nothing will ever move them again.
    expect(outcomeOf({ ...row, status: 'failed' })).toBe('failed')
  })

  it('keeps polling a done-status build whose marks are still pending', () => {
    // isSettled used to stop at `changed === 0` — the exact poll that would have moved the
    // pending marks to their outcomes never fired, freezing the row forever.
    const pending = rows.map((r) => ({ ...r, outcome: 'pending' }))
    const now = Date.parse('2026-08-24T10:06:00.000Z')
    const row = session({
      sent_at: '2026-08-24T10:05:00.000Z', status: 'done', changed: 0, ledger: pending,
    })
    expect(isSettled(row, now)).toBe(false)
    // Bounded: a mark still pending past the PR wait is a server defect, not a licence to
    // poll until the browser closes.
    expect(isSettled(row, now + 11 * 60 * 1000)).toBe(true)
    // And once every mark settles, the zero-changed early settle applies again.
    expect(isSettled({ ...row, ledger: rows }, now)).toBe(false) // one placed → PR still coming
    expect(isSettled({ ...row, ledger: rows, changed: 0, pr_url: 'u' }, now)).toBe(true)
  })

  it('trusts the settled ledger over stale tallies for the verdict', () => {
    // Ledger says one mark IS placed; a tally frozen at 0 must not produce "no changes".
    const row = session({ sent_at: 'x', status: 'done', changed: 0, pr_url: 'u', ledger: rows })
    expect(outcomeOf(row)).toBe('done')
    // And a ledger with nothing placed is "nothing", even while the tally says 1.
    const none = rows.map((r) => ({ ...r, outcome: 'could_not_place' }))
    expect(outcomeOf(session({ sent_at: 'x', status: 'done', changed: 1, ledger: none })))
      .toBe('nothing')
  })

  it('shortens the nothing-was-changed paragraph when the marks themselves say why', () => {
    const nothing = session({ sent_at: 'x', status: 'done', changed: 0, skipped: 2 })
    expect(explain({ ...nothing, ledger: rows.map((r) => ({ ...r, outcome: 'could_not_place' })) }))
      .toBe('Nothing was changed — each mark below says why.')
    // Without a ledger — an older backend — the long explanation still stands.
    expect(explain(nothing)).toMatch(/could not be pinned to code/)
  })
})

/**
 * THE LIST IS THE ARCHIVE, AND STARTING OVER MUST NOT TOUCH IT. "Mark up this page" over a
 * sent session opens a fresh draft in the page; here that arrives as `syncCurrent` seeing a
 * new build_id — and everything the sent row had learned from the poll (its ledger, its
 * link ids, its PR) must survive the new row landing on top of it.
 */
describe('a fresh session leaves the sent one reachable', () => {
  const ledger = [
    { key: 'm1', mode: 'pick', label: 'Widen the card', outcome: 'changed', reason: '', commit: 'abc123' },
  ]

  it('adds the new draft as its own row and keeps the sent row, marks and all', () => {
    let list = syncCurrent([], draft(), 3, 'test.co/')
    list = markSent(list, 'bld_1', 'bld_srv', '2026-08-24T10:05:00.000Z')
    list = applyStatus(list, {
      ok: true, build_id: 'bld_srv', status: 'done', failure_reason: '',
      project_id: 7, run_id: 41, changed: 3, asked: 0, skipped: 0,
      pr_url: 'https://github.com/x/pull/9', marks: ledger,
    })

    const renewed = syncCurrent(
      list,
      draft({ build_id: 'bld_2', created_at: '2026-08-24T10:06:00.000Z' }),
      0,
      'test.co/',
    )
    expect(renewed.map((s) => s.id)).toEqual(['bld_2', 'bld_srv'])
    const sent = renewed.find((s) => s.id === 'bld_srv')
    expect(sent?.marks).toBe(3)
    expect(sent?.ledger).toEqual(ledger)
    expect(sent?.pr_url).toBe('https://github.com/x/pull/9')
    expect(linkFor('http://localhost:5175', sent as PanelSession)).toContain('run=41')
    // The fresh row is a live draft: the list screen opens it as the work screen, not a tab.
    expect(renewed[0].sent_at).toBe('')
  })
})
