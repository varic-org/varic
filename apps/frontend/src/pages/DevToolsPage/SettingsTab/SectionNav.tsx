import type { ReactNode } from 'react'
import { Box, Code, Flex, Text } from '@varic/ui'

export interface SectionNavItem<T extends string> {
  id: T
  label: string
  /** One line under the label: the section's current value, when it has one worth showing. */
  caption?: ReactNode
}

// The left section list of a settings screen — the project's and the workspace's.
export function SectionNav<T extends string>({ title, items, active, onSelect }: {
  title: string
  items: SectionNavItem<T>[]
  active: T
  onSelect: (id: T) => void
}) {
  return (
    <Box w="240px" flexShrink={0} borderRight="1px solid" borderColor="border.default"
      display="flex" flexDirection="column" overflow="hidden">
      <Flex align="center" px="16px" py="10px" borderBottom="1px solid" borderColor="border.default" flexShrink={0}>
        <Text textStyle="label" color="fg.muted">{title}</Text>
      </Flex>
      <Box as="nav" aria-label={title} overflowY="auto" flex="1">
        {items.map(item => {
          const on = item.id === active
          return (
            <Box
              key={item.id}
              role="button"
              tabIndex={0}
              aria-current={on ? 'page' : undefined}
              px="16px"
              py="12px"
              cursor="pointer"
              bg={on ? 'bg.hover' : 'transparent'}
              borderLeft={on ? '3px solid' : '3px solid transparent'}
              borderLeftColor={on ? 'accent.solid' : undefined}
              borderBottom="1px solid"
              borderBottomColor="border.subtle"
              onClick={() => onSelect(item.id)}
              onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(item.id) } }}
              _hover={{ bg: 'bg.hover' }}
            >
              <Text textStyle="bodySmall" fontWeight={600} color={on ? 'accent.solid' : 'fg.default'}>
                {item.label}
              </Text>
              {item.caption ? (
                <Code textStyle="codeSmall" color="fg.muted" mt="2px" display="block"
                  overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                  {item.caption}
                </Code>
              ) : null}
            </Box>
          )
        })}
      </Box>
    </Box>
  )
}
