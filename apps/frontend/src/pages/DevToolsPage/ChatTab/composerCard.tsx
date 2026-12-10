import React from 'react'
import { Box, Flex, Text, Textarea, Button, FileButton, Menu } from '@varic/ui'
import { Mic, SendHorizontal, Square, Paperclip, Plus } from '@varic/ui/icons'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { GENERAL_PLACEHOLDER, MODE_PLACEHOLDERS, STREAM_PLACEHOLDER } from './modes'
import { HintRotator } from './composerHint'
import { SourcesPicker } from './SourcesPicker'
import type { ComposerCardArgs } from './composerArgs'

// Pull File objects out of a paste/drop DataTransfer, skipping non-file items.
function filesFromDataTransfer(dt: DataTransfer | null): File[] {
  if (!dt) return []
  if (dt.files && dt.files.length) return Array.from(dt.files)
  const out: File[] = []
  for (const item of Array.from(dt.items)) {
    if (item.kind === 'file') {
      const f = item.getAsFile()
      if (f) out.push(f)
    }
  }
  return out
}

// ─── The card composer ────────────────────────────────────────────────────────
// The textarea, its armed-mode chrome (border, rail, focus ring), the toolbar (mic,
// attach, the "+" overflow) and the Send/Stop control. A plain render FUNCTION — the
// textarea holds the live draft, so a new component boundary here is exactly the kind
// of remount this split must not introduce.
//
// `micButton` travels with it. It is a plain const, not a hook, so its position in
// Composer's body was never load-bearing; every hook stayed behind in Composer.tsx.

function renderComposerCard({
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
  isGeneral,
  chatEmpty,
  onOpenIntegrations,
  onWorkspace,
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
  micError,
  handleToggleRecording,
  micHovered,
  setMicHovered,
  chatSources,
  selectedSources,
  setSelectedSources,
  sourcesUnreached, retrySources,
  canSend,
  armedChip,
  armedTone,
  attachWrapRef,
  micIdleOffline,
}: ComposerCardArgs) {
  // GENERAL's placeholder TYPES (composerHint.tsx) — each question types in, holds and
  // deletes, so the range of what this chat answers is learned rather than explained. The
  // rotator is a component and holds the tick in its own state; this function must not.
  // Only ever a placeholder:
  // General, an empty field, an unlocked composer. A stream keeps STREAM_PLACEHOLDER.
  // ONLY on an empty chat. Once the conversation is under way the person knows what this
  // box is for, and a question typing itself next to their own thread competes with the
  // thing they came back to read (Ashwani, 2026-09-24). A plain placeholder takes over.
  const rotateHints = isGeneral && chatEmpty && !loading && !input
  // Extracted so it can be dropped bare, or wrapped in a tooltip when offline. When
  // offline it's aria-disabled (not HTML-disabled) so it still receives hover → tooltip.
  const micButton = (
    <Button
      variant="plain"
      onClick={() => { if (micIdleOffline || isTranscribing) return; handleToggleRecording(input) }}
      disabled={isTranscribing}
      aria-disabled={micIdleOffline || undefined}
      aria-label={isRecording ? 'Stop recording' : isTranscribing ? 'Transcribing' : 'Start recording'}
      aria-busy={isTranscribing}
      onMouseEnter={() => setMicHovered(true)}
      onMouseLeave={() => setMicHovered(false)}
      w="28px"
      h="28px"
      borderRadius="6px"
      border={isRecording || micError ? `1px solid ${colors.riskOff}` : `1px solid ${colors.border}`}
      bg={isRecording ? 'danger.subtle' : micHovered && !isTranscribing && !micIdleOffline ? colors.rowHover : 'transparent'}
      color={isRecording || micError ? colors.riskOff : micIdleOffline ? colors.muted : micHovered ? colors.text : colors.muted}
      cursor={isTranscribing || micIdleOffline ? 'not-allowed' : 'pointer'}
      opacity={isTranscribing || micIdleOffline ? 0.6 : 1}
      fontSize="14px"
      display="flex"
      alignItems="center"
      justifyContent="center"
      flexShrink={0}
      animation={isRecording ? 'micRipple 1.2s ease-out infinite' : 'none'}
      transition="background 0.15s, border-color 0.15s, color 0.15s"
    >
      {isTranscribing ? (
        <Box
          w="12px"
          h="12px"
          border={`1.5px solid ${colors.border}`}
          borderTopColor={colors.accent}
          borderRadius="50%"
          animation="spin 0.7s linear infinite"
          flexShrink={0}
        />
      ) : (
        <Mic
          size={16}
          style={{
            display: 'block',
            animation: isRecording ? 'micWiggle 0.6s ease-in-out infinite' : 'none',
          }}
        />
      )}
    </Button>
  )
  return (
      /* Card Composer.

          ARMED MODE IS A STATE OF THE WHOLE COMPOSER, not a badge on it: a colour change
          is what makes it clearly visible that Plan mode is on. A 24px pill in the corner
          is easy to miss, and the cost of missing
          it is real — you type a message believing it is an ordinary turn and get a plan.
          So the input you are actually looking at while you type carries the mode's border
          and a matching left rail, and the pill sits inside that as the label + the way out.

          AND IT IS THE MODE'S OWN COLOUR, not the app accent — Plan is blue, Review is
          orange. Painting both with the accent made the
          composer shout that A mode was armed while saying nothing about WHICH — three
          redundant signals all carrying the same single bit. The tone is the second bit,
          and it is the one you actually need before you press Enter. */
      <Box
        borderRadius="10px"
        // Longhands, not the `border` shorthand: the colour is a TOKEN now (it has to
        // resolve per palette AND per scheme), and a token cannot be interpolated into
        // a shorthand string.
        borderWidth="1px"
        borderStyle="solid"
        borderColor={armedTone ? armedTone.solid : (dropActive && showAttach) || isFocused ? 'accent.solid' : 'border.default'}
        // The rail is an absolute child, not a fatter left border. A border that grows
        // 1px→3px on arming pushes the card's whole content box 2px right: the textarea,
        // the toolbar, the Send button. Small, but it is the same complaint — the toggle
        // is meant to be in place, and "in place" has to survive being measured.
        position="relative"
        bg={dropActive && showAttach ? 'accent.subtle' : colors.bg}
        overflow="hidden"
        // An ARMED composer keeps its own colour when focused. The shared `focus` token
        // is palette-aware but not mode-aware, so focusing while Review was armed drew
        // the accent's green ring around an orange border — two colours claiming one
        // control. Same ring, mode's colour.
        boxShadow={isFocused || (dropActive && showAttach)
          ? (armedTone ? armedTone.ring : 'focus')
          : 'none'}
        transition="border-color 0.15s, box-shadow 0.15s, background 0.15s"
        onPaste={showAttach ? (e: React.ClipboardEvent) => {
          const files = filesFromDataTransfer(e.clipboardData)
          if (files.length) { e.preventDefault(); onAddFiles(files) }
        } : undefined}
        onDragOver={showAttach ? (e: React.DragEvent) => { e.preventDefault(); if (!dropActive) setDropActive(true) } : undefined}
        onDragLeave={showAttach ? (e: React.DragEvent) => {
          if (e.currentTarget === e.target) setDropActive(false)
        } : undefined}
        onDrop={showAttach ? (e: React.DragEvent) => {
          e.preventDefault()
          setDropActive(false)
          const files = filesFromDataTransfer(e.dataTransfer)
          if (files.length) onAddFiles(files)
        } : undefined}
      >
        {/* The armed mode's RAIL — the signal you see while your eyes are on the textarea,
            since the chip above it is only 26px tall. It replaced a pill that used to sit
            here and moved the whole composer down by its own height every time a mode was
            armed; the chip in the row is that pill now, in the place it was clicked.

            Painted from the ROSTER, not from `mode` alone: a mode that stopped being armable
            (the user switched to General with Review armed, or picked a Codex model) has no
            chip in the row, and a rail still claiming it would be the false promise the whole
            layer exists to avoid. ChatTab disarms in that case; this is the belt to that brace.

            Absolute + pointerEvents none: it paints over the card's left edge inside the
            existing 1px border and the card's own `overflow: hidden` rounds it, so it costs
            the layout nothing and swallows none of the card's paste/drop surface. */}
        {armedChip && armedTone && (
          <Box
            data-mode-rail={armedChip.mode}
            aria-hidden="true"
            position="absolute"
            left="0"
            top="0"
            bottom="0"
            w="3px"
            bg={armedTone.solid}
            pointerEvents="none"
          />
        )}

        {/* Textarea — borderless/transparent inside the card; card owns the focus glow */}
        <Textarea
          value={input}
          onChange={e => {
            setInput(e.target.value)
            if (isRecording) committedTextRef.current = e.target.value
          }}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              if (!loading && canSend) handleSend()
            }
          }}
          onFocus={() => setIsFocused(true)}
          onBlur={() => setIsFocused(false)}
          // Emptied while the overlay paints: one field must not carry one string and
          // show another. Stopped General (locked, or mid-turn) falls back to the first
          // phrase, so the field is never blank and never moves.
          placeholder={rotateHints ? ''
            : armedChip ? MODE_PLACEHOLDERS[armedChip.mode]
            : isGeneral ? GENERAL_PLACEHOLDER
            : STREAM_PLACEHOLDER}
          rows={2}
          resize="none"
          aria-label="Chat message"
          disabled={loading}
          width="100%"
          minH="56px"
          maxH="140px"
          overflowY="auto"
          fontFamily="body"
          fontSize="14px"
          lineHeight="1.55"
          p="11px 14px 8px 14px"
          border="none"
          borderRadius={0}
          bg="transparent"
          color={colors.text}
          opacity={loading ? 0.55 : 1}
          display="block"
          _disabled={{ opacity: 0.55 }}
          _focusVisible={{ borderColor: 'transparent', boxShadow: 'none' }}
        />
        {rotateHints && <HintRotator paused={isFocused} />}

        {/* Toolbar strip */}
        <Flex align="center" px="10px" py="6px" h="38px">
          {/* Mic button — disabled with a hover tooltip when offline (transcription needs the server) */}
          {micIdleOffline ? (
            <TooltipRoot openDelay={150} closeDelay={100} positioning={{ placement: 'top' }}>
              <TooltipTrigger asChild>{micButton}</TooltipTrigger>
              <Portal>
                <TooltipPositioner>
                  <TooltipContent
                    bg={colors.cardBg}
                    color={colors.riskOff}
                    border={`1px solid ${colors.border}`}
                    borderRadius="6px"
                    px="10px"
                    py="6px"
                    fontFamily="body"
                    fontSize="12px"
                    maxW="240px"
                    boxShadow="0 4px 12px rgba(0,0,0,0.28)"
                  >
                    You appear to be offline. Voice transcription needs an internet connection.
                  </TooltipContent>
                </TooltipPositioner>
              </Portal>
            </TooltipRoot>
          ) : micButton}
          {(isRecording || isTranscribing) && (
            <Text
              fontFamily="body"
              fontSize="11px"
              color={colors.muted}
              ml="8px"
              whiteSpace="nowrap"
            >
              {isTranscribing ? 'Transcribing…' : 'Listening…'}
            </Text>
          )}

          {/* Attach button (F12) — OS file picker via the @varic/ui FileButton primitive.
              Wrapped in a ref'd span so the "+" menu's "Attach file…" item can trigger
              the same picker (FileButton exposes no imperative open). */}
          {showAttach && (
            <Box as="span" ref={attachWrapRef} display="inline-flex">
            <FileButton
              variant="plain"
              size="sm"
              onFiles={onAddFiles}
              accept={attachPolicy.accept}
              multiple
              aria-label="Attach files"
              title={attachPolicy.images ? 'Attach images or text files' : 'Attach text files'}
              ml="6px"
              w="28px"
              h="28px"
              minW="28px"
              p={0}
              borderRadius="6px"
              border={`1px solid ${colors.border}`}
              bg="transparent"
              color={colors.muted}
              cursor="pointer"
              display="flex"
              alignItems="center"
              justifyContent="center"
              flexShrink={0}
              _hover={{ bg: colors.rowHover, color: colors.text }}
              transition="background 0.15s, color 0.15s"
            >
              <Paperclip size={15} />
            </FileButton>
            </Box>
          )}

          {/* "+" overflow — Attach file… / Ask the consul / Extract tickets. Replaces
              the always-visible Dev Consul + Extract buttons (boldness budget: only
              mic + attach + Send stay visible). Busy states show on the trigger.
              THE WHOLE MENU IS A STREAM'S. Consul and extract turn a conversation into work
              and General starts nothing, which left General a menu holding one item,
              "Attach file…", whose only job was re-clicking the attach button beside it
              (Ashwani 2026-09-24). A stream keeps all three — it is the only home consul and
              extract have. Stored consul cards and ticket drafts still render in the
              transcript: the button is gone, the messages are not. */}
          {!isGeneral && (
          <Menu>
            <Menu.Trigger asChild>
              <Button
                variant="plain"
                aria-label="More composer actions"
                aria-busy={councilLoading || extracting}
                ml="6px"
                w="28px"
                h="28px"
                minW="28px"
                p={0}
                borderRadius="6px"
                border={`1px solid ${colors.border}`}
                bg="transparent"
                color={colors.muted}
                display="flex"
                alignItems="center"
                justifyContent="center"
                flexShrink={0}
                _hover={{ bg: colors.rowHover, color: colors.text }}
                transition="background 0.15s, color 0.15s"
              >
                {(councilLoading || extracting) ? (
                  <Box
                    w="11px"
                    h="11px"
                    border={`1.5px solid ${colors.border}`}
                    borderTopColor={colors.accent}
                    borderRadius="50%"
                    animation="spin 0.7s linear infinite"
                    flexShrink={0}
                  />
                ) : (
                  <Plus size={15} />
                )}
              </Button>
            </Menu.Trigger>
            <Menu.Content>
              {showAttach && (
                <Menu.Item onClick={() => attachWrapRef.current?.querySelector('button')?.click()}>
                  Attach file…
                </Menu.Item>
              )}
              {!isGeneral && (
                <Menu.Item
                  onClick={handleInvokeDevConsul}
                  disabled={!conversationId || councilLoading || loading}
                  aria-label="Invoke Dev Consul deliberation"
                >
                  {councilLoading ? 'Deliberating…' : 'Ask the consul'}
                </Menu.Item>
              )}
              {!isGeneral && (
                <Menu.Item
                  onClick={handleExtractTickets}
                  disabled={!conversationId || extracting || loading}
                  aria-label="Extract tickets from conversation"
                >
                  {extracting ? 'Extracting…' : 'Extract tickets'}
                </Menu.Item>
              )}
            </Menu.Content>
          </Menu>
          )}

          {/* Sources — WHAT this conversation's turns may consult, so it sits in the left
              group with the other things that shape the send, after the "+" overflow.
              ALWAYS THERE, count and all. It used to render nothing when the project had
              connected no sources; that hid the one control that can say so, exactly on
              the projects where saying so matters (Ashwani 2026-09-24). Empty, its popover
              carries the placeholder and the door to Integrations. */}
          <SourcesPicker
            sources={chatSources}
            selected={selectedSources}
            onChange={setSelectedSources}
            unreached={sourcesUnreached}
            onRetry={retrySources}
            onOpenIntegrations={onOpenIntegrations}
            workspace={onWorkspace}
          />

          {!isGeneral && (councilLoading || extracting) && (
            <Text fontFamily="body" fontSize="11px" color={colors.muted} ml="8px" whiteSpace="nowrap">
              {councilLoading ? 'Consul deliberating…' : 'Extracting tickets…'}
            </Text>
          )}

          {/* Right group: Stop (while loading) / Send (idle) */}
          <Flex ml="auto" gap="6px" align="center">
            {/* Stop button (while loading) / Send button (idle) */}
            {loading ? (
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
            )}
          </Flex>
        </Flex>
      </Box>
  )
}

export { renderComposerCard }
