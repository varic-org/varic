// The one place a workspace's kind is said: the header's label, "Local · this computer" /
// "Cloud · <server>" in the menu and Settings, and where work started here runs.
import { Badge, Box, Button, Flex, Tooltip } from '@varic/ui'
import { Cloud, Laptop } from '@varic/ui/icons'
import { KIND_WORD, kindHere, placeText } from './kind'
import type { WorkspaceKind } from './kind'

export { KIND_WORD, kindHere, placeText }
export type { WorkspaceKind }

const ICON = { local: Laptop, cloud: Cloud }
const RUNS = {
  local: { text: 'Runs on this computer', tip: 'Stops when this computer sleeps or turns off.' },
  cloud: { text: 'Runs in the cloud', tip: 'Shared with your team.' },
}

export function KindBadge({ kind = kindHere() }: { kind?: WorkspaceKind }) {
  const Icon = ICON[kind]
  return (
    <Badge size="sm" shape="pill" variant="solid" flexShrink={0} bg={`place.${kind}`}>
      <Flex as="span" align="center" gap="4px" color="bg.canvas">
        <Icon size={12} aria-hidden />{KIND_WORD[kind]}
      </Flex>
    </Badge>
  )
}

/** The kind with its icon and place, as a menu heading and a Settings value say it. */
export function Place({ kind, host }: { kind: WorkspaceKind; host?: string }) {
  const Icon = ICON[kind]
  return (
    <Flex as="span" display="inline-flex" align="center" gap="5px" minW="0">
      <Icon size={12} aria-hidden style={{ flexShrink: 0 }} />
      <Box as="span" truncate>{placeText(kind, host)}</Box>
    </Flex>
  )
}

/** Beside a control that starts work. A button so the tooltip is reachable by keyboard. */
export function RunsWhere() {
  const kind = kindHere()
  const Icon = ICON[kind]
  return (
    <Tooltip label={RUNS[kind].tip} placement="top">
      <Button variant="plain" cursor="default" h="auto" minH="0" px="2px" gap="5px" flexShrink={0}
        display="inline-flex" alignItems="center" textStyle="caption" color="fg.muted">
        <Icon size={13} aria-hidden />{RUNS[kind].text}
      </Button>
    </Tooltip>
  )
}
