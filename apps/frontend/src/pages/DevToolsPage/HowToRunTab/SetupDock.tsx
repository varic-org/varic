import type { ReactNode } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Sparkles } from '@varic/ui/icons'
import { Spinner } from '../../../design-system/components/Spinner'
import { SetupComposer } from './SetupComposer'
import { SetupStatusLine } from './SetupStatusLine'
import { MODEL_HINT, showsLive } from './setupLive'
import { dockLine, dockShowsStart, turnActive } from './setupConversation'
import { finishedVerified, savingResult } from './setupCopy'
import type { ModelGate } from '../Onboarding/onboardingState'
import { stopControl, stoppingNote } from './unwatchedCopy'
import type { SetupLiveStatus, SetupRecipe, SetupStatus } from '../../../services/devtoolsService/setupTypes'
import type { ThreadState } from './setupThread'

// The docked band: the composer, the page's ONE Stop, and the two controls that start a run.
//
// It is the only band on screen in every state including the loading shell, so it decides
// WHICH CONTROL IS TRUE RIGHT NOW:
//   · a run is going (streamed here or not) → what it is doing, and Stop. Nothing else: the
//     composer is how a person changes what it does, and it is always live.
//   · nothing is going → Start it up and Set up again. Hidden, not disabled, while a run or a
//     stop is in flight — a second capture pressed on top of the first is the bug this fixes.
//   · the first-time chooser is up, or "I'll tell you how" is waiting for the brief → no
//     buttons at all; the choice was made, and the composer is where it goes on.

export interface SetupDockProps {
  thread: ThreadState
  status: SetupStatus | null
  recipe: SetupRecipe | null
  loading: boolean
  /** A run is going, this tab's stream or one it only sees in the status. */
  running: boolean
  elapsedS: number
  canStop: boolean
  /** Stop has been taken and the run has not ended yet. */
  stopping: boolean
  /** The first-time mode chooser is on screen. */
  chooser: boolean
  placeholder: string
  draft: string
  onDraft: (text: string) => void
  focusKey: number
  /** This local project's AI is not ready: nothing can run, so nothing offers to. */
  needsModel: ModelGate | null
  onConnectModel: () => void
  onSend: (text: string) => void
  onCapture: () => void
  onReplay: () => void
  onStop: () => void
  /** The composer's toolbar: Auto / Manual and the setup model. */
  toolbar?: ReactNode
  /** What the run is doing right now (R733), the newer of the stream's and the poll's. */
  live?: SetupLiveStatus | null
}

export function SetupDock({
  thread, status, recipe, loading, running, elapsedS, canStop, stopping, chooser, placeholder,
  draft, onDraft, focusKey, needsModel, onConnectModel, onSend, onCapture, onReplay, onStop, toolbar, live,
}: SetupDockProps) {
  const idle = dockShowsStart({ running, stopping, loading, chooser, phase: thread.phase })
  const brake = stopControl(turnActive(thread, running))
  // The snapshot's line only while the run works or waits: an ended turn keeps its own words.
  const busy = turnActive(thread, running) || thread.phase === 'needs-you'
  // "Saving the result…" is work in progress: it spins like the run did.
  const saving = !stopping && !busy && savingResult(thread)
  return (
    <Box flexShrink={0} borderTop="1px solid" borderColor="border.default" bg="bg.surface"
      px="28px" pt="10px" pb="14px">
      {(running || stopping) && (
        <Flex align="center" gap="8px" maxW="820px" mx="auto" mb="8px" minH="28px">
          {saving ? <Spinner size={12} aria-label="Saving the result" /> : (
            <Box as="span" display="inline-flex" color="accent.solid" flexShrink={0} aria-hidden="true">
              <Sparkles size={14} />
            </Box>
          )}
          {!stopping && busy && showsLive(live) ? <SetupStatusLine snap={live} /> : (
            <Text fontSize="12px" color="fg.default" flex="1" minW={0}>
              {stopping ? stoppingNote(status?.running_kind, Boolean(status?.sandboxed)) : dockLine(thread, elapsedS)}
            </Text>
          )}
          {canStop && !stopping && !finishedVerified(thread) && (
            <Button variant="ghost" size="sm" onClick={onStop} aria-label={brake.name}>{brake.label}</Button>
          )}
        </Flex>
      )}
      <Box maxW="820px" mx="auto">
        {needsModel && !running && (
          // The chooser's own line already says why, so the sentence is said once.
          <Flex align="center" justify="flex-end" gap="8px" mb="8px" role="status">
            {!chooser && <Text fontSize="12px" color="fg.muted" flex="1" minW={0}>{needsModel.line}</Text>}
            {needsModel.title && <Button variant="solid" size="sm" onClick={onConnectModel}>{needsModel.title}</Button>}
          </Flex>
        )}
        {canStop && (
          <SetupComposer value={draft} onChange={onDraft} onSend={onSend} disabled={loading || (!!needsModel && !running)} placeholder={placeholder} focusKey={focusKey} leading={toolbar} />
        )}
        {canStop && !running && !stopping && !needsModel && !finishedVerified(thread) && (
          <Text fontSize="12px" color="fg.muted" mt="6px">{MODEL_HINT}</Text>
        )}
        {idle && (
          <Flex gap="8px" mt="8px" align="center" wrap="wrap">
            {/* Offered when there is something to replay — for a teammate's fresh clone that
                is the committed plan, and v2 leaves `recipe` null. */}
            {(recipe || status?.replayable) && (
              <Button variant="solid" size="sm" onClick={onReplay}>Start it up</Button>
            )}
            <Button variant="outline" size="sm" onClick={onCapture} disabled={!!needsModel}>Set up again</Button>
          </Flex>
        )}
      </Box>
    </Box>
  )
}
