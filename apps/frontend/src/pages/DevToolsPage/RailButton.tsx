import type { ComponentType } from 'react'
import { Box, Button, Text } from '@varic/ui'
import { TAB_ICONS } from './tabIcons'
import { TAB_LABELS } from './tabs'
import type { Tab } from './tabs'

// One rail button, used by BOTH groups. The two blocks in shell.tsx were the same
// twenty-five lines written twice, which is how "how to run" wrapped correctly in the top
// group and not in the footer for as long as it took to notice.
//
// Colour is not the only thing that says "you are here": `aria-current="page"` is the half
// of that a screen reader can hear.
export function RailButton({ tab, active, onSelect, dot }: {
  tab: Tab
  active: boolean
  onSelect: (t: Tab) => void
  /** A status dot on the icon's corner — "Boxes" wears the box's. Never colour alone:
   *  the same fact rides `description` for a screen reader. */
  dot?: { color: string; description: string }
}) {
  return <RailItem icon={TAB_ICONS[tab]} label={TAB_LABELS[tab]} active={active} onClick={() => onSelect(tab)} dot={dot} />
}

/** The button itself, for a rail entry that is not a tab ("‹ Workspace"). */
export function RailItem({ icon: Icon, label, active, onClick, dot }: {
  icon: ComponentType
  label: string
  active: boolean
  onClick: () => void
  dot?: { color: string; description: string }
}) {
  return (
    <Button
      variant="ghost"
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      aria-description={dot?.description}
      position="relative"
      width="64px"
      height="auto"
      px="4px"
      py="10px"
      borderRadius="8px"
      bg={active ? 'accent.subtle' : 'transparent'}
      color={active ? 'accent.solid' : 'fg.default'}
      display="flex"
      flexDirection="column"
      alignItems="center"
      gap="4px"
    >
      <Icon />
      {dot && (
        <Box as="span" position="absolute" top="7px" right="16px" w="8px" h="8px" borderRadius="50%"
          bg={dot.color} boxShadow="0 0 0 2px {colors.bg.surface}" aria-hidden="true" />
      )}
      {/* Long labels ('Teams & account') wrap rather than truncate, and the two lines
          sit tight and centred. The Button sets nowrap, so wrapping is opted back in here. */}
      <Text as="span" textStyle="caption" fontSize="10px" color="inherit"
        lineHeight="1.2" textAlign="center" whiteSpace="normal">
        {label}
      </Text>
    </Button>
  )
}
