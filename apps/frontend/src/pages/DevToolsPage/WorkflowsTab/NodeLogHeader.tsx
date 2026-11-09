import { Box, Button, Flex, Text } from '@varic/ui'
import type { NodeRunRow, WorkflowRunDetail } from '../../../services/workflowService'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { headerNumbers } from './nodeLogRows'
import { NumberSegments } from './numberSegments'
import { DOCK_COLLAPSED_H } from './nodeLogRules'

const NO_MOTION = { '@media (prefers-reduced-motion: reduce)': { animation: 'none' } }

/** The dock's title bar: status dot · label · type · the numbers (cached suffix ON — this is
 *  where PR-3 §4 put it) · `following`/`paused` while live · Edit step · collapse · close.
 *  Collapsed, the bar itself is the expand target, as the debug drawer's is. */
export function NodeLogHeader({ nr, run, label, nodeType, live, following, collapsed, onEdit, onToggle, onClose }: {
  nr: NodeRunRow | undefined; run: WorkflowRunDetail; label: string; nodeType: string
  live: boolean; following: boolean; collapsed: boolean
  onEdit: () => void; onToggle: () => void; onClose: () => void
}) {
  const pal = useCanvasPalette()
  const dot = nr ? (pal.runStatusColor[nr.status] ?? pal.muted) : pal.runStatusColor.pending
  const stop = (e: React.MouseEvent) => e.stopPropagation()
  return (
    <Flex h={`${DOCK_COLLAPSED_H}px`} flexShrink={0} align="center" gap="10px" px="12px" minW="0"
      bg={pal.chipBg} borderBottom={collapsed ? 'none' : `1px solid ${pal.border}`}
      cursor={collapsed ? 'pointer' : 'default'} onClick={collapsed ? onToggle : undefined}>
      <Box w="8px" h="8px" borderRadius="50%" flexShrink={0} bg={dot} title={nr?.status.replace('_', ' ') ?? 'pending'} />
      <Text fontSize="13px" fontWeight={600} whiteSpace="nowrap">{label}</Text>
      <Text fontFamily={MONO} fontSize="11px" color={pal.muted} whiteSpace="nowrap">{nodeType}</Text>
      <Text fontFamily={MONO} fontSize="11px" color={pal.text} flex="1" minW="0" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
        <NumberSegments segs={headerNumbers(nr, run)} pal={pal} />
      </Text>
      <Flex align="center" gap="4px" ml="auto" flexShrink={0} onClick={stop}>
        {live && (
          <Flex align="center" gap="5px" px="6px" fontFamily={MONO} fontSize="11px" color={following ? pal.accent : pal.muted}
            title={following ? 'New lines scroll into view' : 'Scroll to the bottom to follow again'}>
            <Box w="7px" h="7px" borderRadius="50%" bg="currentColor" opacity={following ? 1 : 0.5}
              animation={following ? 'pulse 1.2s ease-in-out infinite' : undefined} css={NO_MOTION} />
            {following ? 'following' : 'paused'}
          </Flex>
        )}
        <Button variant="ghost" size="sm" onClick={onEdit} title="Closes the run and opens this step's settings">Edit step</Button>
        <Button variant="ghost" size="sm" onClick={onToggle}
          aria-label={collapsed ? 'Expand step log' : 'Collapse step log'} aria-expanded={!collapsed} title={collapsed ? 'Expand' : 'Collapse'}>
          {collapsed ? '▴' : '▾'}
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close step log" title="Close">✕</Button>
      </Flex>
    </Flex>
  )
}
