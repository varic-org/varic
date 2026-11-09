import { describe, expect, it } from 'vitest'
import { anyLive, clockTime, metaLine, renderAllSessions, renderSession, renderSessions } from '../sessionList'
import type { PanelSession } from '../sessions'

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

const opts = { renaming: null, appBase: 'http://localhost:5175' }

describe('what a session row says', () => {
  it('names what it holds, where, and when', () => {
    expect(metaLine(session())).toBe(`2 marks · / · /demo.html · ${clockTime(session().created_at)}`)
  })

  it('counts one mark in the singular', () => {
    expect(metaLine(session({ marks: 1, pages: ['/'] }))).toMatch(/^1 mark · \//)
  })

  it('survives a row with no usable time rather than printing Invalid Date', () => {
    expect(clockTime('not a date')).toBe('')
    expect(metaLine(session({ created_at: '', pages: [] }))).toBe('2 marks')
  })
})

describe('the pills, which are the four that already exist', () => {
  const pillOf = (over: Partial<PanelSession>) =>
    (renderSession(session({ sent_at: 'x', ...over }), opts).match(
      // the live states carry a pulsing dot before the word
      /st-pill (st-[a-z]+)">(?:<span class="live"><\/span>)?([a-z ]+)</,
    ) ?? []).slice(1)

  it('draws each state in a pill the change list already uses — no new palette entries', () => {
    expect(pillOf({ status: '', sent_at: '' })).toEqual(['st-note', 'draft'])
    expect(pillOf({ status: 'accepted' })).toEqual(['st-resolving', 'sent'])
    expect(pillOf({ status: 'running' })).toEqual(['st-resolving', 'building'])
    // `done` means DELIVERED — a queued build with no PR yet is still moving. And the pill
    // says `built`: the at-a-glance pair is building/built.
    expect(pillOf({ status: 'done', changed: 1, pr_url: 'u' })).toEqual(['st-done', 'built'])
    expect(pillOf({ status: 'done', changed: 1, sent_at: new Date().toISOString() }))
      .toEqual(['st-resolving', 'opening pr'])
    expect(pillOf({ status: 'failed' })).toEqual(['st-question', 'failed'])
  })

  it('makes the in-flight states LIVE — a pulsing dot, not the same grey as draft', () => {
    // The minutes between pressing Build and a pull request existing are the one stretch
    // where something is happening; they looked exactly like the stretch where nothing is.
    expect(renderSession(session({ sent_at: 'x', status: 'accepted' }), opts)).toContain('<span class="live">')
    expect(renderSession(session({ sent_at: 'x', status: 'running' }), opts)).toContain('<span class="live">')
    // And the settled ones are NOT live — a pulse that never stops is noise.
    for (const over of [{ status: 'done', changed: 1, pr_url: 'u' }, { status: 'failed' },
                        { status: 'done', changed: 0 }] as const) {
      expect(renderSession(session({ sent_at: 'x', ...over }), opts)).not.toContain('class="live"')
    }
    expect(renderSession(session(), opts)).not.toContain('class="live"')
  })

  it('does not draw a build that changed nothing as done', () => {
    expect(pillOf({ status: 'done', changed: 0, skipped: 2 })).toEqual(['st-question', 'no changes'])
    expect(pillOf({ status: 'done', changed: 0, asked: 1 })).toEqual(['st-question', 'needs you'])
  })

  it('degrades an unknown status to "sent" — which is the part we still know', () => {
    // The panel and the backend ship separately. A status added server-side must not be
    // rendered as `draft`: whatever it means, the build WAS sent.
    expect(pillOf({ status: 'quantum' })).toEqual(['st-resolving', 'sent'])
  })

  it('offers the pull request when there is one, before the run link', () => {
    const html = renderSession(
      session({ sent_at: 'x', status: 'done', changed: 1, project_id: 1, run_id: 4,
        pr_url: 'https://github.com/o/r/pull/2' }), opts)
    expect(html).toContain('data-open="https://github.com/o/r/pull/2"')
    expect(html.indexOf('pull/2')).toBeLessThan(html.indexOf('tab=workflows'))
  })
})

describe('the link out', () => {
  it('is absent until there is somewhere to go', () => {
    expect(renderSession(session({ sent_at: 'x' }), opts)).not.toContain('data-open')
  })

  it('carries the run when the poll has answered with one', () => {
    const html = renderSession(session({ sent_at: 'x', project_id: 1, run_id: 42 }), opts)
    expect(html).toContain('data-open="http://localhost:5175/open?project_id=1&amp;tab=workflows&amp;run=42"')
  })

  it('is never offered on a session that has not been sent', () => {
    expect(renderSession(session({ project_id: 1, run_id: 42 }), opts)).not.toContain('data-open')
  })
})

describe('renaming', () => {
  it('is a button until it is clicked, and an input after', () => {
    expect(renderSession(session(), opts)).toContain('data-rename="bld_1"')
    expect(renderSession(session(), { ...opts, renaming: 'bld_1' })).toContain(
      'data-rename-input="bld_1"',
    )
  })

  it('escapes a name the designer typed', () => {
    const html = renderSession(session({ name: '<img src=x onerror=1>' }), opts)
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })
})

describe('the marking screen shows the session you are in, and only that', () => {
  it('draws the live session and NOT the ones already sent', () => {
    // The earlier rows lived here until a designer could not find the list at all: in a
    // 352px column they sat below the mode row, the branch line and the DevTools card.
    // History has its own screen now.
    const list = [
      session({ id: 'old', created_at: '2026-08-24T09:00:00.000Z', sent_at: 'x', status: 'done' }),
      session({ id: 'cur' }),
    ]
    const html = renderSessions(list, 'cur', opts)
    expect(html).toContain('This session')
    expect(html).toContain('data-session="cur"')
    expect(html).not.toContain('data-session="old"')
  })

  it('says nothing at all about a session with nothing in it', () => {
    // A row reading "0 marks" over an empty list is the panel narrating itself.
    expect(renderSessions([session({ marks: 0 })], 'bld_1', opts)).toBe('')
  })

  it('keeps an empty session that was already sent — that one is a fact', () => {
    expect(renderSessions([session({ marks: 0, sent_at: 'x' })], 'bld_1', opts)).toContain(
      'data-session="bld_1"',
    )
  })
})

describe('the session screen', () => {
  it('lists every session on the tab, newest first', () => {
    const list = [
      session({ id: 'old', created_at: '2026-08-24T09:00:00.000Z', sent_at: 'x', status: 'done' }),
      session({ id: 'cur', created_at: '2026-08-24T11:00:00.000Z' }),
      session({ id: 'mid', created_at: '2026-08-24T10:00:00.000Z', sent_at: 'x', status: 'failed' }),
    ]
    const html = renderAllSessions(list, opts)
    expect(html.indexOf('data-session="cur"')).toBeLessThan(html.indexOf('data-session="mid"'))
    expect(html.indexOf('data-session="mid"')).toBeLessThan(html.indexOf('data-session="old"'))
  })

  it('tells a designer what the screen is FOR when it is empty', () => {
    // Not the change list's "Nothing picked yet" — that copy is about a page, and this
    // screen is about a history.
    const html = renderAllSessions([], opts)
    expect(html).toContain('No sessions on this tab yet')
    expect(html).toMatch(/press Build/)
    // And why it might be empty when they know they built something: it is per tab, and
    // it lasts as long as the browser does.
    expect(html).toMatch(/lasts as long as the browser is open/)
  })
})

describe('when to keep polling', () => {
  it('is live while anything sent has not settled, and stops when they all have', () => {
    const sent = new Date().toISOString()
    expect(anyLive([session({ sent_at: sent, status: 'running' })])).toBe(true)
    // `done` with changes is NOT the end: the pull request arrives on the same poll.
    expect(anyLive([session({ sent_at: sent, status: 'done', changed: 1 })])).toBe(true)
    expect(anyLive([session({ sent_at: sent, status: 'done', changed: 1, pr_url: 'u' })])).toBe(false)
    // Nothing was changed, so no PR is coming and there is nothing left to ask about.
    expect(anyLive([session({ sent_at: sent, status: 'done', changed: 0 })])).toBe(false)
    // An unsent draft is not a build and is never polled for.
    expect(anyLive([session()])).toBe(false)
  })
})

describe('the per-mark ledger in the row', () => {
  const ledger = [
    { key: 'e1', mode: 'pick', label: 'the title', outcome: 'placed', reason: '', commit: 'abc1234def' },
    { key: 'e2', mode: 'draw', label: 'wider card', outcome: 'could_not_place', reason: 'two candidates', commit: '' },
  ]

  it('draws "N of M changed" and one line per mark once the poll carries the ledger', () => {
    const html = renderSession(session({ sent_at: 'x', status: 'done', changed: 1, ledger }), opts)
    expect(html).toContain('1 of 2 changed')
    expect(html).toContain('mk-g ok')
    expect(html).toContain('mk-g warn')
    expect(html).toContain('two candidates')
    expect(html).toContain('abc1234')
  })

  it('offers the ledger ON DEMAND when the poll never carried one', () => {
    // This used to pin the opposite — "renders exactly the row that shipped before" — and
    // what that meant in practice was that a built row could not be opened to see inside:
    // a built row whose poll never delivered a ledger drew NO opener at all. It now draws
    // the same disclosure, closed; opening it is what makes
    // sessionController fetch the ledger (one build-status ask, the poll's own).
    const html = renderSession(session({ sent_at: 'x', status: 'done', changed: 1, pr_url: 'u' }), opts)
    expect(html).toContain('data-ledger')
    expect(html).toContain('see each mark')
    expect(html).toContain('aria-expanded="false"')
    // Closed is JUST the disclosure — no body until it is opened.
    expect(html).not.toContain('class="marks"')
  })

  it('narrates the on-demand fetch: loading, a failure that is a press, the honest old-backend line', () => {
    const at = (note?: 'loading' | 'failed' | 'absent') =>
      renderSession(session({ sent_at: 'x', status: 'done', changed: 1, pr_url: 'u' }), {
        ...opts,
        openLedgers: new Set(['bld_1']),
        ...(note === undefined ? {} : { ledgerNotes: new Map([['bld_1', note] as const]) }),
      })
    expect(at('loading')).toContain('Loading mark outcomes')
    // R6: the failure line is itself the retry — something to press, never a dead end.
    expect(at('failed')).toContain('data-ledger-retry')
    // No ledger field on the answer: the truth is the backend predates per-mark
    // outcomes, and the accordion says so rather than pretending to load forever.
    expect(at('absent')).toContain('predates per-mark outcomes')
  })

  it('marks the sent rows with something to open, and only those', () => {
    // `.tgl` is the pointer-cursor class for a sent row: the list screen opens it as a
    // session (panel.ts) and its disclosure line toggles the ledger. A draft row stays bare.
    expect(renderSession(session({ sent_at: 'x', status: 'done', changed: 1 }), opts)).toContain(' tgl"')
    expect(renderSession(session(), opts)).not.toContain(' tgl')
  })

  it('does not read as plain success when a done build placed nothing', () => {
    const none = ledger.map((m) => ({ ...m, outcome: 'could_not_place' }))
    const html = renderSession(
      session({ sent_at: 'x', status: 'done', changed: 0, skipped: 2, ledger: none }),
      opts,
    )
    // The amber pill the tallies already earn, plus the per-mark why underneath.
    expect(html).toContain('no changes')
    expect(html).toContain('0 of 2 changed')
    expect(html).toContain('each mark below says why')
    expect(html).toContain('two candidates')
  })

  it('keeps the ledger off a row that has not been sent', () => {
    const html = renderSession(session({ ledger }), opts)
    expect(html).not.toContain('marksum')
  })

  it('renders Building — never the no-changes verdict — while any mark is still pending', () => {
    // THE REPORTED ROW: build status settled, tallies say 0, every mark still pending. It
    // wore the amber pill, "0 of 5 changed" and "Nothing was changed" over a build that was
    // visibly still working. Terminal words are for terminal rows only.
    const pending = ledger.map((m) => ({ ...m, outcome: 'pending', reason: '', commit: '' }))
    const html = renderSession(
      session({ sent_at: new Date().toISOString(), status: 'done', changed: 0, skipped: 2, ledger: pending }),
      opts,
    )
    expect(html).toContain('st-resolving')
    expect(html).toContain('>building<')
    expect(html).toContain('<span class="live">')
    expect(html).not.toContain('no changes')
    expect(html).not.toContain('Nothing was changed')
    // The disclosure line counts the marks; the verdict waits for them.
    expect(html).toContain('2 marks — see each')
    expect(html).not.toContain('0 of 2 changed')
  })

  it('says Built with the verdict once the marks have settled and any placed', () => {
    const html = renderSession(session({ sent_at: 'x', status: 'done', changed: 1, pr_url: 'u', ledger }), opts)
    expect(html).toContain('>built<')
    expect(html).toContain('1 of 2 changed')
  })

  it('says no-changes ONLY when the marks are settled and none placed', () => {
    const none = ledger.map((m) => ({ ...m, outcome: 'could_not_place' }))
    const html = renderSession(
      session({ sent_at: 'x', status: 'done', changed: 0, skipped: 2, ledger: none }),
      opts,
    )
    expect(html).toContain('no changes')
    expect(html).toContain('Nothing was changed — each mark below says why.')
  })

  it('draws the accordion closed by default and open for a row in openLedgers', () => {
    const closed = renderSession(session({ sent_at: 'x', status: 'done', changed: 1, ledger }), opts)
    expect(closed).toContain('aria-expanded="false"')
    expect(closed).toContain('<ul class="marks" hidden>')
    const open = renderSession(
      session({ sent_at: 'x', status: 'done', changed: 1, ledger }),
      { ...opts, openLedgers: new Set(['bld_1']) },
    )
    expect(open).toContain('aria-expanded="true"')
    expect(open).toContain('<ul class="marks">')
    // And only the row that was opened — the set is per session id.
    const other = renderSession(
      session({ id: 'bld_2', sent_at: 'x', status: 'done', changed: 1, ledger }),
      { ...opts, openLedgers: new Set(['bld_1']) },
    )
    expect(other).toContain('aria-expanded="false"')
  })
})

/**
 * A SENT ROW'S MARKS STAY REACHABLE AFTER A NEW SESSION STARTS. The renew flow only ever
 * ADDS a row; this pins that a list holding a fresh draft above a sent build still renders
 * the sent build's accordion ledger and its See-the-build link — the archive stays
 * clickable.
 */
describe('the archive after a renew', () => {
  it('keeps the sent row`s ledger and link beside the fresh draft row', () => {
    const sent = session({
      id: 'bld_srv',
      created_at: '2026-08-24T09:00:00.000Z',
      sent_at: '2026-08-24T09:05:00.000Z',
      status: 'done',
      project_id: 7,
      run_id: 41,
      changed: 1,
      pr_url: 'https://github.com/x/pull/9',
      ledger: [
        { key: 'm1', mode: 'pick', label: 'Widen the card', outcome: 'changed', reason: '', commit: 'abc123' },
      ],
    })
    const fresh = session({ id: 'bld_2', created_at: '2026-08-24T11:00:00.000Z', marks: 0 })
    const html = renderAllSessions([sent, fresh], { ...opts, openLedgers: new Set(['bld_srv']) })
    expect(html).toContain('data-session="bld_srv"')
    expect(html).toContain('Widen the card')
    expect(html).toContain('data-open="https://github.com/x/pull/9"')
    expect(html).toContain('run=41')
  })
})

/**
 * A LOCAL-PLANE BUILD (desktop project) gets the same ↗ as a cloud one. The web hand-off
 * fires `varic://` at the desktop app, so the link is a right door on either plane — keyed
 * `twin` (the cloud twin's id) so the desktop resolves it to the local project, never
 * `project_id` (desktop ids and cloud ids both count from 1).
 */
describe('a local-plane build gets its ↗, keyed by the cloud twin', () => {
  it('offers the per-row ↗ for a sent local session, keyed twin', () => {
    const html = renderSession(
      session({ sent_at: 'x', status: 'accepted', project_id: 1, local: true }),
      opts,
    )
    expect(html).toContain('Open this build in Varic')
    expect(html).toContain('data-open="http://localhost:5175/open?twin=1&amp;tab=workflows"')
  })

  it('keeps the PR ↗ on a local session', () => {
    const html = renderSession(
      session({ sent_at: 'x', status: 'done', local: true, pr_url: 'https://github.com/o/r/pull/5' }),
      opts,
    )
    expect(html).toContain('Open the pull request')
  })

  it('a cloud session keeps the run ↗ exactly as before', () => {
    const html = renderSession(session({ sent_at: 'x', status: 'accepted', project_id: 1 }), opts)
    expect(html).toContain('Open this build in Varic')
  })
})
