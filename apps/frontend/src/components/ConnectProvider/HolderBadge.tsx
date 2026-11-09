// WHO holds a credential, said the same way everywhere it is said: each line of a provider card,
// the connect dialog's title, the confirm dialog's title and the who-choice cards. The team's
// ("Everyone in <workspace>") and this person's ("Only me · this computer") never look alike.
import { Badge, Flex, Text } from '@varic/ui'
import { FolderGit2, Laptop, Users } from '@varic/ui/icons'
import type { Who } from './holderParts'

const LOOK = {
  team: { tone: 'info', Icon: Users },
  mine: { tone: 'accent', Icon: Laptop },
  project: { tone: 'neutral', Icon: FolderGit2 },
} as const

export const holderText = (who: Who, workspace: string): string =>
  who === 'team' ? `Everyone in ${workspace || 'the workspace'}` : who === 'mine' ? 'Only me · this computer' : 'This project only'

/** One size on every line; a long workspace name is cut with an ellipsis, the whole on hover. */
export function HolderBadge({ who, workspace }: { who: Who; workspace: string }) {
  const { tone, Icon } = LOOK[who]
  const words = holderText(who, workspace)
  return (
    <Badge tone={tone} size="md" shape="pill" whiteSpace="nowrap" flexShrink={0} maxW={{ base: '45%', md: '240px' }} title={words}>
      <Flex as="span" align="center" gap="5px" minW="0"><Icon size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
        <Text as="span" truncate>{words}</Text></Flex>
    </Badge>
  )
}
