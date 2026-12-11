// The small pieces the Slack dialog, the Agents card and the trigger form share.
import type { ReactNode } from 'react'
import { Box, Button, Flex, StatusBadge, Text, toaster } from '@varic/ui'
import { CircleAlert, Cloud, Info, Laptop } from '@varic/ui/icons'
import { agentsTriggerService as service } from '../../services/agentsTriggerService'
import type { SlackScope } from '../../services/agentsTriggerService'
import { connectionService } from '../../services/connectionService'
import type { ConnectionScope } from '../../services/connectionService'
import type { SlackConnection, SlackKind, SlackRefusal } from '../../services/agentsTriggerTypes'
import { badge } from './model'

export const KindIcon = ({ kind }: { kind: SlackKind }) => (kind === 'cloud' ? <Cloud size={16} /> : <Laptop size={16} />)

export function SlackBadge({ status }: { status: SlackConnection | null }) {
  const b = badge(status)
  return <StatusBadge label={b.label} tone={b.tone} />
}

/** Bold, in Slack's own words: what to click there. */
export const UI = ({ children }: { children: ReactNode }) => <Text as="span" fontWeight={600} color="fg.default">{children}</Text>

/** Numbered sub-steps, in Slack's own labels. */
export function Path({ items }: { items: ReactNode[] }) {
  return <Box as="ol" m="0" pl="20px" fontSize="13px" color="fg.muted" lineHeight="1.7">
    {items.map((x, i) => <li key={i}>{x}</li>)}
  </Box>
}

export function Note({ children }: { children: ReactNode }) {
  return <Flex gap="8px" align="flex-start" fontSize="13px" color="fg.muted">
    <Box mt="2px" flexShrink={0}><Info size={14} /></Box><Text as="span">{children}</Text>
  </Flex>
}

/** One failure: what happened, the one fix, its buttons, and Slack's own word under Details. */
export function Alert({ what, fix, slack, children }: { what: string; fix: ReactNode; slack?: string; children?: ReactNode }) {
  return <Flex role="alert" gap="10px" p="12px 14px" borderRadius="8px" bg="danger.subtle" color="danger.solid">
    <Box mt="2px" flexShrink={0}><CircleAlert size={16} /></Box>
    <Flex direction="column" gap="6px" flex="1" minW="0" color="fg.default">
      <Text fontWeight={600}>{what}</Text>
      <Text fontSize="13px" color="fg.muted">{fix}</Text>
      {children && <Flex gap="8px" wrap="wrap" align="center">{children}</Flex>}
      {slack && <Box as="details" fontSize="12px" color="fg.muted"><summary>Details from Slack</summary>
        <Text as="code" fontFamily="mono">{slack}</Text></Box>}
    </Flex>
  </Flex>
}

export async function copyText(text: string, done: string) {
  try { await navigator.clipboard.writeText(text); toaster.create({ description: done }) }
  catch { toaster.create({ description: 'Couldn’t copy here — select the text and copy it yourself' }) }
}

export async function manifestText(): Promise<string> {
  return JSON.stringify(await service.manifest(), null, 2)
}

export const connectionScope = (s: SlackScope): ConnectionScope =>
  'project_id' in s ? s.project_id : { workspaceId: s.workspace_id }

/** A save Slack refused carries which part to fix; anything else is a plain failure. */
export function refusalOf(e: unknown): SlackRefusal | null {
  const data = (e as { response?: { status?: number; data?: Partial<SlackRefusal> } }).response?.data
  return data && typeof data.code === 'string' ? data as SlackRefusal : null
}

/** "Add to Slack": the consent page opens in the system browser on the desktop. */
export async function startOAuth(scope: SlackScope): Promise<string> {
  try {
    const url = await connectionService.slackOAuthStart(connectionScope(scope))
    if (window.varic?.openExternal) window.varic.openExternal(url)
    else window.location.href = url
    return ''
  } catch (e) {
    const r = (e as { response?: { status?: number; data?: { detail?: unknown } } }).response
    const detail = r?.data?.detail
    return r?.status === 503 ? 'Add to Slack isn’t set up on this server — use your own Slack app.'
      : r?.status === 404 ? 'This isn’t available to you any more — reload the page and try again.'
        : r?.status === 409 && typeof detail === 'string' && detail.trim() ? detail
          : 'Couldn’t start Add to Slack. Please try again.'
  }
}

export const LinkButton = ({ onClick, children }: { onClick: () => void; children: ReactNode }) =>
  <Button variant="link" size="sm" onClick={onClick}>{children}</Button>
