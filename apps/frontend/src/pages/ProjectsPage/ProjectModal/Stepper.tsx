import { Fragment } from 'react'
import { Box, Flex, Text } from '@varic/ui'

interface StepperProps {
  steps: string[]
  current: number
}

// Numbered stepper: active = accent filled, done = accent-subtle + check, upcoming = muted.
export function Stepper({ steps, current }: StepperProps) {
  return (
    <Flex align="center" px="28px" pt="16px" pb="6px" gap="0">
      {steps.map((title, i) => {
        const active = i === current
        const done = i < current
        return (
          <Fragment key={title}>
            <Flex align="center" gap="8px" flexShrink="0">
              <Flex
                align="center"
                justify="center"
                w="24px"
                h="24px"
                borderRadius="full"
                border="1.5px solid"
                flexShrink="0"
                fontSize="12px"
                fontWeight="600"
                borderColor={active || done ? 'accent.solid' : 'border.default'}
                bg={active ? 'accent.solid' : done ? 'accent.subtle' : 'bg.surface'}
                color={active ? 'fg.onAccent' : done ? 'accent.solid' : 'fg.muted'}
              >
                {done ? '✓' : i + 1}
              </Flex>
              <Text
                fontSize="12px"
                fontWeight="600"
                whiteSpace="nowrap"
                color={active ? 'fg.default' : 'fg.muted'}
              >
                {title}
              </Text>
            </Flex>
            {i < steps.length - 1 && (
              <Box
                flex="1"
                h="1.5px"
                mx="12px"
                minW="18px"
                bg={done ? 'accent.solid' : 'border.default'}
              />
            )}
          </Fragment>
        )
      })}
    </Flex>
  )
}
