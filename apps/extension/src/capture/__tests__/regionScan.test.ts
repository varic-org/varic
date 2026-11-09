import { describe, expect, it } from 'vitest'
import { REGION_ELEMENT_CAP, captureRankedTargets, describeElements, scanRegion } from '../regionScan'
import { testCapture } from '../draftFixture'

interface FakeEl {
  tagName: string
  className: string
  __attrs: Record<string, string>
  getAttribute(name: string): string | null
  getBoundingClientRect(): DOMRect
  contains(other: FakeEl): boolean
}

function fake(tag: string, rect: [number, number, number, number], attrs: Record<string, string> = {}): FakeEl {
  const [x, y, w, h] = rect
  const el: FakeEl = {
    tagName: tag.toUpperCase(),
    className: attrs.class ?? '',
    __attrs: attrs,
    getAttribute: (name) => (name in attrs ? attrs[name] : null),
    getBoundingClientRect: () =>
      ({ x, y, width: w, height: h, top: y, left: x, right: x + w, bottom: y + h }) as DOMRect,
    contains: (other) => other === el,
  }
  return el
}

function doc(elements: FakeEl[]): Document {
  return { querySelectorAll: () => elements } as unknown as Document
}

describe('scanRegion', () => {
  const chart = fake('canvas', [110, 110, 80, 40], { id: 'usage-chart' })
  const heading = fake('h3', [110, 105, 60, 20])
  const section = fake('section', [0, 0, 1000, 1000], { class: 'usage' })
  const away = fake('div', [900, 900, 50, 50])
  const html = fake('html', [0, 0, 1000, 1000])
  const body = fake('body', [0, 0, 1000, 1000])
  const region = { x: 100, y: 100, w: 200, h: 100 }

  it('keeps only what the box crosses, best fit first', () => {
    const scan = scanRegion(region, { doc: doc([html, body, section, heading, chart, away]) })
    expect(describeElements(scan.elements.map((r) => r.element))).toEqual([
      'canvas#usage-chart',
      'h3',
      'section.usage',
    ])
  })

  it('carries each element WITH its coverage, so salience survives into the packet', () => {
    const scan = scanRegion(region, { doc: doc([section, chart]) })
    // The chart is mostly what the box is about; the section merely contains the box.
    expect(scan.elements[0]).toMatchObject({ boxCoverage: 0.16, selfCoverage: 1 })
    expect(scan.elements[1]).toMatchObject({ boxCoverage: 1, selfCoverage: 0.02 })
  })

  it('never lets html and body eat the cap — they intersect every region on every page', () => {
    const scan = scanRegion(region, { doc: doc([html, body, chart]) })
    expect(describeElements(scan.elements.map((r) => r.element))).toEqual(['canvas#usage-chart'])
    expect(scan.found).toBe(1)
  })

  it('excludes our own overlay, which is never evidence about the customer page', () => {
    const ours = fake('varic-pointer', [100, 100, 50, 50])
    const scan = scanRegion(region, { doc: doc([ours, chart]), exclude: ours as unknown as Element })
    expect(describeElements(scan.elements.map((r) => r.element))).toEqual(['canvas#usage-chart'])
  })

  it('reports an empty region honestly rather than as a failure', () => {
    const scan = scanRegion({ x: 5000, y: 5000, w: 50, h: 50 }, { doc: doc([section, chart]) })
    expect(scan.elements).toEqual([])
    expect(scan.found).toBe(0)
    expect(scan.truncated).toBe(false)
  })

  it('caps the list and says how many it dropped', () => {
    const many = Array.from({ length: REGION_ELEMENT_CAP + 5 }, (_, i) =>
      fake('div', [110 + i, 110, 10, 10], { class: `c${i}` }),
    )
    const scan = scanRegion(region, { doc: doc(many) })
    expect(scan.elements).toHaveLength(REGION_ELEMENT_CAP)
    expect(scan.found).toBe(REGION_ELEMENT_CAP + 5)
    expect(scan.truncated).toBe(true)
    expect(scan.dropped).toBe(5)
  })

  it('says when the walk itself stopped early, so a short list is not read as the whole page', () => {
    const many = Array.from({ length: 30 }, (_, i) => fake('div', [110, 110 + i, 10, 10]))
    const scan = scanRegion(region, { doc: doc(many), scanCap: 10 })
    expect(scan.scanIncomplete).toBe(true)
  })
})

describe('captureRankedTargets', () => {
  const ranked = (el: FakeEl, boxCoverage: number, selfCoverage: number) => ({
    element: el as unknown as Element,
    boxCoverage,
    selfCoverage,
  })
  const button = fake('a', [110, 105, 180, 90], { class: 'block w-full bg-red-500' })
  const caption = fake('p', [90, 110, 40, 20], { class: 'text-gray-500' })
  const main = fake('main', [0, 0, 1000, 1000], { class: 'min-h-screen' })

  it('keeps targets and elements_ranked in LOCKSTEP, best fit first', () => {
    const out = captureRankedTargets(
      [ranked(button, 0.81, 1), ranked(caption, 0.03, 0.75), ranked(main, 1, 0.02)],
      () => testCapture('.x'),
    )
    expect(out.targets).toHaveLength(3)
    expect(out.elementsRanked).toEqual([
      { label: 'a.block', box_coverage: 0.81, self_coverage: 1 },
      { label: 'p.text-gray-500', box_coverage: 0.03, self_coverage: 0.75 },
      { label: 'main.min-h-screen', box_coverage: 1, self_coverage: 0.02 },
    ])
    expect(out.failed).toBe(0)
  })

  it('a capture failure drops the element from BOTH lists, keeping them aligned', () => {
    const out = captureRankedTargets(
      [ranked(button, 0.81, 1), ranked(caption, 0.03, 0.75), ranked(main, 1, 0.02)],
      (element) => {
        if (element === (caption as unknown as Element)) throw new Error('detached')
        return testCapture('.x')
      },
    )
    expect(out.targets).toHaveLength(2)
    expect(out.elementsRanked.map((r) => r.label)).toEqual(['a.block', 'main.min-h-screen'])
    expect(out.failed).toBe(1)
  })

  it('captures nothing from an empty scan and says so quietly', () => {
    expect(captureRankedTargets([], () => testCapture('.x'))).toEqual({
      targets: [],
      elementsRanked: [],
      failed: 0,
    })
  })
})

describe('describeElements', () => {
  it('prefers an id, then a first class, then the bare tag', () => {
    expect(
      describeElements([
        fake('canvas', [0, 0, 1, 1], { id: 'chart' }),
        fake('section', [0, 0, 1, 1], { class: 'usage wide' }),
        fake('h3', [0, 0, 1, 1]),
      ] as unknown as Element[]),
    ).toEqual(['canvas#chart', 'section.usage', 'h3'])
  })
})
