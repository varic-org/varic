import { useEffect, useMemo, useState } from 'react'
import { Box, Flex, Text, Grid, Button } from '@varic/ui'
import { GitBranch, Plus } from '@varic/ui/icons'
import { EmptyState } from '../../../design-system/components/EmptyState'
import { devtoolsService } from '../../../services'
import type { ConversationSummary, Stream } from '../../../services/devtoolsService'
import { StreamCard } from './StreamCard'
import { CreateStreamModal } from './CreateStreamModal'

// The STREAMS page — the stream-cards grid and nothing else. It carried the omnibox and
// the pinned General chats until General chat became its own rail item and the landing:
// those went with the chat pane, and this page no longer touches the General lane at all
// (docs/private/GENERAL_CHAT_SPLIT_PLAN.md §3). See docs/private/STREAMS_UX_REDESIGN_PLAN.md §3
// and docs/mocks/streams-ux-mock.html (the fidelity contract) for the cards themselves.
export default function Home({
  projectId,
  streams,
  onOpenStream,
  onNewChatInStream,
  onStreamsChanged,
  onActionError,
}: {
  projectId: number
  streams: Stream[]
  // Open a stream room; convId (when known) opens that conversation directly.
  onOpenStream: (id: number, convId?: string) => void
  // Open a stream room in a guaranteed FRESH chat (the card's ＋ New chat action).
  onNewChatInStream: (id: number) => void
  onStreamsChanged: () => void
  /** Stream-action failures (discard from a card's ⋯ menu) land in DevToolsPage's error toast. */
  onActionError: (msg: string) => void
}) {
  // Per-stream conversation lists, one per stream id. No batch endpoint
  // exists, so fetch concurrently on mount — frontend-only, bounded by stream count.
  // Tri-state per lane (fidelity finding 2): key ABSENT = fetch in flight (card shows a
  // quiet loading dash), value null = fetch FAILED (quiet degraded text), array = loaded
  // (and only then may "No chats yet" render). Before this, `latest === null` conflated
  // in-flight with empty, so cards flashed an authoritative-looking "No chats yet" until
  // their fetch resolved — and a failed fetch showed it permanently.
  const [convs, setConvs] = useState<Record<string, ConversationSummary[] | null>>({})
  const streamIdsKey = useMemo(() => streams.map(s => s.id).join(','), [streams])
  useEffect(() => {
    let cancelled = false
    const load = (sid: number) => {
      const key = String(sid)
      devtoolsService.listConversations(projectId, sid)
        .then(list => { if (!cancelled) setConvs(prev => ({ ...prev, [key]: list })) })
        // Keep any previously loaded list over a late failure (stale beats degraded);
        // only a lane with no data yet is marked failed.
        .catch(() => { if (!cancelled) setConvs(prev => (key in prev ? prev : { ...prev, [key]: null })) })
    }
    streamIdsKey.split(',').filter(Boolean).forEach(id => load(parseInt(id, 10)))
    return () => { cancelled = true }
  }, [projectId, streamIdsKey])
  const laneState = (key: string): 'loading' | 'error' | 'ready' =>
    !(key in convs) ? 'loading' : convs[key] === null ? 'error' : 'ready'

  const latestOf = (list: ConversationSummary[] | null | undefined): ConversationSummary | null => {
    if (!list || list.length === 0) return null
    return list.reduce((a, b) => new Date(a.latest_activity).getTime() >= new Date(b.latest_activity).getTime() ? a : b)
  }

  const [createOpen, setCreateOpen] = useState(false)

  return (
    <Box flex="1" overflowY="auto" p="28px 32px">
      <Text
        textStyle="caption"
        fontSize="11px"
        fontWeight={600}
        letterSpacing="0.08em"
        textTransform="uppercase"
        color="fg.muted"
        mb="10px"
      >
        Workstreams — rooms working toward shipping one thing
      </Text>

      {streams.length === 0 && (
        <Box mb="10px">
          <EmptyState compact icon={<GitBranch size={28} strokeWidth={1.5} />} title="No workstreams yet." />
        </Box>
      )}

      <Grid templateColumns="repeat(auto-fill, minmax(270px, 1fr))" gap="14px" maxW="1160px">
        {streams.map(s => {
          const latest = latestOf(convs[String(s.id)])
          return (
            <StreamCard
              key={s.id}
              projectId={projectId}
              stream={s}
              latest={latest}
              convState={laneState(String(s.id))}
              onOpen={() => onOpenStream(s.id, latest?.id)}
              onNewChat={() => onNewChatInStream(s.id)}
              onStreamsChanged={onStreamsChanged}
              onActionError={onActionError}
            />
          )
        })}
        <Button
          variant="plain"
          onClick={() => setCreateOpen(true)}
          display="flex"
          flexDirection="column"
          alignItems="center"
          justifyContent="center"
          gap="6px"
          minH="120px"
          h="auto"
          border="1px dashed"
          borderColor="border.default"
          borderRadius="10px"
          color="fg.muted"
          fontSize="13px"
          fontWeight={600}
          _hover={{ color: 'fg.default', borderColor: 'fg.muted' }}
        >
          <Flex align="center" gap="6px"><Plus size={15} /> New workstream</Flex>
        </Button>
      </Grid>

      {createOpen && (
        <CreateStreamModal
          projectId={projectId}
          streams={streams}
          onClose={() => setCreateOpen(false)}
          onCreated={(s) => { setCreateOpen(false); onStreamsChanged(); onOpenStream(s.id) }}
        />
      )}
    </Box>
  )
}
