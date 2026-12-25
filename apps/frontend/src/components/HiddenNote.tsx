// What stands where an answer would be, for a reader who may not see it: a lock and one quiet
// sentence, no box. `live` announces it once, for a turn that is still running.
import { Flex, Text } from '@varic/ui'
import { Lock } from '@varic/ui/icons'

interface HiddenNoteProps {
  sentence: string
  live?: boolean
}

export function HiddenNote({ sentence, live }: HiddenNoteProps) {
  return (
    <Flex align="flex-start" gap="8px" role={live ? 'status' : undefined}>
      <Flex color="fg.muted" mt="3px" flexShrink={0} aria-hidden="true"><Lock size={14} /></Flex>
      <Text fontSize="13.5px" lineHeight="1.55" color="fg.muted">{sentence}</Text>
    </Flex>
  )
}
