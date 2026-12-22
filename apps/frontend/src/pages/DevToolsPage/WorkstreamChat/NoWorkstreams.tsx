import { useState } from 'react'
import { Box, Button, Text } from '@varic/ui'
import { GitBranch, Plus } from '@varic/ui/icons'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { CreateStreamModal } from './CreateStreamModal'

/** The Workstreams tab of a project that has none yet: where the first one is started. */
export function NoWorkstreams({ projectId, onCreated }: { projectId: number; onCreated: (id: number) => void }) {
  const [creating, setCreating] = useState(false)
  return (
    <Box flex="1" overflowY="auto" p="28px 32px">
      <Text textStyle="caption" fontSize="11px" fontWeight={600} letterSpacing="0.08em" textTransform="uppercase" color="fg.muted" mb="10px">
        Workstreams
      </Text>
      <Box mb="14px">
        <EmptyState compact icon={<GitBranch size={28} strokeWidth={1.5} />} title="No workstreams yet." />
      </Box>
      <Button variant="outline" gap="6px" onClick={() => setCreating(true)}><Plus size={15} /> New workstream</Button>
      {creating && (
        <CreateStreamModal projectId={projectId} streams={[]} onClose={() => setCreating(false)}
          onCreated={(s) => { setCreating(false); onCreated(s.id) }} />
      )}
    </Box>
  )
}
