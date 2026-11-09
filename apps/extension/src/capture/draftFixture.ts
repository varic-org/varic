import { createDraft } from '../packet/packetDraft'
import type { DraftClock, PacketDraft } from '../packet/packetDraft'
import type { TargetCapture } from '../types/target'

/**
 * TEST FIXTURE ONLY — no entry point reaches this file, so esbuild never emits it. Same
 * rationale as `fakeDom.ts`: the packet builders are decided by our code over a handful of
 * fields, and a deterministic clock is what makes their output assertable at all.
 */
export function testDraft(): PacketDraft {
  let n = 0
  const clock: DraftClock = {
    now: () => '2026-08-21T09:00:00.000Z',
    nextId: (prefix) => `${prefix}_${++n}`,
  }
  return createDraft({
    clock,
    site: { origin: 'https://app.customer.com', branch: 'main', branch_source: 'default' },
    page: {
      url: 'https://app.customer.com/usage',
      path: '/usage',
      query: {},
      title: 'Usage',
      referrer: '',
      lang: 'en',
    },
    environment: {
      viewport: { w: 1440, h: 900 },
      dpr: 2,
      zoom: 1,
      units: 'css-px',
      color_scheme: 'light',
      prefers_reduced_motion: false,
      user_agent: 'test',
      captured_at: '2026-08-21T09:00:00.000Z',
    },
  })
}

export function testCapture(selector: string, over: Partial<TargetCapture> = {}): TargetCapture {
  return {
    selectors: { css: selector, css_stable: selector },
    identity: { tag: 'div', id: '', classes: [], attributes: {} },
    text: { own: '', full: '', normalized: '', truncated: false },
    geometry: { rect: { x: 0, y: 0, w: 10, h: 10 }, scroll: { x: 0, y: 0 }, in_viewport: true },
    computed: {},
    matched_rules: [],
    ancestors: [],
    siblings: { index: 0, count: 1, same_shape: false },
    ...over,
  }
}
