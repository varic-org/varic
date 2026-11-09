import React from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Check, ListChecks } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { MODE_TONE } from './modes'
import type { ReviewRef } from './types'

// The terminal state of a review turn (plan §2, slice 3) — the row under the answer that
// says what the review actually amounted to and, when there is something to fix, makes it
// PRESSABLE (R6: never a terminal state with nothing behind it).
//
// TWO STATES, AND THE ZERO IS NOT THE EMPTY ONE. `findings: 0` means the review ran and
// found nothing — that is a result worth showing, and showing it as a "Draft fix tickets"
// button would offer to draft an empty batch. So zero gets a check and a sentence, and
// only a positive count gets the CTA. A turn whose fence never parsed carries no
// ReviewRef at all and never reaches this component; it renders as ordinary prose.
//
// A THIRD state, once the CTA has been pressed and its drafts approved: the button is
// REPLACED by "Tickets created → …" (see `ticketIds`). Drafting fixes twice from one
// review produces a duplicate set, and the surviving button is what asks for it.
//
// Unlike PlanCard this is NOT one big button: a plan card has exactly one thing to do
// (open the pane), while this row is mostly a statement with an optional action attached.
// Making the whole row pressable would invite the click that drafts tickets by accident.
export const ReviewCard = React.memo(function ReviewCard({
  review,
  ticketIds,
  busy,
  disabled,
  onDraftFixes,
}: {
  review: ReviewRef
  /** Set once THIS review's drafts were approved — the CTA is then REPLACED by what
      actually happened, in PlanCard's grammar. Replaced, not disabled: a dead button is
      an invitation, and the click it invites is the one that created a duplicate set.

      HONEST LIMIT — this is SESSION state (DevToolsPage's reviewsBuilt map), exactly like
      plansBuilt. After a reload the row offers the CTA again, because nothing on the wire
      remembers that these tickets came from this review: recording it durably needs a
      `review_id` column on tickets, which is scoped OUT for now. The UI does not
      pretend otherwise — it claims the link only while the session that made it is alive. */
  ticketIds?: string[]
  /** An extraction is already in flight for this conversation. */
  busy?: boolean
  /** The chat itself can't act right now (shipped stream, a turn streaming). */
  disabled?: boolean
  onDraftFixes: () => void
}) {
  const built = !!ticketIds && ticketIds.length > 0
  // A row rebuilt from the fence after a reload cannot prove its review ever read the
  // diff — that gate (R145) runs per-turn and leaves no durable record. The findings
  // are the model's own words and stay; the button that would draft work from them does
  // not (PR #451). Restoring it needs the `review_id` column this card already waits on.
  const unverified = !!review.rehydrated
  const clean = review.findings === 0
  const files = review.filesReviewed.length
  return (
    <Flex justify="flex-start" mb="24px">
      <Flex
        align="center"
        gap="10px"
        w="100%"
        maxW="100%"
        px="14px"
        py="10px"
        bg="bg.surface"
        border="1px solid"
        borderColor="border.default"
        borderRadius="10px"
      >
        {/* The findings glyph is this row saying WHICH mode produced it, so it takes
            Review's own tone rather than the app accent — the same orange as the pill
            that armed the turn. The clean state keeps `success.solid`: "nothing to fix"
            is a verdict about the code, not a label for the mode, and green is the only
            thing on the row that says the review came back empty. */}
        <Box as="span" display="inline-flex" color={clean ? 'success.solid' : MODE_TONE.review.solid}
          flexShrink={0} aria-hidden="true">
          {clean ? <Check size={14} /> : <ListChecks size={14} />}
        </Box>
        <Box minW={0}>
          <Text fontFamily="body" fontSize="13px" fontWeight={650} color={colors.text} lineHeight="1.45">
            {clean ? 'Nothing to fix' : `${review.findings} ${review.findings === 1 ? 'finding' : 'findings'}`}
          </Text>
          {files > 0 && (
            <Text fontFamily="body" fontSize="11px" color={colors.muted} lineHeight="1.4">
              Reviewed {files} {files === 1 ? 'file' : 'files'}
            </Text>
          )}
          {unverified && !built && (
            <Text fontFamily="body" fontSize="11px" fontStyle="italic" color={colors.muted}
                  lineHeight="1.4" mt="2px">
              Run Review again to draft fixes
            </Text>
          )}
          {built && (
            <Text fontFamily="body" fontSize="12px" fontStyle="italic" color={colors.accent} lineHeight="1.45" mt="2px">
              Tickets created → {ticketIds!.join(' · ')}
            </Text>
          )}
        </Box>
        {!clean && !built && !unverified && (
          <Button
            variant="ghost"
            onClick={onDraftFixes}
            disabled={busy || disabled}
            ml="auto"
            h="28px"
            minH="28px"
            px="11px"
            flexShrink={0}
            borderRadius="7px"
            border="1px solid"
            borderColor="border.default"
            bg="bg.canvas"
            color={colors.text}
            fontFamily="body"
            fontSize="11px"
            fontWeight={650}
            cursor="pointer"
            _hover={{ bg: 'bg.hover', borderColor: 'accent.solid' }}
            _disabled={{ opacity: 0.55, cursor: 'not-allowed' }}
          >
            {busy ? 'Drafting…' : 'Draft fix tickets'}
          </Button>
        )}
      </Flex>
    </Flex>
  )
})
