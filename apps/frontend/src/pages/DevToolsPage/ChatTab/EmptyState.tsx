// The blank chat screen. Moved out of ChatTab whole — the body below is the
// pre-split code, unchanged.

import { Box, Button, Flex, Text } from '@varic/ui'
import { Bot, MessageSquare, X } from '@varic/ui/icons'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { MODE_TONE, type ModeChip } from './modes'
import type { ChatMode } from './types'
import { useCloudAccount } from '../../../auth/useCloudAccount'
import { canSync } from './cloudSync'

// GENERAL'S WORDS. General chat does not run agents and builds nothing — it answers
// questions about this codebase — so its blank screen says that and offers no control at
// all. (It used to open with a STREAM's heading, "What should the agents do?", over two
// big mode buttons: Ashwani, 2026-09-24, looking at the landing page.) Named consts because
// this copy is what the gate reads (test/general_chat_plain.test.mjs).
// NOT "ask about this codebase" (2026-09-24, Ashwani, reading it live): the code is only
// one of the things this chat can answer from. It also reaches whatever the project has
// CONNECTED — a database, an observability service, GitHub — and whatever a person
// uploads. Naming the codebase alone taught people the surface was smaller than it is.
const GENERAL_TITLE = 'Ask anything'
const GENERAL_LINE =
  "Answered from your code, whatever you've connected, and files you upload. Building happens in a workstream."
const GENERAL_EMPTY_LINE = 'This chat is empty.'

// A workstream's three steps from talk to work (step 2 is the composer's button).
const EXTRACT_STEPS = ['Talk it through', 'Extract tickets', 'Review them, then build']

// In a STREAM the blank screen's affordance IS the mode roster. It used to be four prefill
// buttons that pasted a sentence into the composer — including "Review the changes", which
// pasted prose while the real Review mode sat one row below it. These arm instead, off the
// SAME chatModes roster and the same armable/reason predicate the composer chips render,
// handed down as one prop: two derivations of "can Review run here" is exactly how the
// surfaces would come to disagree. General's roster is empty, so nothing renders there.
function ChatEmptyState({
  readOnly,
  conversationId,
  isGeneral,
  modeChips,
  mode,
  setMode,
  onWorkspace = false,
}: {
  onWorkspace?: boolean
  readOnly: boolean
  conversationId: string | null
  isGeneral: boolean
  modeChips: ModeChip[]
  mode: ChatMode | null
  setMode: (mode: ChatMode | null) => void
}) {
  // The desktop's landing chat runs here and saves its text to the hosted workspace (W.4):
  // said once, where a chat starts.
  const account = useCloudAccount()
  const saves = onWorkspace && canSync(window.varic) && account?.workspace
    ? `Chats save to ${account.workspace}, private to you.` : ''
  return (
    <Flex
      minH="100%"
      align="center"
      justify="center"
      py="48px"
      px={{ base: '8px', md: '24px' }}
    >
      <Box w="100%" maxW="780px">
        <Flex align="center" gap="10px" mb="14px">
          <Flex
            w="34px"
            h="34px"
            borderRadius="10px"
            align="center"
            justify="center"
            bg="accent.subtle"
            color={colors.accent}
            border="1px solid"
            borderColor="accent.solid"
            flexShrink={0}
          >
            {isGeneral ? <MessageSquare size={18} /> : <Bot size={18} />}
          </Flex>
          <Box minW={0}>
            <Text fontFamily="body" fontSize="18px" fontWeight={750} color={colors.text} lineHeight="1.2">
              {isGeneral ? GENERAL_TITLE : 'What should the agents do?'}
            </Text>
            <Text fontFamily="body" fontSize="13px" color={colors.muted} lineHeight="1.45">
              {isGeneral
                ? (conversationId ? GENERAL_EMPTY_LINE : GENERAL_LINE)
                : readOnly
                  ? 'This workstream is read-only.'
                  : conversationId
                    ? 'This chat is empty.'
                    : 'Start with a focused agent request.'}
            </Text>
            {saves && <Text fontFamily="body" fontSize="12px" color={colors.muted} mt="2px">{saves}</Text>}
          </Box>
        </Flex>

        {/* How a workstream chat becomes work, said where a chat starts. Step 2 is the
            Extract tickets button beside Send, named the same. A stream's alone: General
            builds nothing. */}
        {!isGeneral && !readOnly && (
          <Flex as="ol" aria-label="How a workstream chat becomes work" listStyleType="none" m={0}
            mb="14px" wrap="wrap" align="center" gap="8px" bg="bg.surface" border="1px solid"
            borderColor="border.default" borderRadius="10px" py="12px" px="14px" fontSize="12.5px"
            color="fg.muted" lineHeight="1.45">
            {EXTRACT_STEPS.map((step, i) => (
              <Flex as="li" key={step} align="center" gap="8px">
                {i > 0 && <Box as="span" aria-hidden="true">·</Box>}
                <Box as="span" fontWeight={650} color={i === 1 ? 'accent.solid' : undefined}>{i + 1}</Box>
                <Box as="span" color={i === 1 ? 'fg.default' : undefined} fontWeight={i === 1 ? 600 : undefined}>
                  {step}
                </Box>
              </Flex>
            ))}
          </Flex>
        )}

        {/* No armable-or-explainable mode in this context ⇒ no row at all, rather than an
            empty box under the heading. */}
        {!readOnly && modeChips.length > 0 && (
          <Flex gap="10px" wrap="wrap">
            {modeChips.map(item => {
              const Icon = item.icon
              const tone = MODE_TONE[item.mode]
              const armed = item.armable && item.mode === mode
              const btn = (
                <Button
                  variant="ghost"
                  // Toggles — and so does the composer chip now. Both surfaces stay put when
                  // armed, so on both a second press has to do something or it is a dead
                  // click.
                  onClick={() => { if (item.armable) setMode(armed ? null : item.mode) }}
                  // aria-disabled, not `disabled`: an HTML-disabled button takes no focus,
                  // so the tooltip explaining WHY would be unreachable by keyboard — the
                  // same rule the composer chip follows.
                  aria-disabled={item.armable ? undefined : true}
                  aria-pressed={item.armable ? armed : undefined}
                  aria-label={`${item.label} mode`}
                  cursor={item.armable ? 'pointer' : 'not-allowed'}
                  justifyContent="flex-start"
                  alignItems="center"
                  gap="9px"
                  h="42px"
                  minH="42px"
                  minW="0"
                  pl="12px"
                  pr="8px"
                  borderRadius="7px"
                  border="none"
                  bg="transparent"
                  color={armed ? tone.fg : colors.text}
                  fontSize="13px"
                  // Never changes with the state — a heavier armed label is a wider one,
                  // and a wider button moves the button beside it.
                  fontWeight={650}
                  _hover={{ bg: 'transparent' }}
                >
                  <Box as="span" display="inline-flex" color={armed ? tone.fg : tone.solid} flexShrink={0} aria-hidden="true">
                    <Icon size={16} />
                  </Box>
                  {item.label}
                </Button>
              )
              const trigger = item.reason ? (
                <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
                  <TooltipTrigger asChild>{btn}</TooltipTrigger>
                  <Portal>
                    <TooltipPositioner>
                      <TooltipContent
                        bg={colors.cardBg}
                        color={colors.text}
                        border={`1px solid ${colors.border}`}
                        borderRadius="6px"
                        px="10px"
                        py="6px"
                        fontFamily="body"
                        fontSize="12px"
                        maxW="240px"
                        boxShadow="0 4px 12px rgba(0,0,0,0.28)"
                      >
                        {item.reason}
                      </TooltipContent>
                    </TooltipPositioner>
                  </Portal>
                </TooltipRoot>
              ) : btn
              // The composer chip's shell, one size up: the mode arms IN PLACE and grows a
              // ✕, and the ✕'s slot is reserved in both states so neither this button nor
              // the one beside it moves. The two surfaces teach one gesture.
              return (
                <Flex
                  key={item.label}
                  align="center"
                  h="44px"
                  pr="6px"
                  borderRadius="8px"
                  border="1px solid"
                  // The blank screen shows both modes at once, which is the one place the
                  // old single-accent treatment was outright ambiguous: two identical
                  // green buttons, and arming either turned the same green a shade
                  // stronger. Each now carries its own tone armed, hovered and at rest —
                  // filled, exactly like the chip, so the same state looks the same twice.
                  borderColor={armed ? tone.solid : colors.border}
                  bg={armed ? tone.solid : colors.cardBg}
                  opacity={item.armable ? 1 : 0.55}
                  flexShrink={0}
                  transition="background 0.15s, border-color 0.15s"
                  _hover={item.armable && !armed ? { bg: colors.rowHover, borderColor: tone.solid } : undefined}
                >
                  {trigger}
                  {armed ? (
                    <Button
                      variant="plain"
                      onClick={() => setMode(null)}
                      // NOT "Remove <label> mode" — that is the composer chip's ✕, and while
                      // this screen is empty BOTH are on it. Two controls sharing one
                      // accessible name is ambiguous to a screen reader for the same reason
                      // it is ambiguous to a test: neither can say which one it means.
                      aria-label={`Turn off ${item.label} mode`}
                      w="20px"
                      h="20px"
                      minW="20px"
                      p={0}
                      borderRadius="5px"
                      color={tone.fg}
                      cursor="pointer"
                      display="flex"
                      alignItems="center"
                      justifyContent="center"
                      flexShrink={0}
                      _hover={{ color: colors.riskOff, bg: colors.rowHover }}
                    >
                      <X size={13} />
                    </Button>
                  ) : (
                    <Box w="20px" h="20px" flexShrink={0} aria-hidden="true" />
                  )}
                </Flex>
              )
            })}
          </Flex>
        )}
      </Box>
    </Flex>
  )
}

export { ChatEmptyState }
