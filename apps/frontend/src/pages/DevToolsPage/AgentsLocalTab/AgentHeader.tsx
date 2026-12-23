// The top of an agent's page: its name and state, the Activity / Chats / Usage tabs, its actions and
// the capabilities toggle; in a sub-view (Memory, Edit instructions) a way back and the sub-view's
// title instead. It sizes to its pane: narrow, the tabs take a second line and Message drops its
// words, so it never grows past two lines.
// The name is a focus target (tabIndex -1, never a tab stop): opening an agent lands there.
import type { Ref } from 'react'
import { Badge, Box, Button, Flex, Menu, MenuContent, MenuItem, MenuTrigger, SegmentedControl, Text } from '@varic/ui'
import { ChevronLeft, MessageSquare, MoreHorizontal, PanelRight } from '@varic/ui/icons'
import type { LocalAgent } from '../../../services/agentsLocalTypes'
import { EXTENSION_LABEL, isExtensionBuilder } from './extensionBuilder'
import { StatusChip } from './threadParts'
import { NEEDS_APPROVAL } from './runRows'

export type AgentView = 'activity' | 'chats' | 'usage' | 'memory' | 'instructions'
export const TABS = [['activity', 'Activity'], ['chats', 'Chats'], ['usage', 'Usage']] as const
export const INSPECTOR_ID = 'agent-details'

const WIDE = '@container (min-width: 640px)'
const WORDS = '@container (min-width: 820px)'

interface AgentHeaderProps {
  agent: LocalAgent
  view: AgentView
  chats: number | null
  details: boolean
  headingRef?: Ref<HTMLHeadingElement>
  /** A sub-view's title and its way back to the agent; no tabs or actions then. */
  sub?: { title: string; onBack: () => void }
  onView: (v: AgentView) => void
  onMessage: () => void
  onDetails: () => void
  onMemory: () => void
  onInstructions: () => void
  onDelete: () => void
  onOpenFolder?: () => void
}

function stateOf(agent: LocalAgent) {
  if (agent.waiting) return { tone: 'waiting', label: NEEDS_APPROVAL } as const
  if (agent.working) return { tone: 'working', label: agent.working > 1 ? `${agent.working} working` : 'Working' } as const
  const s = agent.last_turn?.status
  return s === 'failed' ? { tone: 'failed', label: 'Last run failed' } as const : s === 'queued' ? { tone: 'queued', label: 'Queued' } as const : null
}

// The design system's tabs (roving focus, arrow keys), drawn as full-height underlined tabs.
const UNDERLINE = { display: 'inline-flex', alignSelf: 'stretch', bg: 'transparent', p: 0, gap: '4px', borderRadius: 0,
  '& > button': { h: 'auto', minH: '44px', px: '10px', borderRadius: 0, fontSize: '15px', fontWeight: 600 },
  '& > button[aria-selected=true]': { bg: 'transparent', boxShadow: 'inset 0 -2px 0 var(--chakra-colors-accent-solid)' } } as const

export function AgentHeader({ agent, view, chats, details, headingRef, sub, onView, onMessage, onDetails, onMemory, onInstructions, onDelete, onOpenFolder }: AgentHeaderProps) {
  const general = agent.name === 'General'
  const state = stateOf(agent)
  const toggle = <Button size="sm" variant="ghost" w="30px" h="30px" minW="30px" p="0" flexShrink={0} aria-label={details ? 'Hide capabilities' : 'Show capabilities'}
    aria-expanded={details} aria-controls={INSPECTOR_ID} color={details ? 'accent.solid' : 'fg.muted'} bg={details ? 'accent.subtle' : undefined}
    onClick={onDetails}><PanelRight size={16} /></Button>
  if (sub) return <Flex align="center" gap="10px" pl="32px" pr="24px" h="60px" flexShrink={0} borderBottomWidth="1px" borderColor="border.subtle">
    <Button variant="ghost" size="sm" h="auto" px="0" gap="2px" color="fg.muted" fontWeight={500} fontSize="13px" bg="transparent"
      _hover={{ bg: 'transparent', color: 'fg.default' }} onClick={sub.onBack}><ChevronLeft size={16} />{agent.name}</Button>
    <Text as="span" color="border.default" aria-hidden>/</Text>
    <Text as="h2" fontSize="20px" fontWeight={600} letterSpacing="-0.01em" truncate>{sub.title}</Text>
    <Box flex="1" />{toggle}
  </Flex>
  return <Box flexShrink={0} borderBottomWidth="1px" borderColor="border.subtle" css={{ containerType: 'inline-size' }}>
    <Flex align="center" columnGap="10px" pl="32px" pr="24px" minH="60px" css={{ flexWrap: 'wrap', [WIDE]: { flexWrap: 'nowrap' } }}>
      <Flex align="center" gap="10px" minW="0" flex="1 1 0" minH="56px" css={{ [WIDE]: { flex: '0 1 auto' } }}>
        <Text as="h1" ref={headingRef} tabIndex={-1} outline="none" fontSize="20px" fontWeight={600} letterSpacing="-0.01em" truncate minW="0" maxW="280px"
          title={agent.name}>{agent.name}</Text>
        {isExtensionBuilder(agent) && <Badge size="sm">{EXTENSION_LABEL}</Badge>}
        {state && <StatusChip tone={state.tone}>{state.label}</StatusChip>}
      </Flex>
      <Box order={3} flexBasis="100%" flexShrink={0} alignSelf="stretch" display="flex" css={{ [WIDE]: { order: 0, flexBasis: 'auto', ml: '10px' } }}>
        <SegmentedControl semantics="tabs" aria-label="Agent views" css={UNDERLINE} value={view} onChange={v => onView(v as AgentView)}
          items={TABS.map(([k, label]) => ({ value: k, label: k === 'chats' && chats !== null ? `${label} ${chats}` : label }))} /></Box>
      <Flex ml="auto" align="center" gap="4px" flexShrink={0} order={2} css={{ [WIDE]: { order: 0 } }}>
        <Button size="sm" variant="outline" maxW="220px" gap="6px" aria-label={`Message ${agent.name}`} onClick={onMessage}>
          <MessageSquare size={14} /><Text as="span" truncate color="inherit" display="none" css={{ [WORDS]: { display: 'inline' } }}>Message {agent.name}</Text></Button>
        {!general && <Menu positioning={{ placement: 'bottom-end' }}>
          <MenuTrigger asChild><Button size="sm" variant="ghost" w="30px" h="30px" minW="30px" p="0" color="fg.muted" aria-label="More actions"><MoreHorizontal size={16} /></Button></MenuTrigger>
          <MenuContent>
            {onOpenFolder && <MenuItem value="folder" onClick={onOpenFolder}>Open folder</MenuItem>}
            <MenuItem value="instructions" onClick={onInstructions}>Edit instructions</MenuItem>
            <MenuItem value="memory" onClick={onMemory}>Memory</MenuItem>
            {!isExtensionBuilder(agent) && <MenuItem value="delete" tone="danger" disabled={agent.working > 0} onClick={onDelete}>Delete agent</MenuItem>}
          </MenuContent>
        </Menu>}
        {general && onOpenFolder && <Button size="sm" variant="ghost" onClick={onOpenFolder}>Open folder</Button>}
        {toggle}
      </Flex>
    </Flex>
  </Box>
}
