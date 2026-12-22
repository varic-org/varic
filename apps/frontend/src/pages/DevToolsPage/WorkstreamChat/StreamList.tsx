import { useState } from 'react'
import { Box, Button, Flex, Link, Menu, Text } from '@varic/ui'
import { ChevronLeft, ChevronRight, GitBranch, MoreHorizontal, Plus } from '@varic/ui/icons'
import type { Stream } from '../../../services/devtoolsService'
import { Spinner } from '../AgentsLocalTab/threadParts'
import { relativeTime } from '../ChatTab/messages'
import { CreateStreamModal } from './CreateStreamModal'
import { useIssueLink } from './IssueLink'
import { useStreamActions } from './streamActions'

const KEY = 'varic.workstreamList'
/** Whether the list of workstreams is shown beside an open one; the choice is kept on this computer. */
export const listShown = () => { try { return localStorage.getItem(KEY) !== 'hidden' } catch { return true } }
export const keepListShown = (shown: boolean) => { try { localStorage.setItem(KEY, shown ? 'shown' : 'hidden') } catch { /* private mode: not kept */ } }
/** The workstream last open in a project on this computer: the one its tab opens again. */
export const lastWorkstream = (project: number | null) => { try { return Number(localStorage.getItem(`varic.workstream.last.${project}`)) || null } catch { return null } }
export const keepLastWorkstream = (project: number, stream: number) => { try { localStorage.setItem(`varic.workstream.last.${project}`, String(stream)) } catch { /* private mode: not kept */ } }

interface StreamListProps {
  projectId: number
  streams: Stream[]
  current: number
  onSelect: (id: number) => void
  onChanged: () => Promise<void> | void
  /** The open workstream was discarded: there is nothing left to show here. */
  onGone: () => void
  onError: (message: string) => void
  width: number
  /** Folded to a narrow strip that only opens it again. */
  collapsed: boolean
  onCollapse: (collapsed: boolean) => void
}

/** One workstream: its name and the branch its code is on; and its options. */
function Row({ stream, here, projectId, onSelect, onChanged, onGone, onError }: Omit<StreamListProps, 'streams' | 'current' | 'width' | 'collapsed' | 'onCollapse'> & { stream: Stream; here: boolean }) {
  const activity = stream.build.activity
  const actions = useStreamActions({ projectId, stream, onStreamsChanged: () => void onChanged(), onDiscarded: here ? onGone : undefined, onError })
  const issue = useIssueLink({ projectId, stream, onStreamsChanged: () => void onChanged(), onError })
  const pick = () => { if (!here) onSelect(stream.id) }
  const tip = `${stream.name} · ${stream.base_branch}${activity === 'waiting' ? ' · waiting for your approval' : activity === 'working' ? ' · the AI is working' : ''}`
  // Three lines: the name with its options at the right; the branch on a line of its own; when
  // it was created, with its ticket at the right, under the options.
  return <Flex role="group" aria-label={stream.name} direction="column" gap="1px" pl="8px" pr="6px" py="5px" borderRadius="7px" borderWidth="1px" title={tip}
    borderColor={here ? 'accent.solid/50' : 'transparent'} bg={here ? 'accent.subtle' : 'transparent'} _hover={here ? undefined : { bg: 'bg.hover' }}
    cursor={here ? undefined : 'pointer'} onClick={pick}>
    <Flex align="center" gap="4px" minW="0">
      <Button variant="ghost" size="sm" flex="1" minW="0" h="22px" minH="22px" p={0} justifyContent="flex-start" gap="6px" borderRadius="4px" _hover={{ bg: 'transparent' }}
        aria-current={here ? 'page' : undefined} onClick={e => { e.stopPropagation(); pick() }}>
        <Text as="span" truncate fontSize="13px" fontWeight={here ? 700 : 500} color={here ? 'accent.solid' : 'fg.default'}>{stream.name}</Text>
        {activity === 'waiting' && <Text as="span" flexShrink={0} px="6px" borderRadius="full" fontSize="10.5px" fontWeight={700} bg="warning.subtle" color="warning.solid">Needs you</Text>}
        {activity === 'working' && <Flex as="span" align="center" gap="4px" flexShrink={0} fontSize="10.5px" fontWeight={600} color="fg.muted"><Spinner />Working</Flex>}
      </Button>
      <Box flexShrink={0} onClick={e => e.stopPropagation()}><Menu>
        <Menu.Trigger asChild>
          <Button variant="ghost" w="22px" h="22px" minW="22px" p={0} borderRadius="6px" color="fg.muted" _hover={{ bg: 'bg.hover', color: 'fg.default' }}
            aria-label={`Workstream options for ${stream.name}`} title="Workstream options"><MoreHorizontal size={14} /></Button>
        </Menu.Trigger>
        <Menu.Content>{actions.renameItem}{issue.items}<Menu.Separator />{actions.discardItem}</Menu.Content>
      </Menu></Box>
    </Flex>
    {stream.base_branch && <Flex align="center" gap="4px" minW="0" color="fg.muted">
      <Box as="span" display="inline-flex" flexShrink={0}><GitBranch size={11} /></Box>
      <Text as="span" truncate fontFamily="mono" fontSize="11px">{stream.base_branch}</Text>
    </Flex>}
    <Flex align="center" gap="6px" minW="0" pr="2px">
      <Text flex="1" truncate fontSize="10.5px" color="fg.muted" title={`Created ${new Date(stream.created_at).toLocaleString()}`}>Created {relativeTime(stream.created_at)}</Text>
      {stream.issue?.url && <Link href={stream.issue.url} target="_blank" rel="noreferrer" flexShrink={0} fontFamily="mono" fontSize="10.5px" fontWeight={600} color="accent.solid"
        title={`${stream.issue.key}${stream.issue.title ? ` · ${stream.issue.title}` : ''} · opens in your browser`}
        aria-label={`Ticket ${stream.issue.key}, opens in your browser`} onClick={e => e.stopPropagation()}>{stream.issue.key}</Link>}
      {stream.issue && !stream.issue.url && <Text as="span" flexShrink={0} fontFamily="mono" fontSize="10.5px" fontWeight={600} color="fg.muted" title={`Ticket ${stream.issue.key}`}>{stream.issue.key}</Text>}
    </Flex>
    <Box onClick={e => e.stopPropagation()}>{actions.modals}{issue.modal}</Box>
  </Flex>
}

/** The project's workstreams beside the open one: a click switches, and a new one starts here. */
export function StreamList({ streams, current, width, collapsed, onCollapse, ...row }: StreamListProps) {
  const [creating, setCreating] = useState(false)
  const fold = <Button variant="ghost" size="sm" h="24px" w="24px" minW="24px" p={0} color="fg.muted" aria-expanded={!collapsed}
    aria-label={collapsed ? 'Expand the list of workstreams' : 'Collapse the list of workstreams'} title={collapsed ? 'Expand' : 'Collapse'}
    onClick={() => onCollapse(!collapsed)}>{collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}</Button>
  if (collapsed) return <Flex as="nav" aria-label="Workstreams" direction="column" align="center" w="36px" flexShrink={0} pt="8px" bg="bg.subtle">{fold}</Flex>
  return <Flex as="nav" aria-label="Workstreams" direction="column" flexShrink={0} minH="0" bg="bg.subtle" style={{ width }}>
    <Flex align="center" pl="14px" pr="6px" pt="8px" pb="6px" gap="2px">
      <Text flex="1" fontSize="11.5px" fontWeight={600} color="fg.muted" textTransform="uppercase" letterSpacing="0.04em">Workstreams</Text>
      <Button variant="ghost" size="sm" h="24px" px="6px" gap="4px" fontSize="12px" color="fg.default" aria-label="New workstream" onClick={() => setCreating(true)}><Plus size={13} />New</Button>
      {fold}
    </Flex>
    <Flex direction="column" gap="1px" px="6px" pb="10px" overflowY="auto" minH="0">
      {streams.map(s => <Row key={s.id} stream={s} here={s.id === current} {...row} />)}
    </Flex>
    {creating && <CreateStreamModal projectId={row.projectId} streams={streams} onClose={() => setCreating(false)}
      onCreated={s => { setCreating(false); void Promise.resolve(row.onChanged()).then(() => row.onSelect(s.id)) }} />}
  </Flex>
}
