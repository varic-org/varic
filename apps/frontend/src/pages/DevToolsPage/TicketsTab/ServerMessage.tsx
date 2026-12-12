import { useId } from 'react'
import { Box, Code, Text } from '@varic/ui'

/** A server's own words, quoted: neutral rather than red, so it reads as a quote and not
 *  as a second alarm. Scrollable by keyboard. App-local until a second surface needs it. */
export function ServerMessage({ caption, text }: { caption: string; text: string }) {
  const id = useId()
  return (
    <Box>
      <Text id={id} textStyle="caption" color="fg.muted">{caption}</Text>
      <Box
        role="group"
        aria-labelledby={id}
        tabIndex={0}
        mt="6px"
        p="8px 10px"
        maxH="160px"
        overflowY="auto"
        bg="bg.subtle"
        border="1px solid"
        borderColor="border.default"
        borderRadius="6px"
        _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
      >
        <Code variant="plain" textStyle="codeSmall" color="fg.default" whiteSpace="pre-wrap" wordBreak="break-word" display="block">
          {text}
        </Code>
      </Box>
    </Box>
  )
}
