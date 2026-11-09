import React from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { ChevronRight, TriangleAlert } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import type { PlanRef } from './types'

// The compact created-plan card (plan §5). ONE button, full-width in the turn
// column: the whole row opens the pane, because a card with a separate "Open"
// affordance invites the click that does nothing.
//
// It renders from two sources that must be indistinguishable: the live done frame,
// and the varic-plan fence decoded out of the persisted message on reload. Only
// `degraded` differs — a reload cannot know it, so the reloaded card does not
// claim it either way rather than guessing "fine".
export const PlanCard = React.memo(function PlanCard({
  plan,
  ticketIds,
  onOpen,
}: {
  plan: PlanRef
  /** Set once the extracted drafts were approved — the card then says what actually
      happened ("Tickets created"), never "Built", which would claim code. The pane's CTA
      is named the same way for the same reason: "Extract tickets", not "Build". */
  ticketIds?: string[]
  onOpen: () => void
}) {
  return (
    <Flex justify="flex-start" mb="24px">
      <Flex
        as="button"
        onClick={onOpen}
        aria-label={`Created plan: ${plan.title} — open the plan pane`}
        align="center"
        gap="10px"
        w="100%"
        maxW="100%"
        px="14px"
        py="10px"
        textAlign="left"
        cursor="pointer"
        bg="bg.surface"
        border="1px solid"
        borderColor="border.default"
        borderRadius="10px"
        transition="background 0.15s, border-color 0.15s"
        _hover={{ bg: 'bg.hover', borderColor: 'border.emphasis' }}
        _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
      >
        <Box minW={0}>
          <Text fontFamily="body" fontSize="11px" color={colors.muted} lineHeight="1.4">
            Created plan
          </Text>
          <Text fontFamily="body" fontSize="13px" fontWeight={650} color={colors.text} lineHeight="1.45">
            {plan.title}
          </Text>
          {plan.degraded && (
            <Flex align="center" gap="6px" mt="2px">
              <Box as="span" display="inline-flex" color="warning.solid" flexShrink={0} aria-hidden="true">
                <TriangleAlert size={12} />
              </Box>
              <Text fontFamily="body" fontSize="12px" color={colors.muted} lineHeight="1.45">
                Partial — open it to see why
              </Text>
            </Flex>
          )}
          {ticketIds && ticketIds.length > 0 && (
            <Text fontFamily="body" fontSize="12px" fontStyle="italic" color={colors.accent} lineHeight="1.45" mt="2px">
              Tickets created → {ticketIds.join(' · ')}
            </Text>
          )}
        </Box>
        <Box as="span" display="inline-flex" ml="auto" color={colors.muted} flexShrink={0} aria-hidden="true">
          <ChevronRight size={14} />
        </Box>
      </Flex>
    </Flex>
  )
})
