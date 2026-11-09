import { describe, expect, it } from 'vitest'
import { asElement, fake, flatten } from '../fakeDom'
import {
  needsScopeQuestion,
  ordinal,
  rectsMatch,
  resolveCandidate,
  shapeSignature,
  siblingGroup,
} from '../elementWalk'

const box = (x: number, y: number, w: number, h: number) => ({ x, y, w, h })

describe('rectsMatch', () => {
  it('tolerates a sub-pixel difference — a 0.4px rounding error is not a different box', () => {
    expect(rectsMatch(
      { left: 0, top: 0, right: 100, bottom: 40, width: 100, height: 40 },
      { left: 0.4, top: 0, right: 100.2, bottom: 40, width: 99.8, height: 40 },
    )).toBe(true)
  })

  it('does not tolerate a real difference', () => {
    expect(rectsMatch(
      { left: 0, top: 0, right: 100, bottom: 40, width: 100, height: 40 },
      { left: 0, top: 0, right: 112, bottom: 40, width: 112, height: 40 },
    )).toBe(false)
  })
})

describe('resolveCandidate', () => {
  it('climbs out of nested wrappers to the element the designer sees', () => {
    // button > span > span, all exactly the same box: the designer clicked the button.
    const root = fake({
      tag: 'div',
      rect: box(0, 0, 400, 200),
      children: [
        {
          tag: 'button',
          classes: ['cta'],
          rect: box(10, 10, 120, 40),
          children: [
            {
              tag: 'span',
              rect: box(10, 10, 120, 40),
              children: [{ tag: 'span', rect: box(10, 10, 120, 40), text: 'Get started' }],
            },
          ],
        },
      ],
    })
    const inner = flatten(root)[3]
    expect(inner.tagName).toBe('SPAN')
    expect(resolveCandidate(asElement(inner)).tagName).toBe('BUTTON')
  })

  it('stops at the first ancestor that adds visible area of its own', () => {
    const root = fake({
      tag: 'section',
      rect: box(0, 0, 400, 300),
      children: [{ tag: 'div', rect: box(0, 0, 400, 60), children: [{ tag: 'h1', rect: box(0, 0, 400, 60) }] }],
    })
    const h1 = flatten(root)[2]
    expect(resolveCandidate(asElement(h1)).tagName).toBe('DIV')
  })

  it('climbs out of an element too small to have been aimed at', () => {
    const root = fake({
      tag: 'a',
      rect: box(0, 0, 60, 24),
      children: [{ tag: 'i', rect: box(2, 2, 6, 6) }, { tag: 'span', rect: box(12, 2, 40, 20) }],
    })
    const icon = flatten(root)[1]
    expect(resolveCandidate(asElement(icon)).tagName).toBe('A')
  })

  it('Alt takes the literal hit, which is the whole point of the escape hatch', () => {
    const root = fake({
      tag: 'button',
      rect: box(0, 0, 120, 40),
      children: [{ tag: 'span', rect: box(0, 0, 120, 40) }],
    })
    const span = flatten(root)[1]
    expect(resolveCandidate(asElement(span), { literal: true }).tagName).toBe('SPAN')
  })

  it('never climbs past stopAt', () => {
    const root = fake({
      tag: 'body',
      rect: box(0, 0, 400, 300),
      children: [{ tag: 'div', rect: box(0, 0, 400, 300), children: [{ tag: 'p', rect: box(0, 0, 400, 300) }] }],
    })
    const p = flatten(root)[2]
    const stopped = resolveCandidate(asElement(p), { stopAt: asElement(root.children[0]) })
    expect(stopped.tagName).toBe('P')
  })
})

describe('shapeSignature', () => {
  it('is order-insensitive, so an added state class does not break the group', () => {
    const a = fake({ tag: 'div', classes: ['card', 'is-open'] })
    const b = fake({ tag: 'div', classes: ['is-open', 'card'] })
    expect(shapeSignature(asElement(a))).toBe(shapeSignature(asElement(b)))
  })

  it('separates different tags with identical classes', () => {
    const a = fake({ tag: 'div', classes: ['card'] })
    const b = fake({ tag: 'section', classes: ['card'] })
    expect(shapeSignature(asElement(a))).not.toBe(shapeSignature(asElement(b)))
  })
})

describe('siblingGroup', () => {
  const grid = fake({
    tag: 'div',
    children: [
      { tag: 'div', classes: ['plan'] },
      { tag: 'div', classes: ['plan'] },
      { tag: 'div', classes: ['plan'] },
      { tag: 'p', classes: ['note'] },
    ],
  })

  it('counts only the same-shape siblings — the number in the copy is the blast radius', () => {
    const second = grid.children[1]
    const group = siblingGroup(asElement(second))
    expect(group.count).toBe(3)
    expect(group.index).toBe(1)
    expect(group.same_shape).toBe(true)
    expect(group.elements).toHaveLength(3)
  })

  it('does not ask the question for a lone element', () => {
    const note = grid.children[3]
    const group = siblingGroup(asElement(note))
    expect(group.count).toBe(1)
    expect(group.same_shape).toBe(false)
    expect(needsScopeQuestion(group)).toBe(false)
  })

  it('does not ask the question when the siblings differ in shape', () => {
    const mixed = fake({
      tag: 'nav',
      children: [{ tag: 'a', classes: ['link'] }, { tag: 'a', classes: ['link', 'link--cta'] }],
    })
    expect(needsScopeQuestion(siblingGroup(asElement(mixed.children[0])))).toBe(false)
  })

  it('survives an element with no parent', () => {
    expect(siblingGroup(asElement(fake({ tag: 'html' }))).count).toBe(1)
  })
})

describe('ordinal', () => {
  it('reads the way the popover sentence needs it to', () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22].map(ordinal)).toEqual([
      '1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd',
    ])
  })
})
