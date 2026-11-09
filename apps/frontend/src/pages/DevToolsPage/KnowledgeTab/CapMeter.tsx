import { Box, Code, Flex, HelpPopover, Span, Text } from '@varic/ui'
import { ArrowDown, ArrowUp } from '@varic/ui/icons'
import {
  ENTRY_OVERHEAD_CHARS, RENDER_HEADER_CHARS, estTokens, evenEntryChars, toneFor, TONE_COLOR,
} from './budget'
import type { BlockingAt } from './budget'

function Bar({ used, max, label, blockingAt }: {
  used: number
  max: number
  label: string
  blockingAt: BlockingAt
}) {
  const pct = max > 0 ? Math.min(100, (used / max) * 100) : 0
  return (
    <Box>
      {/* aria-hidden, no role="img": the visible label below says the same thing, and a
          screen reader was hearing it twice. */}
      <Box aria-hidden h="6px" borderRadius="3px" bg="bg.hover" overflow="hidden">
        <Box h="100%" w={`${pct}%`} bg={TONE_COLOR[toneFor(used, max, blockingAt)]} borderRadius="3px" />
      </Box>
      <Text textStyle="caption" color="fg.muted" mt="5px">{label}</Text>
    </Box>
  )
}

/** The mechanism, at Layer 2. Everything in here is true and otherwise invisible on the
 *  screen it describes — above all that the block fills top-down and STOPS, which is what
 *  makes ↑/↓ more than decoration. ~110 words; do not let it grow. */
function BudgetHelp({ maxEntries, maxChars }: { maxEntries: number; maxChars: number }) {
  const p = { textStyle: 'caption', lineHeight: '1.6', mt: '8px' } as const
  // Box, not Text, for the inline emphasis: Text forces textStyle="body" (14px), which would
  // render the bolded clauses larger than the 12px caption they sit inside.
  const b = { as: 'strong', fontWeight: 700, color: 'fg.default' } as const
  return (
    <>
      <Text textStyle="caption" lineHeight="1.6">
        Every blessed entry is pasted into the prompt of every run. Two ceilings apply —{' '}
        <Box {...b}>{maxEntries} entries</Box> and{' '}
        <Box {...b}>{maxChars.toLocaleString()} characters</Box>{' '}
        (~{estTokens(maxChars).toLocaleString()} tokens). An entry costs its own length plus{' '}
        {ENTRY_OVERHEAD_CHARS}, and the block&apos;s header costs {RENDER_HEADER_CHARS}.
      </Text>
      <Text {...p}>
        Which ceiling bites depends on how you write. Average under ~
        {evenEntryChars(maxEntries, maxChars)} characters an entry and you run out of{' '}
        <Box as="em" fontStyle="italic">slots</Box>. Above it, you run out of{' '}
        <Box as="em" fontStyle="italic">characters</Box> — and the entries at the bottom stop
        reaching the model.
      </Text>
      <Text {...p}>
        <Box {...b}>Order decides what survives.</Box>{' '}
        The block fills top-down and stops at the first entry that doesn&apos;t fit; it does not
        skip ahead to smaller ones. Use{' '}
        <Box as="span" whiteSpace="nowrap" display="inline-flex" alignItems="center" gap="3px" verticalAlign="-2px">
          <ArrowUp size={12} strokeWidth={1.75} aria-hidden /><ArrowDown size={12} strokeWidth={1.75} aria-hidden />
          <Span srOnly>Move up and Move down</Span>
        </Box>{' '}
        to put what matters most at the top.
      </Text>
      <Text {...p}>
        Nothing is lost quietly — the prompt carries a{' '}
        <Code textStyle="codeSmall" bg="bg.subtle" px="4px" borderRadius="sm">
          [knowledge truncated: N entries over budget]
        </Code>{' '}
        line, so the run knows it was trimmed.
      </Text>
    </>
  )
}

/**
 * The anti-rot UI. A knowledge base with no visible ceiling becomes the verticals
 * table again — stale, unread, injected forever. Both budgets are on screen BEFORE
 * anyone hits either one: entries against the hard cap (the server refuses #31),
 * and rendered chars against the injection budget (the renderer truncates past it and
 * the run sees a visible marker).
 *
 * The two numbers used to be rendered five times here (a numeric readout, two bars, two bar
 * labels, a caption) while the one thing that matters — that order decides survival — was
 * nowhere. The readout and the idle caption are gone; the popover carries the mechanism.
 */
export function CapMeter({
  count, maxEntries, chars, maxChars,
}: {
  count: number
  maxEntries: number
  chars: number
  maxChars: number
}) {
  const entriesLeft = Math.max(0, maxEntries - count)
  const atCap = count >= maxEntries
  // Blocking at EXCEED, not reach: at exactly maxChars nothing is dropped.
  const overBudget = chars > maxChars

  // The spec's copy names HOW MANY entries are dropped, which needs the renderer's
  // per-entry prefix walk (budget.ts::firstDroppedIndex) — deferred with the budget divider
  // it was specified alongside. Rather than estimate the number from the two aggregates and
  // be wrong, the caption states the fact without it; N comes back when that helper lands.
  const caption = overBudget
    ? 'Entries past the budget never reach the model. Reorder or trim.'
    : atCap
      ? 'At the cap. Retire an entry to add another.'
      : entriesLeft <= 5
        ? `${entriesLeft} ${entriesLeft === 1 ? 'entry' : 'entries'} left before the cap.`
        : null

  return (
    <Box p="14px 16px" borderRadius="8px" border="1px solid" borderColor="border.default" bg="bg.subtle">
      <Flex align="baseline" justify="space-between" gap="12px" mb="10px" wrap="wrap">
        <Flex align="baseline" gap="6px">
          <Text textStyle="label" color="fg.default">Injection budget</Text>
          <HelpPopover label="Injection budget">
            <BudgetHelp maxEntries={maxEntries} maxChars={maxChars} />
          </HelpPopover>
        </Flex>
        {(atCap || overBudget) && (
          <Text textStyle="caption" fontWeight={600} color="danger.solid">
            {overBudget ? 'Over budget' : 'At cap'}
          </Text>
        )}
      </Flex>

      <Box display="grid" gridTemplateColumns={{ base: '1fr', md: '1fr 1fr' }} gap="12px">
        <Bar
          used={count} max={maxEntries} blockingAt="reach"
          label={`${count} of ${maxEntries} entries`}
        />
        <Bar
          used={chars} max={maxChars} blockingAt="exceed"
          label={`${chars.toLocaleString()} of ${maxChars.toLocaleString()} chars · ~${estTokens(chars).toLocaleString()} tokens`}
        />
      </Box>

      {caption && (
        <Text
          textStyle="caption"
          color={atCap || overBudget ? 'danger.solid' : 'fg.muted'}
          mt="10px"
          lineHeight="1.5"
        >
          {caption}
        </Text>
      )}
    </Box>
  )
}
