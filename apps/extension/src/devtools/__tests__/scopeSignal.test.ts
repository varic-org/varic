import { WIDE_MATCH_THRESHOLD, scopeSignalOf, wideScopeWarning } from '../scopeSignal'
import { describe, expect, it } from 'vitest'
import { steerFor } from '../stylingSystem'

describe('the free local-vs-global signal (§6.5)', () => {
  it('an inline edit means THIS ELEMENT ONLY, and asks no scope question', () => {
    const signal = scopeSignalOf({ source: 'inline', matched_count: 1, captured_count: 1 })
    expect(signal.verdict).toBe('this_element_only')
    expect(signal.applies_to).toBe('one')
    expect(signal.summary).toBe('inline · 1 element')
  })

  it('a rule edit means SHARED, and the match count says how shared', () => {
    const signal = scopeSignalOf({ source: 'rule', matched_count: 3, captured_count: 3 })
    expect(signal.verdict).toBe('shared_small')
    // Editing a rule IS "change all of them"; the default follows the act the designer took.
    expect(signal.applies_to).toBe('all')
    expect(signal.summary).toBe('rule · 3 elements')
  })

  it('singularises a rule that matched exactly one element', () => {
    expect(scopeSignalOf({ source: 'rule', matched_count: 1, captured_count: 1 }).summary)
      .toBe('rule · 1 element')
  })

  it('escalates to wide at the threshold and warns with the real number', () => {
    const signal = scopeSignalOf({
      source: 'rule',
      matched_count: WIDE_MATCH_THRESHOLD,
      captured_count: 8,
    })
    expect(signal.verdict).toBe('shared_wide')
    expect(wideScopeWarning(signal)).toContain(`${WIDE_MATCH_THRESHOLD} elements`)
  })

  it('says nothing when there is nothing worth saying', () => {
    expect(wideScopeWarning(scopeSignalOf({ source: 'rule', matched_count: 2, captured_count: 2 })))
      .toBeNull()
  })

  it('reports how many of the matches the packet actually carries', () => {
    const signal = scopeSignalOf({ source: 'rule', matched_count: 400, captured_count: 8 })
    expect(signal.matched_count).toBe(400)
    expect(signal.captured_count).toBe(8)
  })
})

describe('styling-system steering (§6.7)', () => {
  const wide = scopeSignalOf({ source: 'rule', matched_count: 400, captured_count: 8 })
  const narrow = scopeSignalOf({ source: 'rule', matched_count: 3, captured_count: 3 })
  const inline = scopeSignalOf({ source: 'inline', matched_count: 1, captured_count: 1 })

  it('steers a Tailwind rule edit to element.style plus a class swap', () => {
    const steering = steerFor('tailwind', narrow)
    expect(steering.steer).toBe('prefer_element_style')
    expect(steering.warning).toContain('put a different class on this element')
    expect(steering.selector_value).toBe('utility')
  })

  it('steers Tailwind even when the rule looks narrow on THIS page', () => {
    // `.p-5` may match three elements on the page in front of the designer and four hundred
    // across the app. The page's match count cannot see that; the styling system can.
    expect(steerFor('tailwind', narrow).steer).toBe('prefer_element_style')
  })

  it('never steers an inline edit — it is the safe path in every system', () => {
    expect(steerFor('tailwind', inline).warning).toBeNull()
    expect(steerFor('css_in_js', inline).warning).toBeNull()
  })

  it('defaults to the SAFE behaviour when nothing told it the system', () => {
    const steering = steerFor('unknown', wide)
    expect(steering.steer).toBe('rule_edit_is_wide')
    expect(steering.warning).toContain('400 elements')
    // And it never claims to know: the entry records that the steer was uninformed.
    expect(steering.selector_value).toBe('unknown')
  })

  it('stays quiet on a narrow rule in an unknown project rather than crying wolf', () => {
    expect(steerFor('unknown', narrow).warning).toBeNull()
  })

  it('rates selector value per system — this is what the resolver greps with', () => {
    expect(steerFor('plain', narrow).selector_value).toBe('literal')
    expect(steerFor('css_modules', narrow).selector_value).toBe('hashed')
    expect(steerFor('css_in_js', narrow).selector_value).toBe('opaque')
  })

  it('warns that a css-in-js class name means nothing in the source', () => {
    expect(steerFor('css_in_js', narrow).warning).toContain('generated and means')
  })
})
