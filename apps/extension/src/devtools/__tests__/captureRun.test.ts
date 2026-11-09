import { PENDING_MESSAGE, CAPTURE_PENDING_MESSAGE } from '../baseline'
import { activeEntries, createDraft, toPacket } from '../../packet/packetDraft'
import { describe, expect, it } from 'vitest'
import { fakeStyle } from '../fakeCssom'
import { runCapture } from '../captureRun'
import { startRecording } from '../recordingSession'
import type { PacketDraft } from '../../packet/packetDraft'

/**
 * A page whose CSS the test can edit between captures, the way a designer edits it in the
 * Styles pane. One mutable declaration map, read live by the fake CSSOM — so the two snapshots
 * are two states of the SAME page rather than two unrelated fixtures.
 */
function livePage(declarations: Record<string, string>) {
  const state = { declarations, elements: 3 }
  const rule = { selectorText: '.plan', get style() { return fakeStyle(state.declarations) } }
  const rules = Object.assign([rule], { length: 1 })
  // Distinct ids on purpose: three elements a selector cannot tell apart are ONE target by
  // design (`internTarget` dedups on the stable selector), and that would hide the count here.
  const elements = () =>
    Array.from({ length: state.elements }, (_unused, i) => ({
      tagName: 'DIV',
      className: 'plan',
      attributes: [{ name: 'class', value: 'plan' }, { name: 'id', value: `plan-${i}` }],
      childNodes: [],
      children: [],
      parentElement: null,
      textContent: '',
      getAttribute: (name: string) => (name === 'class' ? 'plan' : name === 'id' ? `plan-${i}` : null),
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 10, height: 10 }),
      matches: () => true,
      contains: () => false,
      ownerDocument: null,
    })) as unknown as Element[]
  const doc = {
    styleSheets: Object.assign([{ href: 'a.css', disabled: false, get cssRules() { return rules } }], { length: 1 }),
    querySelectorAll: () => {
      const list = elements()
      return Object.assign(list, { length: list.length })
    },
  } as unknown as Document
  const view = {
    document: doc,
    getComputedStyle: () => fakeStyle({}),
    scrollX: 0,
    scrollY: 0,
    innerWidth: 1200,
    innerHeight: 800,
  } as unknown as Window
  return { state, doc, view, deps: { doc, view, yieldFrame: async () => {}, now: () => 0 } }
}

function draftFor(): PacketDraft {
  let n = 0
  return createDraft({
    site: { origin: 'https://app.example', branch: 'main', branch_source: 'default' },
    page: { url: '', path: '', query: {}, title: '', referrer: '', lang: 'en' },
    environment: {
      viewport: { w: 1200, h: 800 },
      dpr: 1,
      zoom: 1,
      units: 'css-px',
      color_scheme: 'light',
      prefers_reduced_motion: false,
      user_agent: 'test',
      captured_at: '2026-08-21T00:00:00Z',
    },
    clock: { now: () => '2026-08-21T00:00:00Z', nextId: (prefix) => `${prefix}_${n++}` },
  })
}

describe('a recording, end to end', () => {
  it('turns a rule edit into one entry carrying the authored change and the blast radius', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)
    page.state.declarations = { padding: '24px' }
    const outcome = await runCapture(session, draft, () => {}, page.deps)

    expect(outcome.changes).toHaveLength(1)
    const intent = outcome.changes[0].intent
    expect(intent.kind).toBe('style_diff')
    expect(intent.declarations).toEqual([
      { property: 'padding', kind: 'changed', from: '16px', to: '24px' },
    ])
    expect(intent.scope).toMatchObject({ matched_count: 3, observed: 'rule_changed', applies_to: 'all' })
    // §6.3: the affected elements are real targets in the packet's top-level map, by id.
    expect(outcome.changes[0].targets).toHaveLength(3)
    expect(Object.keys(toPacket(draft).targets)).toHaveLength(3)
  })

  it('shows a pending state BEFORE the sweep, on both Start and Capture', async () => {
    const page = livePage({ padding: '16px' })
    const seen: string[] = []
    const order: string[] = []
    const deps = {
      ...page.deps,
      yieldFrame: async () => {
        order.push('yield')
      },
      now: () => {
        order.push('sweep')
        return 0
      },
    }
    const session = await startRecording((m) => seen.push(m), deps)
    await runCapture(session, draftFor(), (m) => seen.push(m), deps)
    expect(seen).toEqual([PENDING_MESSAGE, CAPTURE_PENDING_MESSAGE])
    // The 780ms freeze on a slow machine has to land AFTER the explanation, not before it.
    expect(order[0]).toBe('yield')
    expect(order[1]).toBe('sweep')
  })

  /**
   * THE SCREENSHOT IS OF THE PAGE, NOT OF US. The pending toast used to go up one frame
   * BEFORE the shot, so every baseline and every after-frame had "Reading what changed…"
   * in it, and the pixel witness compared our own chrome with our own chrome.
   */
  it('takes the screenshot BEFORE it raises the pending toast, on both Start and Capture', async () => {
    const page = livePage({ padding: '16px' })
    const order: string[] = []
    const deps = {
      ...page.deps,
      shot: async () => {
        order.push('shot')
        return null
      },
      yieldFrame: async () => {
        order.push('yield')
      },
    }
    const session = await startRecording((m) => order.push(`toast:${m}`), deps)
    await runCapture(session, draftFor(), (m) => order.push(`toast:${m}`), deps)
    expect(order).toEqual([
      'shot',
      `toast:${PENDING_MESSAGE}`,
      'yield',
      'shot',
      `toast:${CAPTURE_PENDING_MESSAGE}`,
      'yield',
    ])
  })

  it('does not count the screenshot in the sweep time — it waits in a queue, it does not block the page', async () => {
    const page = livePage({ padding: '16px' })
    let clock = 0
    const session = await startRecording(() => undefined, {
      ...page.deps,
      now: () => clock,
      shot: async () => {
        clock += 700
        return null
      },
    })
    expect(session.baseline.ms).toBe(0)
    expect(session.baseline.taken_at).toBe(700)
  })

  it('always diffs against the ORIGINAL baseline (§6.4), never the last capture', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)

    page.state.declarations = { padding: '20px' }
    const first = await runCapture(session, draft, () => {}, page.deps)
    expect(first.changes[0].intent.declarations).toEqual([
      { property: 'padding', kind: 'changed', from: '16px', to: '20px' },
    ])

    page.state.declarations = { padding: '24px' }
    const second = await runCapture(session, draft, () => {}, page.deps)
    // NOT 20 -> 24. A chain of deltas produces commits that undo each other.
    expect(second.changes[0].intent.declarations).toEqual([
      { property: 'padding', kind: 'changed', from: '16px', to: '24px' },
    ])
    expect(second.changes[0].supersedes).toBe(first.changes[0].entry_id)
  })

  it('leaves exactly one active entry after three captures of the same rule', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)
    for (const value of ['20px', '24px', '22px']) {
      page.state.declarations = { padding: value }
      await runCapture(session, draft, () => {}, page.deps)
    }
    const packet = toPacket(draft)
    // Three captures of one rule: one live, two superseded. Envelope 2 splits them, so
    // `entries` already answers "what is in this build".
    expect(packet.entries).toHaveLength(1)
    expect(packet.superseded).toHaveLength(2)
    const active = activeEntries(packet)
    expect(active).toHaveLength(1)
    expect(active[0].intent.declarations).toEqual([
      { property: 'padding', kind: 'changed', from: '16px', to: '22px' },
    ])
  })

  it('retires a change the designer put back, instead of leaving it live', async () => {
    // Without a tombstone the first entry stays unsuperseded and the pull request changes a
    // value the designer deliberately restored.
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)
    page.state.declarations = { padding: '24px' }
    await runCapture(session, draft, () => {}, page.deps)

    page.state.declarations = { padding: '16px' }
    const second = await runCapture(session, draft, () => {}, page.deps)
    expect(second.changes).toEqual([])
    expect(second.verdict.kind).toBe('nothing_changed')

    const active = activeEntries(toPacket(draft))
    expect(active).toHaveLength(1)
    expect(active[0].intent.reverted).toBe(true)
    expect(active[0].targets).toEqual([])
  })

  /**
   * THE COUNT IS ROWS, NOT SWEEPS. `session.captures` travels to the panel as
   * `state.captures`, which feeds the tooltip's "N captured so far" and the stopped line's
   * "your captured changes stay in the list" / "nothing was captured" split — sentences about
   * rows in the list. A no-op sweep (noisy pages buy them for free) and a sweep that only
   * retired a reverted change leave no rows, so neither counts.
   */
  it('counts only captures that landed changes — no-op and revert-only sweeps do not', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)

    await runCapture(session, draft, () => {}, page.deps)
    expect(session.captures).toBe(0)

    page.state.declarations = { padding: '24px' }
    await runCapture(session, draft, () => {}, page.deps)
    expect(session.captures).toBe(1)

    page.state.declarations = { padding: '16px' }
    await runCapture(session, draft, () => {}, page.deps)
    expect(session.captures).toBe(1)
  })

  it('reports nothing at all when the designer changed nothing', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)
    const outcome = await runCapture(session, draft, () => {}, page.deps)
    expect(outcome.changes).toEqual([])
    expect(toPacket(draft).entries).toEqual([])
    expect(outcome.verdict.kind).toBe('nothing_changed')
  })

  it('warns about an unreadable route when the page moved and the diff came back empty', async () => {
    const page = livePage({ padding: '16px' })
    const session = await startRecording(() => {}, page.deps)
    // A DevTools + rule: the page changes shape, and nothing we can enumerate explains it.
    page.state.elements = 5
    const outcome = await runCapture(session, draftFor(), () => {}, page.deps)
    expect(outcome.verdict.kind).toBe('invisible_route')
    expect(outcome.witness.method).toBe('geometry')
  })
})

describe('caveats reach the packet, not just the toast', () => {
  /**
   * They were computed and shown in the panel, then dropped: `intentOf` never put them on the
   * entry, so the packet — the only thing the resolver and the PR reviewer ever see — described
   * a capture as complete when the run knew it was not. Every entry a run produces carries them.
   */
  it('stamps the run verdict caveats onto every entry it produced', async () => {
    const page = livePage({ padding: '16px' })
    const draft = draftFor()
    const session = await startRecording(() => {}, page.deps)
    page.state.declarations = { padding: '24px' }
    const outcome = await runCapture(session, draft, () => {}, page.deps)

    // The build has no bitmap permission, so a repaint-only change is undetectable and the
    // verdict always says so — this assertion is what makes the rest meaningful.
    expect(outcome.verdict.caveats.length).toBeGreaterThan(0)
    expect(outcome.entries.length).toBeGreaterThan(0)
    for (const entry of outcome.entries) {
      expect((entry.intent as { caveats?: string[] }).caveats).toEqual(outcome.verdict.caveats)
    }
  })
})
