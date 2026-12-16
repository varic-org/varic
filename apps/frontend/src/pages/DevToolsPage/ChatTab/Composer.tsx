import React from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { isAppBackendHost } from '../../../utils/runnerStatus'
import type { CatalogModel } from '../../../components/modelCatalog'
import { sendBlock } from '../../../components/ModelPicker'
import { useOpenHarness } from '../navigation'
import { MODE_TONE } from './modes'
import type { ComposerProps } from './composerArgs'
import { renderModeRow } from './composerModeRow'
import { renderAttachStrip } from './composerAttachments'
import { renderSendBlock } from './composerBlocked'
import { renderComposerCard } from './composerCard'
import { ContextNote, ContextRing } from './ContextRing'
import { useChatContext } from './useChatContext'

// ─── The composer ─────────────────────────────────────────────────────────────
// The shell: every piece of state the composer derives, and the element tree that
// arranges the three view modules. The modules are plain functions (composerModeRow,
// composerAttachments, composerCard), so this file still owns the whole React tree —
// and, more to the point, every HOOK. Nothing below moved into a callee.

export function Composer({
  micError,
  setMicError,
  selectedModel,
  setSelectedModel,
  selectedEffort,
  setSelectedEffort,
  selectedThinking,
  setSelectedThinking,
  onWorkspace = false,
  pickerScope,
  catalog,
  chatDefaultModel,
  noAI = false,
  connectedProviders,
  connect,
  runnableRuntimes,
  effortRuntimes,
  teamKeyNote,
  providerSources,
  isLocal = false,
  loading,
  conversationId,
  convStats,
  isFocused,
  setIsFocused,
  input,
  setInput,
  isRecording,
  isTranscribing,
  committedTextRef,
  handleSend,
  handleToggleRecording,
  micHovered,
  setMicHovered,
  councilLoading,
  handleInvokeDevConsul,
  extracting,
  handleExtractTickets,
  hasExchange,
  alreadyExtracted,
  opensPlan,
  stopReady,
  handleStop,
  sendHovered,
  setSendHovered,
  sendActive,
  setSendActive,
  showAttach,
  attachPolicy,
  attachments,
  onAddFiles,
  onRemoveAttachment,
  attachError,
  setAttachError,
  dropActive,
  setDropActive,
  chatSources,
  selectedSources,
  setSelectedSources,
  sourcesUnreached,
  retrySources,
  isGeneral,
  chatEmpty,
  onOpenIntegrations,
  mode,
  setMode,
  modeChips,
  scope,
  onCompressed,
}: ComposerProps) {
  // The picker reads the live catalog and nothing else. Before it loads there are no rows:
  // a static list here was a Claude list, which preselected a vendor nobody picked.
  const catalogModels: CatalogModel[] = React.useMemo(() => catalog ?? [], [catalog])
  const openHarness = useOpenHarness()
  const ctxView = useChatContext({
    conversationId, scope, context: convStats.context, picked: selectedModel || chatDefaultModel || '',
    streaming: loading, catalog: catalogModels, onCompressed,
  })

  // FB-24: name what "Project default" actually is. The id comes from the server;
  // the NAME comes from the catalog row. A resolved id with no catalog row (retired
  // model, catalog still loading) leaves resolvedRow undefined and the picker falls
  // back to the plain label — a raw model id must never surface in the composer.
  const resolvedDefaultModelId = chatDefaultModel
  const resolvedRow = resolvedDefaultModelId
    ? catalogModels.find(m => m.id === resolvedDefaultModelId)
    : undefined

  // Send is blocked while the mic is active — recording/transcribing must resolve first
  // so the async transcript can't be orphaned by an interleaved send. An attachment with
  // no text is still a valid send. Phase 2a: also blocked while a non-desktop size is mid-draw
  // (serialize — the shared abort slot means one size at a time).
  // …and while the model this chat is on cannot answer for this project: the picker would
  // not offer it, so the composer does not send it.
  const blocked = sendBlock(
    { model: selectedModel, defaultModel: chatDefaultModel, noAI },
    catalogModels, { connectedProviders, runnableRuntimes },
  )
  // …and while Compress now is folding this chat: the send would race the summary.
  const canSend = (!!input.trim() || attachments.length > 0) && !isRecording && !isTranscribing && !blocked
    && !ctxView.compressing
  const showCost = convStats.tokens > 0 || (convStats.cost ?? 0) > 0
  // The mode row stays put while you type — unlike the old prefill chips (which
  // HAD to vanish, since pasting text over a draft would destroy it), arming a
  // mode never touches the draft, so hiding it mid-sentence would only put the
  // control out of reach at the exact moment you want it. In General the roster is
  // EMPTY, so renderModeRow draws no chip group at all — not a row with nothing in it.
  const showModeChips = !loading && modeChips.length > 0

  const armedChip = mode ? modeChips.find(c => c.mode === mode && c.armable) : undefined
  // The armed mode's own tone. Undefined while unarmed, which is exactly when the
  // composer should be back on its ordinary accent/border chrome.
  const armedTone = armedChip ? MODE_TONE[armedChip.mode] : undefined

  // The visible paperclip FileButton's wrapper — the "+" menu's "Attach file…" item
  // opens the same OS picker by clicking through it.
  const attachWrapRef = React.useRef<HTMLSpanElement>(null)

  // Voice transcription runs on the server, so it's unavailable offline. Track the
  // browser connection so the idle mic can disable itself + show a tooltip when offline.
  const [isOnline, setIsOnline] = React.useState(() => typeof navigator === 'undefined' || navigator.onLine)
  React.useEffect(() => {
    const goOnline = () => setIsOnline(true)
    const goOffline = () => setIsOnline(false)
    window.addEventListener('online', goOnline)
    window.addEventListener('offline', goOffline)
    return () => {
      window.removeEventListener('online', goOnline)
      window.removeEventListener('offline', goOffline)
    }
  }, [])
  // (Not inside the desktop app on its own backend: that server is on this computer.)
  const micIdleOffline = !isOnline && !isRecording && !isTranscribing && !isAppBackendHost()
  return (
    <Box
      borderTop={`1px solid ${colors.border}`}
      bg={colors.cardBg}
      px={{ base: '14px', md: '24px' }}
      py="12px"
      flexShrink={0}
    >
      <Box maxW="980px" mx="auto">
      {micError && (
        <Flex align="center" gap="6px" mb="10px">
          <Text
            fontFamily="body"
            fontSize="13px"
            color={colors.riskOff}
            lineHeight="1.45"
          >
            {micError}
          </Text>
          <Button
            variant="plain"
            onClick={() => setMicError(null)}
            color={colors.muted}
            cursor="pointer"
            fontSize="13px"
            px="2px"
            flexShrink={0}
            aria-label="Dismiss microphone error"
          >
            <X size={12} />
          </Button>
        </Flex>
      )}
      {renderModeRow({
        selectedModel,
        setSelectedModel,
        selectedEffort,
        setSelectedEffort,
        selectedThinking,
        setSelectedThinking,
        connectedProviders,
        connect,
        runnableRuntimes,
        effortRuntimes,
        teamKeyNote,
        providerSources,
        pickerScope,
        isLocal,
        onWorkspace,
        loading,
        convStats,
        mode,
        setMode,
        modeChips,
        catalogModels,
        resolvedDefaultModelId,
        resolvedRow,
        noAI,
        openHarness,
        showCost,
        showModeChips,
        contextRing: <ContextRing view={ctxView} streaming={loading} />,
      })}
      <ContextNote note={ctxView.note} />
      {renderSendBlock({ blocked, connect, chooseAI: openHarness })}
      {renderAttachStrip({
        showAttach,
        attachPolicy,
        attachments,
        onRemoveAttachment,
        attachError,
        setAttachError,
      })}
      {renderComposerCard({
        loading,
        conversationId,
        isFocused,
        setIsFocused,
        input,
        setInput,
        isRecording,
        isTranscribing,
        committedTextRef,
        handleSend,
        councilLoading,
        handleInvokeDevConsul,
        extracting,
        handleExtractTickets,
        hasExchange,
        alreadyExtracted,
        opensPlan,
        stopReady,
        handleStop,
        sendHovered,
        setSendHovered,
        sendActive,
        setSendActive,
        showAttach,
        attachPolicy,
        onAddFiles,
        dropActive,
        setDropActive,
        chatSources,
        selectedSources,
        setSelectedSources,
        sourcesUnreached,
        retrySources,
        isGeneral,
        chatEmpty,
        onOpenIntegrations,
        onWorkspace,
        micError,
        handleToggleRecording,
        micHovered,
        setMicHovered,
        canSend,
        armedChip,
        armedTone,
        attachWrapRef,
        micIdleOffline,
      })}
      </Box>
    </Box>
  )
}
