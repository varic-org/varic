// The selectable option card shared by the ReasoningBank, Delivery and Reviews
// sections — one card per TierOption, with roving-tabindex keyboard handling
// owned by the calling radiogroup.

import { useState } from 'react'
import { Box, Flex, Text } from '@varic/ui'
import type { TierOption } from './options'

function SoonPill() {
  return (
    <Text
      as="span"
      textStyle="caption"
      fontSize="10px"
      fontWeight={600}
      letterSpacing="0.06em"
      textTransform="uppercase"
      color="fg.muted"
      bg="bg.subtle"
      border="1px solid"
      borderColor="border.default"
      borderRadius="4px"
      px="6px"
      py="2px"
      whiteSpace="nowrap"
    >
      Full pipeline soon
    </Text>
  )
}

interface RadioCardProps {
  tier: TierOption
  selected: boolean
  loading: boolean
  onSelect: () => void
  onKeyDown: (e: React.KeyboardEvent) => void
  focusable: boolean
  cardRef: (el: HTMLDivElement | null) => void
}

function RadioCard({ tier, selected, loading, onSelect, onKeyDown, focusable, cardRef }: RadioCardProps) {
  const [hover, setHover] = useState(false)

  // Selection is not success. The border and the dot already say "this one" with
  // accent.solid; the fill said it with success.subtle, which only looked right
  // because today's accent and success are both green — two tokens that happen to
  // resolve to near-identical hexes (#EAF2EC vs #E4F2EB). Move the accent and the
  // card goes half-and-half: an accent-coloured border and dot around a green
  // panel. The fill follows the accent, like every other selected surface does
  // (the harness row, the settings rail).
  const borderColor = selected ? 'accent.solid' : hover ? 'fg.muted' : 'border.default'
  const bg = selected ? 'accent.subtle' : hover ? 'bg.hover' : 'bg.surface'

  return (
    <Box
      ref={cardRef}
      role="radio"
      aria-checked={selected}
      tabIndex={focusable ? 0 : -1}
      onClick={loading ? undefined : onSelect}
      onKeyDown={onKeyDown}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      cursor={loading ? 'default' : 'pointer'}
      opacity={loading ? 0.5 : 1}
      border={selected ? '2px solid' : '1px solid'}
      borderColor={borderColor}
      borderRadius="8px"
      p="14px 16px"
      bg={bg}
      outline="none"
      transition="border-color 0.12s, background 0.12s"
      _focusVisible={{ outline: '2px solid', outlineColor: 'accent.solid', outlineOffset: '2px' }}
    >
      <Flex align="center" gap="12px">
        {/* Radio dot */}
        <Box
          flexShrink={0}
          w="16px"
          h="16px"
          borderRadius="50%"
          border="2px solid"
          borderColor={selected ? 'accent.solid' : 'border.default'}
          display="flex"
          alignItems="center"
          justifyContent="center"
        >
          {selected && <Box w="8px" h="8px" borderRadius="50%" bg="accent.solid" />}
        </Box>

        <Box flex="1" minW="0">
          <Flex align="center" justify="space-between" gap="10px">
            <Text
              textStyle="h4"
              fontWeight={600}
              color={selected ? 'accent.solid' : 'fg.default'}
            >
              {tier.label}
            </Text>
            {tier.soon && <SoonPill />}
          </Flex>
          <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="4px" lineHeight="1.5">
            {tier.description}
          </Text>
        </Box>
      </Flex>
    </Box>
  )
}

export { RadioCard }
