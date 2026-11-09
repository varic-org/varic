import { describe, expect, it } from 'vitest'
import { absentImage, capturedImage } from '../bitmapSource'
import { addMeasureEntry, addRegionEntry } from '../areaEntry'
import { testCapture, testDraft } from '../draftFixture'
import type { AreaEnv } from '../areaEntry'
import type { MeasureMark } from '../measureMarks'

const env: AreaEnv = { dpr: 2, zoom: 1, scroll: { x: 0, y: 240 } }

const gap: MeasureMark = {
  kind: 'gap',
  axis: 'y',
  distance: 16,
  other: 0,
  rect: { x: 0, y: 40, w: 100, h: 16 },
  from: '.plan',
  to: '.plan',
  label: '16px',
}

describe('addMeasureEntry', () => {
  it("sends mode 'measure' — the wire vocabulary the backend already knows", () => {
    const entry = addMeasureEntry(testDraft(), {
      marks: [gap],
      targets: [],
      disposition: 'instruction',
      env,
      caps: {},
    })
    expect(entry.mode).toBe('measure')
    expect(entry.intent.kind).toBe('measure')
  })

  it('labels its units and carries the dpr and zoom the mark was made at', () => {
    const entry = addMeasureEntry(testDraft(), {
      marks: [gap],
      targets: [],
      disposition: 'instruction',
      env: { dpr: 3, zoom: 1.25, scroll: { x: 0, y: 240 } },
      caps: {},
    })
    expect(entry.intent.units).toBe('css-px')
    expect(entry.intent.dpr).toBe(3)
    expect(entry.intent.zoom).toBe(1.25)
    expect(entry.intent.scroll).toEqual({ x: 0, y: 240 })
  })

  it('omits should_be entirely when the designer stated no target value', () => {
    const entry = addMeasureEntry(testDraft(), {
      marks: [gap],
      targets: [],
      disposition: 'instruction',
      env,
      caps: {},
    })
    expect('should_be' in entry.intent).toBe(false)
  })

  it('carries the stepper result when there is one', () => {
    const entry = addMeasureEntry(testDraft(), {
      marks: [gap],
      targets: [],
      disposition: 'instruction',
      change: { kind: 'style', property: 'gap', from: '16px', to: '24px', delta: 8 },
      env,
      caps: {},
    })
    expect(entry.intent.should_be).toEqual({
      kind: 'style',
      property: 'gap',
      from: '16px',
      to: '24px',
      delta: 8,
    })
  })

  it('interns both measured elements as ONE target each, through the shared path', () => {
    const draft = testDraft()
    const entry = addMeasureEntry(draft, {
      marks: [gap],
      targets: [testCapture('.a'), testCapture('.b')],
      disposition: 'instruction',
      env,
      caps: {},
    })
    expect(entry.targets).toHaveLength(2)
    expect(draft.targets.size).toBe(2)
  })

  it('deduplicates an element already picked, rather than capturing it twice', () => {
    const draft = testDraft()
    addMeasureEntry(draft, { marks: [gap], targets: [testCapture('.a')], disposition: 'note', env, caps: {} })
    const second = addMeasureEntry(draft, {
      marks: [gap],
      targets: [testCapture('.a')],
      disposition: 'note',
      env,
      caps: {},
    })
    expect(draft.targets.size).toBe(1)
    expect(second.targets).toEqual([...draft.targets.keys()])
  })
})

const NO_SHOT = 'the region was off screen when the screenshot was taken'
const CROP = capturedImage({ asset_id: 'as_1', media_type: 'image/webp', w: 636, h: 284, bytes: 41_000 })

describe('addRegionEntry', () => {
  it('carries the crop it was given', () => {
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 10, y: 20, w: 318, h: 142 },
      targets: [testCapture('canvas#usage-chart')],
      elementsFound: 1,
      elementsRanked: [],
      image: CROP,
      disposition: 'instruction',
      env,
      caps: {},
    })
    expect(entry.intent.image).toEqual(CROP)
    // No delivery state to carry: upload-first means an asset_id on an entry already
    // resolves to stored bytes.
    expect('delivery' in (entry.intent.image as object)).toBe(false)
  })

  it('states an absent picture with its reason rather than an empty asset id', () => {
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 0, y: 0, w: 100, h: 100 },
      targets: [],
      elementsFound: 0,
      elementsRanked: [],
      image: absentImage(NO_SHOT),
      disposition: 'note',
      env,
      caps: {},
    })
    expect(entry.intent.image).toEqual({ available: false, reason: NO_SHOT })
    expect(JSON.stringify(entry.intent)).not.toContain('asset_id')
  })

  it('never puts image BYTES in the entry — the packet is capped at 1 MiB', () => {
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 0, y: 0, w: 100, h: 100 },
      targets: [],
      elementsFound: 0,
      elementsRanked: [],
      image: CROP,
      disposition: 'note',
      env,
      caps: {},
    })
    expect(JSON.stringify(entry.intent)).not.toContain('data:')
    expect(JSON.stringify(entry.intent).length).toBeLessThan(1000)
  })

  it('reports what it found separately from what it kept, so a cap is visible', () => {
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 0, y: 0, w: 100, h: 100 },
      targets: [testCapture('.a'), testCapture('.b')],
      elementsFound: 31,
      elementsRanked: [],
      image: absentImage(NO_SHOT),
      disposition: 'instruction',
      env,
      caps: { elements_truncated: true, elements_dropped_count: 29 },
    })
    expect(entry.intent.elements_found).toBe(31)
    expect(entry.intent.elements_captured).toBe(2)
    expect(entry.intent.caps).toEqual({ elements_truncated: true, elements_dropped_count: 29 })
  })

  it('ships per-element coverage beside the counts, in target order — the salience the flat list lacked', () => {
    // The reported run: 'change background to white' on a box around a button repainted
    // the PAGE, because nothing said which of three elements the box actually wrapped.
    const wrapped = { label: 'a.block', box_coverage: 0.81, self_coverage: 1 }
    const container = { label: 'main.min-h-screen', box_coverage: 1, self_coverage: 0.02 }
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 100, y: 100, w: 200, h: 100 },
      targets: [testCapture('a.block'), testCapture('main.min-h-screen')],
      elementsFound: 2,
      elementsRanked: [wrapped, container],
      image: absentImage(NO_SHOT),
      disposition: 'instruction',
      env,
      caps: {},
    })
    expect(entry.intent.elements_ranked).toEqual([wrapped, container])
  })

  it('records the disposition it was given — an empty region defaults to note', () => {
    const entry = addRegionEntry(testDraft(), {
      rect: { x: 0, y: 0, w: 100, h: 100 },
      targets: [],
      elementsFound: 0,
      elementsRanked: [],
      image: absentImage(NO_SHOT),
      disposition: 'note',
      note: 'the bars are too thin',
      env,
      caps: {},
    })
    expect(entry.intent.disposition).toBe('note')
    expect(entry.note).toBe('the bars are too thin')
  })
})
