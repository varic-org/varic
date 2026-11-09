import { Box, Button, Text, Tooltip } from '@varic/ui'
import { Check, TriangleAlert } from '@varic/ui/icons'
import type { RingView } from './onboardingState'

const R = 11
const C = 2 * Math.PI * R

// The ring: how far along the checklist is, drawn where the eye already goes — the top of the
// rail. Amber and full when the box is offline, because that outranks progress.
function Ring({ view }: { view: RingView }) {
  return (
    <Box as="span" position="relative" display="block" w="28px" h="28px">
      <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
        <Box asChild color="border.default">
          <g><circle cx="14" cy="14" r={R} fill="none" stroke="currentColor" strokeWidth="3" /></g>
        </Box>
        <Box asChild color={view.offline ? 'warning.solid' : 'accent.solid'}
          css={{ '& circle': { transition: 'stroke-dashoffset .3s' } }}>
          <g>
            <circle cx="14" cy="14" r={R} fill="none" stroke="currentColor" strokeWidth="3"
              strokeLinecap="round" strokeDasharray={C.toFixed(2)}
              strokeDashoffset={(C * (1 - view.progress)).toFixed(2)} transform="rotate(-90 14 14)" />
          </g>
        </Box>
      </svg>
      <Box position="absolute" inset="0" display="grid" placeItems="center" fontSize="10px"
        fontWeight={700} css={{ fontVariantNumeric: 'tabular-nums' }}>
        {view.center === 'warning' ? (
          <Box as="span" display="flex" color="warning.solid"><TriangleAlert size={14} /></Box>
        ) : view.center === 'check' ? (
          <Box as="span" display="flex" color="accent.solid"><Check size={14} strokeWidth={3} /></Box>
        ) : `${view.done}/${view.total}`}
      </Box>
    </Box>
  )
}

export function ChecklistRailItem({ view, open, onToggle }: {
  view: RingView
  open: boolean
  onToggle: () => void
}) {
  const warn = view.offline
  return (
    <>
      <Tooltip label={view.name} placement="right">
        <Button
          id="onboarding-rail-item"
          variant="ghost"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls="onboarding-panel"
          aria-label={view.name}
          position="relative"
          width="64px"
          height="auto"
          flexShrink={0}
          px="4px"
          py="10px"
          borderRadius="8px"
          bg={open ? (warn ? 'warning.subtle' : 'accent.subtle') : 'transparent'}
          _hover={open ? {} : { bg: 'bg.hover' }}
          color={warn ? 'warning.solid' : open ? 'accent.solid' : 'fg.default'}
          display="flex"
          flexDirection="column"
          alignItems="center"
          gap="4px"
        >
          <Ring view={view} />
          {view.failed && !warn && (
            <Box as="span" position="absolute" top="6px" right="14px" w="8px" h="8px"
              borderRadius="50%" bg="danger.solid" boxShadow="0 0 0 2px {colors.bg.surface}"
              aria-hidden="true" />
          )}
          <Text as="span" textStyle="caption" fontSize="10px" color="inherit" lineHeight="1.2" textAlign="center">
            {view.label}
          </Text>
        </Button>
      </Tooltip>
      <Box w="44px" h="1px" bg="border.subtle" my="4px" flexShrink={0} />
    </>
  )
}
