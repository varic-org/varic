// What can start an agent, as the inspector's "Add trigger" menu lists it.
import type { ReactElement } from 'react'
import { Box, Flex, Menu, MenuContent, MenuItem, MenuTrigger, Text } from '@varic/ui'
import { AtSign, Clock, Eye, GitPullRequest, MessageSquare, Plug, Sparkles, Split } from '@varic/ui/icons'
import type { CardKind } from '../triggerConfig'
import { SCHEDULED_CHECK } from '../threadParts'

export const KIND_ICON = { schedule: Clock, mention: AtSign, match: MessageSquare, router: Split, webhook: Plug, github: GitPullRequest, watch: Eye, check: Sparkles }

/** `name`: the kind, as its card says it; `title`: the menu's line. */
/** `apps`: the chat apps connected here ("Slack or Teams" when that is not known). */
export const KINDS: { kind: CardKind; name: string; title: string; eg: (bot: string, apps: string) => string }[] = [
  { kind: 'schedule', name: 'Schedule', title: 'On a schedule', eg: () => 'Every weekday at 09:00' },
  { kind: 'mention', name: 'Mention', title: 'When mentioned in chat', eg: (bot, apps) => `@${bot} in ${apps}` },
  { kind: 'watch', name: 'Watch a channel', title: 'On new messages in a channel', eg: () => 'Every message in #alerts' },
  { kind: 'github', name: 'GitHub', title: 'When something happens on GitHub', eg: () => 'A pull request opens' },
  { kind: 'match', name: 'Message match', title: 'When a message matches', eg: () => 'Words like “outage” in #support' },
  { kind: 'router', name: 'Router', title: 'Router', eg: bot => `@${bot} picks the right agent for each message` },
  { kind: 'webhook', name: 'Webhook', title: 'When another app calls its URL', eg: () => 'A webhook, from GitHub or anything else' },
]

export type Choice = CardKind | 'check'

interface KindMenuProps {
  bot: string
  /** The chat apps connected here; the examples name only those. */
  apps?: string
  /** Offer the Scheduled check too (an agent has at most one). */
  check: boolean
  onPick: (kind: Choice) => void
  children: ReactElement
}

export function KindMenu({ bot, apps, check, onPick, children }: KindMenuProps) {
  const items = [...KINDS.map(k => ({ value: k.kind as Choice, title: k.title, eg: k.eg(bot, apps || 'Slack or Teams') })),
    ...(check ? [{ value: 'check' as Choice, title: SCHEDULED_CHECK, eg: 'Looks on its own, read only, and suggests' }] : [])]
  return <Menu positioning={{ placement: 'bottom-start' }}>
    <MenuTrigger asChild>{children}</MenuTrigger>
    <MenuContent minW="260px">
      {items.map(k => { const Icon = KIND_ICON[k.value]; return <MenuItem key={k.value} value={k.value} onClick={() => onPick(k.value)}>
        <Flex align="flex-start" gap="10px" py="2px"><Box color="accent.solid" mt="2px"><Icon size={14} /></Box>
          <Box><Text fontSize="13px" fontWeight={600}>{k.title}</Text><Text fontSize="12px" color="fg.muted">{k.eg}</Text></Box></Flex>
      </MenuItem> })}
    </MenuContent>
  </Menu>
}
