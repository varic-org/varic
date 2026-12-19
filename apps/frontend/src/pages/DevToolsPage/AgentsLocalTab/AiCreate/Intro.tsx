// The empty chat: what to ask, and three starts that send on a click.
import { Button, Flex, Text } from '@varic/ui'

export const EXAMPLES = ['Review new pull requests and leave comments', 'Post a daily summary of commits in Slack', 'Triage new issues and label them']

export function Intro({ disabled, onPick }: { disabled: boolean; onPick: (text: string) => void }) {
  return <Flex direction="column" gap="8px" pt="8px">
    <Text as="h3" fontSize="16px" fontWeight={600}>Describe the agent you want</Text>
    <Text fontSize="13.5px" color="fg.muted" lineHeight="1.5">I’ll ask a few questions, check what’s connected, then fill in the setup for you.</Text>
    <Flex direction="column" align="flex-start" gap="8px" mt="8px">
      {EXAMPLES.map(e => <Button key={e} size="sm" variant="outline" h="auto" minH="30px" py="6px" px="12px" borderRadius="full" fontSize="13px"
        fontWeight={500} whiteSpace="normal" textAlign="left" disabled={disabled} onClick={() => onPick(e)}>{e}</Button>)}
    </Flex>
  </Flex>
}
