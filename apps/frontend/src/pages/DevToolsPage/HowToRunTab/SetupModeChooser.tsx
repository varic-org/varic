import { useEffect, useRef } from 'react'
import type { Ref } from 'react'
import { Badge, Box, Button, Flex, Text } from '@varic/ui'
import { CHOOSER_PROMPT, TELL_YOU, TELL_YOU_LINE, TRY_IT, tryItLine } from './setupConversation'

// The first time only: how setup should start. One click commits; afterwards the page folds it
// to "You chose: …" and later runs never ask. The QuestionsBlock's gutter, because it is the
// same kind of thing — setup needs an answer — with two whole-row choices instead of options.

export function SetupModeChooser({ isLocal, needsModel, onTry, onTell }: {
  isLocal: boolean
  /** Trying needs the project's AI: off, saying why in the credentials step's words (the
   *  dock carries the button). '' when nothing is missing. */
  needsModel: string
  onTry: () => void
  onTell: () => void
}) {
  const first = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (!needsModel) first.current?.focus() }, [needsModel])
  return (
    <Box mb="24px">
      <Text id="setup-chooser-prompt" textStyle="bodySmall" color="fg.default" lineHeight="1.6"
        fontSize="14px" mb="12px">
        {CHOOSER_PROMPT}
      </Text>
      <Flex role="group" aria-labelledby="setup-chooser-prompt" direction="column" gap="8px"
        borderLeft="3px solid" borderLeftColor="accent.solid" pl="14px">
        <Choice buttonRef={first} label={TRY_IT} line={needsModel || tryItLine(isLocal)}
          recommended onClick={onTry} disabled={!!needsModel} />
        <Choice label={TELL_YOU} line={TELL_YOU_LINE} onClick={onTell} />
      </Flex>
    </Box>
  )
}

function Choice({ buttonRef, label, line, recommended, disabled, onClick }: {
  buttonRef?: Ref<HTMLButtonElement>
  label: string
  line: string
  recommended?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <Button ref={buttonRef} variant="outline" size="md" onClick={onClick} disabled={disabled} w="100%" h="auto"
      py="10px" justifyContent="flex-start" textAlign="left">
      <Flex direction="column" align="flex-start" gap="2px" minW={0}>
        <Flex align="center" gap="8px">
          <Text as="span" fontSize="13px" fontWeight={650} color="fg.default">{label}</Text>
          {recommended && <Badge tone="accent">Recommended</Badge>}
        </Flex>
        <Text as="span" fontSize="12px" fontWeight={400} color="fg.muted" whiteSpace="normal">{line}</Text>
      </Flex>
    </Button>
  )
}
