import { addDevtoolsEntry, addRevertedEntry } from '../devtoolsEntry'
import { createDraft } from '../../packet/packetDraft'
import { describe, expect, it } from 'vitest'
import { diffDeclarations } from '../declarationDiff'
import { scopeSignalOf } from '../scopeSignal'
import { steerFor } from '../stylingSystem'
import type { PacketDraft } from '../../packet/packetDraft'
import type { TargetCapture } from '../../types/target'

function draftFor(): PacketDraft {
  let n = 0
  return createDraft({
    site: { origin: 'https://app.example', branch: 'main', branch_source: 'default' },
    page: { url: '', path: '', query: {}, title: '', referrer: '', lang: 'en' },
    environment: {
      viewport: { w: 1, h: 1 }, dpr: 1, zoom: 1, units: 'css-px', color_scheme: 'light',
      prefers_reduced_motion: false, user_agent: 't', captured_at: '2026-08-21T00:00:00Z',
    },
    clock: { now: () => '2026-08-21T00:00:00Z', nextId: (p) => `${p}_${n++}` },
  })
}

const capture = (id: string): TargetCapture => ({
  selectors: { css: `#${id}`, css_stable: `#${id}` },
  identity: { tag: 'div', id, classes: [], attributes: {} },
  text: { own: '', full: '', normalized: '', truncated: false },
  geometry: { rect: { x: 0, y: 0, w: 1, h: 1 }, scroll: { x: 0, y: 0 }, in_viewport: true },
  computed: {},
  matched_rules: [],
  ancestors: [],
  siblings: { index: 0, count: 1, same_shape: false },
})

const inlineScope = scopeSignalOf({ source: 'inline', matched_count: 1, captured_count: 1 })

describe('the devtools entry', () => {
  it('goes on the wire as devtools_capture', () => {
    const draft = draftFor()
    const entry = addDevtoolsEntry(draft, {
      signature: 'inline||#a',
      selector: '#a',
      diff: diffDeclarations({}, { padding: '24px' }),
      blast: { matched_count: 1, captures: [capture('a')], truncated: false, dropped: 0, unqueryable: false },
      scope: inlineScope,
      steering: steerFor('unknown', inlineScope),
    })
    expect(entry.mode).toBe('devtools_capture')
  })

  it('records WHICH observation answered local-vs-global, not just the answer', () => {
    const draft = draftFor()
    const entry = addDevtoolsEntry(draft, {
      signature: 'inline||#a',
      selector: '#a',
      diff: diffDeclarations({ padding: '16px' }, { padding: '24px' }),
      blast: { matched_count: 1, captures: [capture('a')], truncated: false, dropped: 0, unqueryable: false },
      scope: inlineScope,
      steering: steerFor('unknown', inlineScope),
    })
    expect(entry.intent.scope).toMatchObject({
      observed: 'inline_style_changed',
      applies_to: 'one',
      verdict: 'this_element_only',
    })
  })

  it('carries the steer AND whether anything actually told it the styling system', () => {
    const draft = draftFor()
    const wide = scopeSignalOf({ source: 'rule', matched_count: 400, captured_count: 8 })
    const informed = addDevtoolsEntry(draft, {
      signature: 'rule||a.css||.p-5||0',
      selector: '.p-5',
      sheet: 'a.css',
      diff: diffDeclarations({ padding: '1.25rem' }, { padding: '1.75rem' }),
      blast: { matched_count: 400, captures: [capture('a')], truncated: true, dropped: 392, unqueryable: false },
      scope: wide,
      steering: steerFor('tailwind', wide),
    })
    expect(informed.intent.styling_system).toMatchObject({
      system: 'tailwind',
      informed: true,
      steer: 'prefer_element_style',
    })
    const guessed = addDevtoolsEntry(draft, {
      signature: 'rule||a.css||.plan||0',
      selector: '.plan',
      sheet: 'a.css',
      diff: diffDeclarations({ padding: '1rem' }, { padding: '2rem' }),
      blast: { matched_count: 400, captures: [], truncated: true, dropped: 400, unqueryable: false },
      scope: wide,
      steering: steerFor('unknown', wide),
    })
    // The resolver must be able to tell a steer that KNEW from a steer that defaulted.
    expect(guessed.intent.styling_system).toMatchObject({ system: 'unknown', informed: false })
  })

  it('keeps the authored declarations first and the expansion beside them', () => {
    const draft = draftFor()
    const entry = addDevtoolsEntry(draft, {
      signature: 'rule||a.css||.plan||0',
      selector: '.plan',
      sheet: 'a.css',
      diff: diffDeclarations({ padding: '21px 19px' }, { padding: '28px 22px' }),
      blast: { matched_count: 1, captures: [capture('a')], truncated: false, dropped: 0, unqueryable: false },
      scope: scopeSignalOf({ source: 'rule', matched_count: 1, captured_count: 1 }),
      steering: steerFor('plain', scopeSignalOf({ source: 'rule', matched_count: 1, captured_count: 1 })),
    })
    expect(entry.intent.properties).toEqual(['padding'])
    expect(entry.intent.summary).toEqual(['padding 21px 19px -> 28px 22px'])
    expect((entry.intent.effective as unknown[]).length).toBeGreaterThan(1)
  })

  it('marks a tombstone as reverted rather than as an empty capture', () => {
    const draft = draftFor()
    const entry = addRevertedEntry(draft, {
      signature: 'rule||a.css||.plan||0',
      selector: '.plan',
      supersedes: 'e_9',
      source: 'rule',
    })
    expect(entry.intent.reverted).toBe(true)
    expect(entry.supersedes).toBe('e_9')
    expect(entry.intent.declarations).toEqual([])
  })
})
