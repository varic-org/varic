import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, Textarea } from '@varic/ui'
import { SendHorizontal } from '@varic/ui/icons'

// The one way to talk to setup: a brief before it starts, a message while it runs (read before
// its next step), an answer to its question, or a change once it is done.
//
// It borrows `composerCard.tsx`'s shell and NOTHING else. That file exports one render
// function taking about thirty-five arguments, all of them about a chat conversation:
// modes, a mic, attachments, a council, a ticket extractor, a Stop bound to a streaming
// turn. None of them exist here. So the chrome is copied and the toolbar holds the one
// control this surface actually has.

export function SetupComposer({ value, onChange, onSend, disabled, placeholder, focusKey = 0, leading }: {
  /** Owned by the page: the questions block's Send answers reads it for "Something else". */
  value: string
  onChange: (text: string) => void
  onSend: (text: string) => void
  disabled?: boolean
  placeholder: string
  /** Bump to put the caret here — "I'll tell you how" hands the page to the composer. */
  focusKey?: number
  /** The toolbar's left end: the Auto / Manual control, after the textarea in tab order. */
  leading?: ReactNode
}) {
  const [focused, setFocused] = useState(false)
  const ref = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { if (focusKey) ref.current?.focus() }, [focusKey])
  const canSend = value.trim().length > 0 && !disabled

  const send = () => {
    if (!canSend) return
    onSend(value.trim())
    onChange('')
  }

  return (
    <Box
      borderRadius="10px"
      border="1px solid"
      borderColor={focused ? 'accent.solid' : 'border.default'}
      bg="bg.canvas"
      overflow="hidden"
      boxShadow={focused ? 'focus' : undefined}
      w="100%"
      maxW="820px"
    >
      <Textarea
        ref={ref}
        value={value}
        onChange={e => onChange(e.target.value)}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
        }}
        placeholder={placeholder}
        aria-label="Message setup"
        minH="56px"
        maxH="140px"
        overflowY="auto"
        fontSize="14px"
        lineHeight="1.55"
        p="11px 14px 8px 14px"
        border="none"
        borderRadius="0"
        bg="transparent"
        resize="none"
        _focusVisible={{ boxShadow: 'none', outline: 'none' }}
      />
      <Flex align="center" justify="space-between" gap="8px" px="10px" py="6px" h="38px">
        <Box minW={0}>{leading}</Box>
        <Button
          variant="plain"
          onClick={send}
          disabled={!canSend}
          aria-label="Send"
          w="28px"
          h="28px"
          minH="28px"
          p="0"
          borderRadius="7px"
          color={canSend ? 'accent.solid' : 'fg.muted'}
          _hover={{ bg: 'bg.hover' }}
        >
          <SendHorizontal size={15} />
        </Button>
      </Flex>
    </Box>
  )
}
