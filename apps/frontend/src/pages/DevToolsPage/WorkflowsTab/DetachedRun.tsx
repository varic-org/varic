/** A run whose workflow no longer exists, shown on the list to be read: its status, why it
 *  failed, and what each step did. There is no canvas to open it on, so nothing here acts.
 */
import { Box, Flex, Text } from '../../../design-system'
import { X } from '@varic/ui/icons'
import { IconButton } from '../../../design-system/components/IconButton'
import type { WorkflowRunDetail } from '../../../services/workflowService'
import { useCanvasPalette, MONO } from './workflowCanvas'
import { relTime, durationOf, statusLabel } from './workflowFormat'

export function DetachedRun({ run, onClose }: { run: WorkflowRunDetail; onClose: () => void }) {
  const pal = useCanvasPalette()
  const tone = (status: string) => pal.runStatusColor[status] ?? pal.muted
  const why = run.error || run.reason
  return (
    <Box role="region" aria-label={`Run #${run.id}`} mx="32px" mt="20px" p="14px 16px" border="1px solid"
      borderColor="border.default" borderRadius="12px" bg="bg.surface" style={{ maxWidth: '1120px' }}>
      <Flex align="center" gap="10px">
        <Text fontFamily={MONO} fontSize="13px" color="fg.muted">Run #{run.id}</Text>
        <Box w="9px" h="9px" borderRadius="50%" style={{ background: tone(run.status) }} />
        <Text fontSize="13px" fontWeight={700} style={{ color: tone(run.status) }}>{statusLabel(run.status)}</Text>
        <Text fontSize="12px" color="fg.muted">
          {[durationOf(run.started_at, run.completed_at), relTime(run.completed_at ?? run.started_at)].filter(Boolean).join(' · ')}
        </Text>
        <Box ml="auto"><IconButton aria-label="Close run" onClick={onClose}><X size={14} /></IconButton></Box>
      </Flex>
      <Text fontSize="12.5px" color="fg.muted" mt="6px">This run’s workflow no longer exists, so the run can only be read.</Text>
      {why && <Text fontSize="13px" color="danger.solid" mt="8px" whiteSpace="pre-wrap" wordBreak="break-word">{why}</Text>}
      {run.node_runs.length > 0 && (
        <Box mt="10px" borderTop="1px solid" borderColor="border.subtle">
          {run.node_runs.map(nr => (
            <Flex key={nr.id} align="baseline" gap="12px" py="7px" borderBottom="1px solid" borderColor="border.subtle">
              <Text fontFamily={MONO} fontSize="12px" color="fg.default" w="150px" flexShrink={0} overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap" title={nr.node_id}>{nr.node_id}</Text>
              <Text fontSize="12px" fontWeight={700} w="84px" flexShrink={0} style={{ color: tone(nr.status) }}>{statusLabel(nr.status)}</Text>
              <Text fontSize="12px" color="fg.muted" flex="1" minW="0" wordBreak="break-word">{nr.error}</Text>
            </Flex>
          ))}
        </Box>
      )}
    </Box>
  )
}
