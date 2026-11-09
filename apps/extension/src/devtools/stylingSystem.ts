import type { ScopeSignal } from './scopeSignal'

/**
 * §6.7 — the extension must be TOLD the project's styling system, and steer on it.
 *
 * The failure it prevents: a designer opens DevTools on a Tailwind app, finds the rule that
 * governs the card's padding, edits `.p-5`, and we faithfully report `.p-5 { padding: 1.25rem
 * -> 1.75rem }`. That is a real, correct, authored diff. Applied to the repo it changes every
 * one of the 400 elements using `p-5`, i.e. the entire product. The correct path in a Tailwind
 * repo is `element.style` plus swapping the utility class, and the extension can only know that
 * if something tells it which system the repo uses.
 *
 * ### THE SEAM, and what still has to be fed in
 *
 * Varic already knows the styling system — the rulebook records it per project. Nothing plumbs
 * it to the extension yet: the packet's `site.project_hint` is a hint the backend resolves, and
 * there is no message on the content-script protocol that carries a project's conventions back.
 * WHAT MUST BE BUILT: a worker->content message delivering `{ styling_system }` for the
 * resolved project, populated from the rulebook at sign-in or first build, cached per origin.
 *
 * Until that exists this module is fed `'unknown'`, and `'unknown'` is the SAFE default rather
 * than the optimistic one: it steers on the evidence actually in hand (the match count), which
 * is the same steer Tailwind would get for a wide rule and a weaker one than Tailwind would get
 * for a narrow one. It never silently assumes a system.
 */

export type StylingSystem = 'unknown' | 'plain' | 'sass' | 'css_modules' | 'tailwind' | 'css_in_js'

export type Steer = 'rule_edit_is_fine' | 'prefer_element_style' | 'rule_edit_is_wide'

export interface Steering {
  system: StylingSystem
  steer: Steer
  /** Null when there is nothing worth saying — most edits, most of the time. */
  warning: string | null
  /** What the selector is worth to a resolver in this system (§6.7's table). */
  selector_value: 'literal' | 'hashed' | 'opaque' | 'utility' | 'unknown'
}

const SELECTOR_VALUE: Record<StylingSystem, Steering['selector_value']> = {
  plain: 'literal',
  sass: 'literal',
  css_modules: 'hashed',
  tailwind: 'utility',
  css_in_js: 'opaque',
  unknown: 'unknown',
}

const TAILWIND_WARNING =
  'This project uses Tailwind, so this rule is a utility class — the code change for it is ' +
  'not "edit the rule", it is "put a different class on this element". Capture it as an ' +
  "element style instead: edit the element's own style in DevTools, and we will record which " +
  'class needs swapping.'

const CSS_IN_JS_WARNING =
  'This project styles components in JavaScript, so this class name is generated and means ' +
  'nothing in the source. We will match on the declaration and the element instead, which ' +
  'works — it is just slower and less certain than a real selector.'

export function steerFor(system: StylingSystem, signal: ScopeSignal): Steering {
  const selector_value = SELECTOR_VALUE[system]
  if (signal.source === 'inline') {
    // An element-style edit is the safe path in EVERY system. There is nothing to steer.
    return { system, steer: 'rule_edit_is_fine', warning: null, selector_value }
  }
  if (system === 'tailwind') {
    return { system, steer: 'prefer_element_style', warning: TAILWIND_WARNING, selector_value }
  }
  if (system === 'css_in_js') {
    return { system, steer: 'rule_edit_is_wide', warning: CSS_IN_JS_WARNING, selector_value }
  }
  if (signal.verdict === 'shared_wide') {
    // The `unknown` default's only instrument, and it is a real one: a rule matching 25+
    // elements is worth flagging whatever the repo turns out to use.
    return {
      system,
      steer: 'rule_edit_is_wide',
      warning:
        `This rule styles ${signal.matched_count} elements on this page. If it is a shared or ` +
        'utility class, changing it in the code changes all of them.',
      selector_value,
    }
  }
  return { system, steer: 'rule_edit_is_fine', warning: null, selector_value }
}

/** Reported on the entry so the resolver knows whether the steer was informed or defaulted. */
export function steeringWasInformed(system: StylingSystem): boolean {
  return system !== 'unknown'
}
