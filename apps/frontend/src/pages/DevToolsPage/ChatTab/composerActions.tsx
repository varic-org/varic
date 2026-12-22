import { Button } from '@varic/ui'
import { SendHorizontal, Square } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import type { ComposerCardArgs } from './composerArgs'

// ─── The composer's right group ───────────────────────────────────────────────
// Send/Stop. A render FUNCTION, hover-driven.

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

export { renderSendControl }
