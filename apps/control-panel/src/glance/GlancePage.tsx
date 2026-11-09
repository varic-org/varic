import { Flex, Text, Button } from '@varic/ui'
import { colors } from '../design-system'
import PageShell from '../components/PageShell'
import { useNow } from './useNow'
import StatusBanner from './StatusBanner'
import NeedsAttention from './NeedsAttention'
import BoxesTable from './BoxesTable'
import HostWorkQueue from './HostWorkQueue'
import { useBoxes } from './useBoxes'
import type { AttentionItem, BoxAttentionItem } from '@varic/shared'

// The box verdicts reuse the attention worklist as-is; only the words in it differ.
function asAttention(a: BoxAttentionItem, i: number): AttentionItem {
  return {
    id: i,
    project_id: 0,
    project_name: a.subject,
    client: a.workspace_name,
    host: '',
    slug: '',
    status_label: a.status_label,
    last_error: '',
    reason: a.reason,
    severity: a.severity,
    heartbeat_age_seconds: null,
    can_retry: false,
  }
}

function SectionTitle({ children }: { children: string }) {
  return (
    <Text
      textStyle="h2"
      fontSize="12px"
      fontWeight={700}
      letterSpacing="0.5px"
      color={colors.muted}
      mt="32px"
      mb="8px"
    >
      {children}
    </Text>
  )
}

export default function GlancePage() {
  const { boxFleet, work, lastSuccessAt, pollFailed, paused, setPaused, refresh } = useBoxes()
  const now = useNow(1000)

  return (
    <PageShell>
      <Flex align="center" gap="12px" mb="20px">
        <Button
          variant="outline"
          onClick={() => setPaused(!paused)}
          textStyle="code"
          fontSize="14px"
          fontWeight={400}
          color={colors.accent}
          px="10px"
          py="4px"
          h="auto"
          minH="0"
          border="1px solid"
          borderColor={colors.border}
          borderRadius="6px"
          aria-label={paused ? 'resume polling' : 'pause polling'}
          title={paused ? 'Resume polling' : 'Pause polling'}
        >
          {paused ? '▶' : '⏸'}
        </Button>
        <Button
          variant="outline"
          onClick={() => refresh()}
          textStyle="code"
          fontSize="14px"
          fontWeight={400}
          color={colors.accent}
          px="10px"
          py="4px"
          h="auto"
          minH="0"
          border="1px solid"
          borderColor={colors.border}
          borderRadius="6px"
          aria-label="refresh now"
          title="Refresh now"
        >
          ⟳
        </Button>
      </Flex>

      <StatusBanner fleet={boxFleet} lastSuccessAt={lastSuccessAt} pollFailed={pollFailed} now={now} />

      {boxFleet && (
        <>
          <SectionTitle>{`BOXES (${boxFleet.boxes.length})`}</SectionTitle>
          <NeedsAttention
            items={boxFleet.needs_attention.map(asAttention)}
            emptyText="Every box is online, current and has room."
          />
          <BoxesTable rows={boxFleet.boxes} server={boxFleet.server_version} now={now} />
          <SectionTitle>{`BOX WORK (${work.length})`}</SectionTitle>
          <HostWorkQueue rows={work} now={now} />
        </>
      )}
    </PageShell>
  )
}
