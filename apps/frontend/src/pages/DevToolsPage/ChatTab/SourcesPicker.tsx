// The composer's Sources button: which of the project's connected sources and databases
// this conversation's turns may consult. Everything is ticked until someone unticks something,
// and unticking all of them means the turn consults nothing.
//
// PRESENTATIONAL. The only state it owns is whether the popover is open; the SELECTION
// belongs to the conversation (`sourcesState.ts` fetches, hydrates and persists it), so
// closing the popover, switching tabs or remounting cannot lose a choice.
//
// ALWAYS A BUTTON, count and all. It used to render nothing when the project had connected
// nothing — an earlier instruction, retracted by the person who gave it (Ashwani
// 2026-09-24): the one control that can say "connect something" was invisible on exactly
// the projects where that is the thing to say. Empty, the popover carries the OFFER and
// the door to Integrations INSIDE THE SAME FRAME as the list — one popover here, not two.
//
// THE EMPTY STATE IS A PITCH, NOT A SHRUG (Ashwani 2026-09-24, on the running app: "make
// popover little big.. more visual not looking good"). "No source connected yet." told
// someone with nothing connected only that they had nothing connected. The chip, the
// headline, the one line of body and the worked example say what they would GET, which is
// the only thing that makes the door worth walking through.
//
// NO CONFIRM BUTTON. A tick applies and persists immediately, and Escape or a click
// outside closes the frame; a Done button on a live control confirms nothing.
//
// The chrome is the repo's: the @varic/ui Popover (which IS `popover.recipe.ts` — surface,
// hairline, radius, md shadow, 5px padding) anchored above the trigger, and the real
// Checkbox primitive, which owns the focus ring. Copy never names the protocol
// (test/mcp_word.test.mjs, R322).

import { useRef, useState } from 'react'
import { Box, Button, Checkbox, Flex, Popover, PopoverContent, PopoverTrigger, Text } from '@varic/ui'
import { PlugIcon } from '../tabIcons'
import type { ChatSource } from './chatSources'

/** What the popover offers with nothing connected. Never names the protocol (R322,
 *  test/mcp_word.test.mjs) — "source" is the word the Integrations page uses for the
 *  same rows. */
const EMPTY_HEADLINE = 'Answer from live data'
const EMPTY_BODY = "Connect this project's services — logs, a database, GitHub — and chat "
  + 'can look things up instead of reasoning from the code alone.'
// TWO examples, and the pair is the point. One question about the CODE, one analytic
// question about the project's data: this chat answers from both, and a person who reads
// only one kind assumes that is the whole surface. The old single line told a made-up
// incident at a made-up company ("Why did checkout 500 last night?") — someone else's
// product (Ashwani 2026-09-24). GENERAL_PLACEHOLDER_HINTS echoes these two verbatim, so
// the popover and the composer make one claim, not two.
const EMPTY_EXAMPLE_CODE = '“Which roles can edit settings?”'
const EMPTY_EXAMPLE_DATA = '“How many users signed up last month?”'

interface SourcesPickerProps {
  /** `null` while the project's connections are still in flight. The picker renders
   *  nothing then: a list that arrives a beat later would otherwise flash the
   *  "nothing connected" pitch at someone who has connected plenty. */
  sources: ChatSource[] | null
  /** The ticked ids. */
  selected: string[]
  onChange: (ids: string[]) => void
  /** Opens the Integrations page — DevToolsPage's `selectCapability`, handed down. */
  onOpenIntegrations: () => void
}

export function SourcesPicker({ sources, selected, onChange, onOpenIntegrations }: SourcesPickerProps) {
  const [open, setOpen] = useState(false)
  // Opening lands on the first tick rather than on the frame, so the whole list is one
  // arrow away. Closing returns focus to the trigger — the Popover's own behaviour.
  const firstRow = useRef<HTMLInputElement>(null)

  if (!sources) return null

  const toggle = (id: string, on: boolean) =>
    onChange(on ? [...selected, id] : selected.filter(x => x !== id))
  const allOff = selected.length === 0
  const empty = sources.length === 0

  return (
    <Popover
      open={open}
      onOpenChange={d => setOpen(d.open)}
      positioning={{ placement: 'top-start', flip: true, gutter: 6 }}
      initialFocusEl={() => firstRow.current}
    >
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="sm"
          bg="bg.subtle"
          aria-label={`Sources — ${selected.length} of ${sources.length} on`}
          ml="6px"
          h="28px"
          minH="28px"
          px="10px"
          gap="7px"
          borderRadius="6px"
          flexShrink={0}
        >
          <Box as="span" display="inline-flex" color="fg.muted"><PlugIcon size={14} strokeWidth={2} /></Box>
          Sources
          <Box
            as="span"
            display="inline-flex"
            alignItems="center"
            fontSize="10px"
            fontWeight="700"
            lineHeight="1.4"
            px="5px"
            borderRadius="full"
            bg="accent.subtle"
            color="accent.solid"
          >
            {selected.length}
          </Box>
        </Button>
      </PopoverTrigger>

      <PopoverContent
        role="dialog"
        aria-label="Answer using"
        w={empty ? '300px' : '320px'}
        maxW="380px"
      >
        {empty ? (
          <Box pt="18px" px="14px" pb="14px">
            <Flex
              align="center"
              justify="center"
              w="32px"
              h="32px"
              borderRadius="md"
              bg="accent.subtle"
              color="accent.solid"
              aria-hidden
            >
              <PlugIcon size={16} strokeWidth={2} />
            </Flex>
            <Text mt="12px" textStyle="h4" color="fg.default">{EMPTY_HEADLINE}</Text>
            <Text mt="6px" textStyle="bodySmall" color="fg.muted">{EMPTY_BODY}</Text>
            <Box mt="12px" px="10px" py="8px" borderRadius="md" bg="bg.subtle">
              <Text textStyle="caption" color="fg.muted">{EMPTY_EXAMPLE_CODE}</Text>
              <Text mt="4px" textStyle="caption" color="fg.muted">{EMPTY_EXAMPLE_DATA}</Text>
            </Box>
            <Button
              mt="14px"
              variant="solid"
              size="sm"
              h="28px"
              minH="28px"
              px="12px"
              onClick={() => { setOpen(false); onOpenIntegrations() }}
            >
              Connect a source
            </Button>
          </Box>
        ) : (
          <>
            <Flex align="center" gap="8px" h="28px" px="9px">
              <Text flex="1" textStyle="label" color="fg.muted">Answer using</Text>
              <Button
                variant="plain"
                fontSize="11px"
                fontWeight="600"
                color="fg.muted"
                _hover={{ color: 'fg.default' }}
                onClick={() => onChange(allOff ? sources.map(s => s.id) : [])}
              >
                {allOff ? 'Turn all on' : 'Turn all off'}
              </Button>
            </Flex>

            <Box maxH="280px" overflowY="auto" pr="2px">
              {sources.map((s, i) => (
                <Checkbox
                  key={s.id}
                  ref={i === 0 ? firstRow : undefined}
                  checked={selected.includes(s.id)}
                  onChange={on => toggle(s.id, on)}
                  px="9px"
                  py="8px"
                  borderRadius="md"
                  _hover={{ bg: 'bg.hover' }}
                  // The primitive's 3px sits the tick against 13px/1.5 body; a stacked
                  // row's first line is 13px/1.4, so it wants one pixel less.
                  css={{ '& > input': { marginTop: '2px' } }}
                  label={
                    <Box as="span" display="block" minW="0">
                      <Text as="span" display="block" fontSize="13px" fontWeight="600" lineHeight="1.4">
                        {s.name}
                      </Text>
                      <Text
                        as="span"
                        display="block"
                        mt="1px"
                        fontSize="11px"
                        lineHeight="1.4"
                        color="fg.muted"
                        whiteSpace="nowrap"
                        overflow="hidden"
                        textOverflow="ellipsis"
                      >
                        {s.host}
                      </Text>
                    </Box>
                  }
                />
              ))}
            </Box>

            <Box
              mt="4px"
              px="9px"
              pt="7px"
              pb="3px"
              borderTop="1px solid"
              borderColor="border.subtle"
            >
              <Text fontSize="11px" color="fg.muted">
                All on by default · this conversation only
              </Text>
            </Box>
          </>
        )}
      </PopoverContent>
    </Popover>
  )
}
