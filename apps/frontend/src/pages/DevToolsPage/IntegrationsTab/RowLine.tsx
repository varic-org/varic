// ONE row shape for every credential on this screen — identity or connection.
//
// They were two, and the difference was not a design, it was two authors. An identity was a
// name over a blurb with a separate status line and up to three inline buttons; a connection
// was a mark, a name, a sentence and a kebab. On the same screen, six inches apart. The mock
// draws one row (`docs/mocks/integrations-mock.html`, `.rowline`) and so does this.
//
// THE SECOND LINE IS EITHER/OR, never both. Before the vendor has said anything it carries
// the blurb — what this credential is FOR, in one short line. Once there is a verdict the
// verdict replaces it, because at that point what it is for is no longer the question. This
// rule is structural: a row cannot grow a second sentence, because there is exactly one
// slot for one.
import { useId } from 'react'
import type { ReactNode } from 'react'
import { Badge, Box, Flex, Text, VendorMark } from '@varic/ui'
import { Users } from '@varic/ui/icons'
import type { VendorMarkTone } from '@varic/ui'
import type { Who } from './access'


export interface RowLineProps {
  /** Vendor key — the catalog card id, which is also the `VendorMark` id. */
  markId: string
  tone: VendorMarkTone
  title: string
  /** Rendered after the title in muted weight — `prod-db · Postgres`. */
  type?: string
  /** Who may use it, as a pill on the title line (absent = say nothing). Never in the
   *  sentence slot: the row still has exactly one sentence. */
  who?: Who | null
  /** No hover fill: a row with nothing to act on. */
  quiet?: boolean
  sentence: string
  /** A semantic token. Handed in rather than derived, so the sentence and its colour come
   *  from ONE decision (`rowVerdict`) — they were computed apart and a turned-off row could
   *  read "Turned off" in the colour of a rejection. */
  sentenceColor: string
  /**
   * Drawn back, because this connection is turned off.
   *
   * ON THE ROW, NOT ON THE MARK. Dimming only the vendor mark reads as "this logo failed to
   * load"; dimming the row reads as "this whole thing is out of service", which is what is
   * true. The sentence keeps its own colour — a dimmed row still has to be readable, or the
   * one line explaining why it is dimmed is the hardest thing on the screen to read.
   */
  dimmed?: boolean
  /** A deep link named this row. */
  focused?: boolean
  /** The sentence changes on its own (a sign-in in progress): a polite live region. */
  live?: boolean
  /** The primary control and the kebab, in that order. */
  actions: ReactNode
  /** A confirm or a form, on its own line under the row. */
  children?: ReactNode
}

export function RowLine({
  markId, tone, title, type, who, quiet, sentence, sentenceColor, dimmed, focused, live, actions, children,
}: RowLineProps) {
  const sentenceId = useId()
  const name = (
    <Text textStyle="h4" color="fg.default" truncate flex={who ? '0 1 auto' : undefined} minW={who ? '0' : undefined}
      opacity={dimmed ? 0.55 : undefined}>
      {title}
      {type ? <Text as="span" fontWeight="400" color="fg.muted"> · {type}</Text> : null}
    </Text>
  )
  // A group named by its credential and described by its sentence, so its buttons (Turn on,
  // Fix, the kebab) are heard as this row's, not as one of several alike.
  return (
    <Box role="group" aria-label={title} aria-describedby={sentenceId}
      px="16px" py="12px" bg={focused ? 'bg.hover' : undefined} _hover={quiet ? undefined : { bg: 'bg.hover' }}>
      <Flex align="center" gap="12px" minH="32px">
        {/* Dimmed: the mark and title only, so the reason sentence keeps its contrast. */}
        <Box opacity={dimmed ? 0.55 : undefined} display="flex"><VendorMark id={markId} tone={tone} /></Box>
        <Box flex="1" minW="0">
          {who ? (
            <Flex align="center" gap="8px" minW="0">
              {name}
              {/* Limited reads in the accent, open to everyone in neutral: the two never look alike. */}
              <Badge tone={who.limited ? 'accent' : 'neutral'} variant="subtle" size="sm" shape="pill"
                flexShrink={0} display="inline-flex" alignItems="center" gap="4px">
                <Users size={12} aria-hidden="true" />
                {who.label}
              </Badge>
            </Flex>
          ) : name}
          <Text id={sentenceId} textStyle="caption" color={sentenceColor} mt="2px" truncate
            role={live ? 'status' : undefined} aria-live={live ? 'polite' : undefined}>
            {sentence}
          </Text>
        </Box>
        <Flex align="center" gap="8px" flexShrink="0">{actions}</Flex>
      </Flex>
      {children}
    </Box>
  )
}
