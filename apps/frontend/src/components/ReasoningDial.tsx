// The reasoning ladder as a DIAL, not a stack of radio cards.
//
// The ladder is ordinal, and look-alike stacked cards encode "unordered set".
// The dial puts the order in the geometry — and, load-bearing, its height does
// NOT grow with the number of levels: Sonnet (4) and GPT-5.6 (6) draw the same
// 32px row. That height-invariance is what makes the picker's fixed 400px shell
// cheap instead of a fight, and the popover's variable height was the actual
// cause of the "it jumps when I pick a model" bug.
//
// Props are deliberately primitive — string levels and three formatter callbacks,
// no CatalogModel, no chat-vs-harness knowledge — so if a second consumer ever
// appears, promoting this to packages/ui is a file move.
//
// Selection does NOT follow focus. That is a deliberate departure from the ARIA
// APG radiogroup default: arming a level also SELECTS the previewed model, so a
// keyboard user arrowing across a previewed six-level ladder would silently
// switch their model five times. The APG sanctions decoupling exactly when
// activation has a side effect.
//
// There is no unset state and no disabled state. A laddered model always has
// exactly one level armed (its catalog default, seeded on selection), and the
// picker disables its TRIGGER rather than dimming a dial nobody can reach.
import { useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Box, Flex, Text } from '@varic/ui'

const NO_MOTION = { '@media (prefers-reduced-motion: reduce)': { transition: 'none' } }

export interface ReasoningDialProps {
  id: string
  /** The model's own ladder, weakest → strongest. */
  levels: string[]
  /** The armed level. Always a member of `levels` — never unset. */
  value: string
  onChange: (next: string) => void
  /** Full name ("XHigh") — the accessible name. Never abbreviated. */
  labelFor: (level: string) => string
  /** Abbreviated name under the notch ("Med"). Visual only, aria-hidden. */
  shortLabelFor: (level: string) => string
  /** One-line meaning, e.g. "Deeper reasoning effort (Anthropic default)". */
  describeFor: (level: string) => string
}

export function ReasoningDial({
  id, levels, value, onChange, labelFor, shortLabelFor, describeFor,
}: ReasoningDialProps) {
  // Keyboard focus position, which is NOT the armed level — see the header.
  const [focusIdx, setFocusIdx] = useState<number | null>(null)

  const armedIdx = levels.indexOf(value)
  const n = levels.length
  // Roving tab stop: the armed notch, or wherever the keyboard last landed.
  const tabIdx = focusIdx ?? (armedIdx >= 0 ? armedIdx : 0)
  // Arming level 0 yields zero fill, which reads correctly: zero effort, zero bar.
  const fillPct = n > 1 && armedIdx > 0 ? armedIdx / (n - 1) : 0

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const cur = tabIdx
    let next = -1
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') next = Math.min(cur + 1, n - 1)
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') next = Math.max(cur - 1, 0)
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = n - 1
    else if (e.key === 'Enter' || e.key === ' ') {
      // Space would scroll the pane. Re-arming the armed level is a no-op.
      e.preventDefault()
      if (cur !== armedIdx) onChange(levels[cur])
      return
    } else return
    // No wrap: a dial has a weakest and a strongest, and stepping from Max to
    // None would be a large unintended change one keypress from the end.
    e.preventDefault()
    setFocusIdx(next)
    document.getElementById(`${id}-lv-${levels[next]}`)?.focus()
  }

  return (
    <>
      <Box position="relative" h="32px">
        {/* Track + fill are decorative: the fill duplicates aria-checked, and the
            16px insets terminate the bar exactly on the outer notch centres. */}
        <Box
          aria-hidden="true"
          position="absolute" left="16px" right="16px" top="15px"
          h="2px" borderRadius="full" bg="border.default"
        />
        <Box
          aria-hidden="true"
          position="absolute" left="16px" top="15px"
          h="2px" borderRadius="full" bg="accent.solid"
          width={`calc((100% - 32px) * ${fillPct})`}
          transition="width 0.18s ease"
          css={NO_MOTION}
        />
        <Box
          id={id}
          role="radiogroup"
          aria-label="Reasoning"
          position="absolute" inset="0"
          display="flex" justifyContent="space-between" alignItems="center"
          onKeyDown={onKeyDown}
        >
          {levels.map((level, i) => (
            <Box
              key={level}
              id={`${id}-lv-${level}`}
              role="radio"
              aria-checked={i === armedIdx}
              // The FULL label, never the abbreviation — the "Med"/"XHigh"
              // shortening must not reach the accessibility tree.
              aria-label={`${labelFor(level)} — ${describeFor(level)}`}
              aria-posinset={i + 1}
              aria-setsize={n}
              tabIndex={i === tabIdx ? 0 : -1}
              // 32x32 clears WCAG 2.2 AA target size with margin; at 6 levels the
              // notch pitch is 51px, so the 36px focus rings never collide.
              w="32px" h="32px" borderRadius="full"
              display="flex" alignItems="center" justifyContent="center"
              cursor="pointer"
              onFocus={() => setFocusIdx(i)}
              onClick={() => { if (i !== armedIdx) onChange(level) }}
              _hover={{ bg: i === armedIdx ? undefined : 'bg.hover' }}
              _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
            >
              {/* fg.muted ring, not border.default: at 1.15:1 the hairline fails
                  WCAG 1.4.11 for a control that conveys state. Hover therefore
                  moves to the hit box's halo rather than a border-colour change. */}
              <Box
                w="12px" h="12px" borderRadius="full" borderWidth="2px"
                borderColor={i === armedIdx ? 'accent.solid' : 'fg.muted'}
                bg={i === armedIdx ? 'accent.solid' : 'bg.surface'}
                transform={i === armedIdx ? 'scale(1.25)' : undefined}
                transition="transform 0.15s, background 0.15s, border-color 0.15s"
                css={NO_MOTION}
              />
            </Box>
          ))}
        </Box>
      </Box>
      {/* Labels share the notches' space-between distribution, so label centre ==
          notch centre by construction. The 32px boxes are narrower than "XHigh",
          which is why nowrap + visible overflow are mandatory — the text bleeds
          symmetrically into the 19px gaps, which is the space available. Do NOT
          set overflow:hidden here. */}
      <Flex justifyContent="space-between" mt="4px" overflow="visible" aria-hidden="true">
        {levels.map((level, i) => (
          <Box key={level} w="32px" textAlign="center" whiteSpace="nowrap">
            <Text textStyle="caption" fontWeight="600" color={i === armedIdx ? 'accent.solid' : 'fg.muted'}>
              {shortLabelFor(level)}
            </Text>
          </Box>
        ))}
      </Flex>
    </>
  )
}
