import { Box, Button, Tooltip } from '@varic/ui'
import { ListChecks, SendHorizontal, Square } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import { ExtractCoach } from './ExtractCoach'
import type { ComposerCardArgs } from './composerArgs'

// ─── The composer's right group ───────────────────────────────────────────────
// Send/Stop and the workstream's Extract tickets button. renderSendControl stays a render
// FUNCTION, hover-driven like before it moved out of composerCard.tsx.

type SendControlArgs = Pick<ComposerCardArgs,
  'loading' | 'handleStop' | 'stopReady' | 'sendHovered' | 'setSendHovered' | 'sendActive' |
  'setSendActive' | 'handleSend' | 'canSend'>

function renderSendControl({
  loading, handleStop, stopReady, sendHovered, setSendHovered, sendActive, setSendActive,
  handleSend, canSend,
}: SendControlArgs) {
  return loading ? (
    <Button
      variant="plain"
      onClick={handleStop}
      // Stop means the AI stops, everywhere. Hosted: aborting the request ends
      // the turn. On this computer the turn outlives its stream, so Stop also
      // tells the server (`stopChatTurn`); nothing is saved for a stopped reply.
      aria-label="Stop generation"
      onMouseEnter={() => setSendHovered(true)}
      onMouseLeave={() => setSendHovered(false)}
      w="34px"
      h="34px"
      minW="34px"
      borderRadius="10px"
      border={`1px solid ${stopReady ? colors.riskOff : colors.border}`}
      bg={stopReady && sendHovered ? 'danger.subtle' : 'transparent'}
      color={stopReady ? colors.riskOff : colors.muted}
      cursor={stopReady ? 'pointer' : 'not-allowed'}
      display="flex"
      alignItems="center"
      justifyContent="center"
      flexShrink={0}
      opacity={stopReady ? 1 : 0.4}
      transition="background 0.15s, border-color 0.3s, color 0.3s, opacity 0.3s"
    >
      <Square size={12} fill="currentColor" />
    </Button>
  ) : (
    <Button
      variant="plain"
      onClick={handleSend}
      disabled={!canSend}
      aria-label="Send message"
      onMouseEnter={() => setSendHovered(true)}
      onMouseLeave={() => { setSendHovered(false); setSendActive(false) }}
      onMouseDown={() => setSendActive(true)}
      onMouseUp={() => setSendActive(false)}
      title="Send message"
      w="34px"
      h="34px"
      minW="34px"
      borderRadius="10px"
      bg={!canSend ? colors.sectionBg : colors.accent}
      border={`1px solid ${!canSend ? colors.border : colors.accent}`}
      color={!canSend ? colors.muted : 'accent.fg'}
      cursor={!canSend ? 'not-allowed' : 'pointer'}
      _disabled={{ opacity: 1 }}
      display="flex"
      alignItems="center"
      justifyContent="center"
      flexShrink={0}
      filter={sendActive && canSend
        ? 'brightness(0.78)'
        : sendHovered && canSend
        ? 'brightness(0.88)'
        : 'none'}
      transition="background 0.15s, filter 0.1s"
    >
      <SendHorizontal size={17} />
    </Button>
  )
}

type ExtractArgs = Pick<ComposerCardArgs,
  'conversationId' | 'hasExchange' | 'alreadyExtracted' | 'opensPlan' | 'loading' | 'extracting' |
  'canSend' | 'handleExtractTickets'>

// A workstream's way from talk to work, visible beside Send. Solid while it is the obvious
// next step (a reply landed, nothing typed, nothing extracted since); outline once the
// person is typing (Send takes the fill) or this exchange already became a draft.
// Unavailable stays focusable (aria-disabled, not disabled) so its tooltip says why.
// The accessible name is longer than the visible text on purpose: the plan pane's own
// "Extract tickets" button keeps that exact name to itself.
function ExtractTicketsButton({
  conversationId, hasExchange, alreadyExtracted, opensPlan, loading, extracting, canSend,
  handleExtractTickets,
}: ExtractArgs) {
  const available = !!conversationId && hasExchange && !loading && !extracting
  const strong = available && !canSend && !alreadyExtracted
  const tip = loading ? 'Available when the reply finishes'
    : !hasExchange ? 'Chat first: tickets come from this conversation'
    : opensPlan ? 'Opens the plan: its tickets come from the plan'
    : alreadyExtracted ? 'Tickets were already drafted from this reply'
    : 'Turn this conversation into tickets you review'
  return (
    <ExtractCoach show={available}>
      <Tooltip label={tip} placement="top">
        <Button
          variant={strong ? 'solid' : 'outline'}
          onClick={() => { if (available) handleExtractTickets() }}
          aria-label="Extract tickets from this conversation"
          aria-disabled={!available || undefined}
          aria-busy={extracting || undefined}
          h="34px"
          minH="34px"
          px="12px"
          gap="6px"
          borderRadius="10px"
          fontSize="13px"
          flexShrink={0}
          opacity={available ? 1 : 0.55}
          cursor={available ? 'pointer' : 'not-allowed'}
        >
          {extracting ? (
            <Box w="12px" h="12px" border="1.5px solid" borderColor="border.default"
              borderTopColor="accent.solid" borderRadius="50%" animation="spin 0.7s linear infinite"
              flexShrink={0} />
          ) : (
            <ListChecks size={14} />
          )}
          {extracting ? 'Extracting…' : 'Extract tickets'}
        </Button>
      </Tooltip>
    </ExtractCoach>
  )
}

export { renderSendControl, ExtractTicketsButton }
