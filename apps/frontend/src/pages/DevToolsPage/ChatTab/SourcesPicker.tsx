// The composer's Sources button: which projects, connected sources and databases this
// conversation's turns may consult. ORDER AND DEFAULTS (Ashwani 2026-12-09): the projects
// first, each with the Projects page's Cloud/Local pill, then the integrations, GitHub last;
// everything ticked except GitHub, and unticking all of them means the turn consults nothing.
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

import { Fragment, useRef, useState } from 'react'
import { Box, Button, Checkbox, Flex, Popover, PopoverContent, PopoverTrigger, Text, VendorMark } from '@varic/ui'
import { PlugIcon } from '../tabIcons'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import { ExecutionModeBadge } from '../../../design-system/components/ExecutionModeBadge'
import type { ChatSource } from './chatSources'

/** What the popover offers with nothing connected. Never names the protocol (R322,
 *  test/mcp_word.test.mjs) — "source" is the word the Integrations page uses for the
 *  same rows. */
const EMPTY_HEADLINE = 'Answer from live data'
const EMPTY_BODY = "Connect this project's services on the Integrations page — logs, a database — "
  + 'and chat can look things up instead of reasoning from the code alone.'
// The workspace's AI Chat has no project and no code of its own.
const EMPTY_BODY_WORKSPACE = "Connect this workspace's services on the Integrations page — logs, a "
  + 'database — and chat can look things up instead of answering from memory.'
// WHERE GitHub is connected differs by plane, so the sentence does: the team's on the
// Integrations page of a Varic server, a person's own in the desktop app (the team's token
// never reaches a computer; the app reads through the server, and lists it as a row when the
// team has one — `chatSources.ts`). Connected, it is a source of its own — the repositories it
// can read.
const EMPTY_GITHUB = 'Connect GitHub there too and chat can read the repositories that account can see.'
const EMPTY_GITHUB_HERE = 'Connect your own GitHub under Settings › This computer and chat can '
  + 'read the repositories it can see.'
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
  /** The workspace's AI Chat: no project, so the empty state speaks of the workspace. */
  workspace?: boolean
  /** The team server's name when its projects could not be listed: said, with a retry. */
  unreached?: string
  onRetry?: () => void
}

/** The footer: what starts ticked, in the words of what the list holds. */
export function defaultsLine(sources: ChatSource[]): string {
  const said = [
    ...(sources.some(s => s.project) ? ['Projects on'] : []),
    ...(sources.some(s => s.github) ? ['GitHub off'] : []),
  ]
  return said.length ? `${said.join(', ')} by default · this conversation only` : 'All on by default · this conversation only'
}

export function SourcesPicker({ sources, selected, onChange, onOpenIntegrations, workspace, unreached, onRetry }: SourcesPickerProps) {
  const [open, setOpen] = useState(false)
  // Opening lands on the first tick rather than on the frame, so the whole list is one
  // arrow away. Closing returns focus to the trigger — the Popover's own behaviour.
  const firstRow = useRef<HTMLInputElement>(null)

  if (!sources) return null

  const toggle = (id: string, on: boolean) =>
    onChange(on ? [...selected, id] : selected.filter(x => x !== id))
  const allOff = selected.length === 0
  const empty = sources.length === 0 && !unreached
  const hasProjects = sources.some(s => s.project) || !!unreached
  const heading = (text: string, first: boolean) => (
    <Text px="9px" pt={first ? '2px' : '8px'} pb="2px" textStyle="label" color="fg.muted">{text}</Text>
  )
  const unreachedNote = unreached ? (
    <Text px="9px" py="6px" fontSize="11px" lineHeight="1.45" color="fg.muted">
      {unreached}’s Varic server didn’t answer, so your Cloud projects aren’t listed.{' '}
      <Button variant="plain" fontSize="11px" fontWeight="600" color="accent.solid" h="auto" minH="0" p="0"
        onClick={onRetry}>
        Try again
      </Button>
    </Text>
  ) : null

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
          {/* The word goes in a narrow composer (its toolbar is a size container) so the row
              stays one line; the icon, count and aria-label still say what it is. */}
          <Box as="span" display="none" css={{ '@container (min-width: 440px)': { display: 'inline' } }}>
            Sources
          </Box>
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
            <Text mt="6px" textStyle="bodySmall" color="fg.muted">
              {workspace ? EMPTY_BODY_WORKSPACE : EMPTY_BODY}{' '}
              {isAppBackendHost() ? EMPTY_GITHUB_HERE : EMPTY_GITHUB}
            </Text>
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
                onClick={() => onChange(allOff ? sources.filter(s => !s.offline).map(s => s.id) : [])}
              >
                {allOff ? 'Turn all on' : 'Turn all off'}
              </Button>
            </Flex>

            <Box maxH="280px" overflowY="auto" pr="2px">
              {hasProjects && !sources[0]?.project && (
                // The team's server did not answer and nothing else is a project.
                <>{heading('Projects', true)}{unreachedNote}</>
              )}
              {sources.map((s, i) => (
                <Fragment key={s.id}>
                {s.project && i === 0 && (
                  // The workspace's projects: code read directly, not a connection.
                  <>{heading('Projects', true)}{unreachedNote}</>
                )}
                {hasProjects && !s.project && (i === 0 || sources[i - 1]?.project) && heading('Integrations', false)}
                <Checkbox
                  ref={i === 0 ? firstRow : undefined}
                  checked={!s.offline && selected.includes(s.id)}
                  disabled={s.offline}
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
                      <Flex as="span" align="center" gap="6px" minW="0">
                        {s.mark && <VendorMark id={s.mark} size={18} tone="brand" />}
                        <Text as="span" fontSize="13px" fontWeight="600" lineHeight="1.4" truncate>
                          {s.name}
                        </Text>
                        {s.project && <ExecutionModeBadge executionMode={s.mode} />}
                      </Flex>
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
                </Fragment>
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
                {defaultsLine(sources)}
              </Text>
            </Box>
          </>
        )}
      </PopoverContent>
    </Popover>
  )
}
