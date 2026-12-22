import React from 'react'
import { Box, Flex, Text, Textarea, Button, FileButton } from '@varic/ui'
import { Mic, Paperclip } from '@varic/ui/icons'
import { colors, TooltipRoot, TooltipTrigger, TooltipContent, TooltipPositioner, Portal } from '../../../design-system'
import { GENERAL_PLACEHOLDER } from './modes'
import { HintRotator } from './composerHint'
import { SourcesPicker } from './SourcesPicker'
import { renderSendControl } from './composerActions'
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
// The textarea, the toolbar (mic, attach, sources) and the right group
// (composerActions.tsx). A plain render FUNCTION — the textarea holds the live draft, so a
// component boundary here would remount it.

function renderComposerCard({
  loading,
  isFocused,
  setIsFocused,
  input,
  setInput,
  isRecording,
  isTranscribing,
  committedTextRef,
  handleSend,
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
  canSend,
  micIdleOffline,
}: ComposerCardArgs) {
  // The placeholder TYPES (composerHint.tsx) — each question types in, holds and deletes,
  // so the range of what this chat answers is learned rather than explained. Only on an
  // empty chat and an empty field: beside a thread under way, a plain placeholder takes over.
  const rotateHints = chatEmpty && !loading && !input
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
      <Box
        borderRadius="10px"
        borderWidth="1px"
        borderStyle="solid"
        borderColor={(dropActive && showAttach) || isFocused ? 'accent.solid' : 'border.default'}
        position="relative"
        bg={dropActive && showAttach ? 'accent.subtle' : colors.bg}
        overflow="hidden"
        boxShadow={isFocused || (dropActive && showAttach) ? 'focus' : 'none'}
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
          // show another.
          placeholder={rotateHints ? '' : GENERAL_PLACEHOLDER}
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

        {/* Toolbar strip: ONE line at every width. A size container, so a narrow chat drops
            the Sources word. */}
        <Flex align="center" px="10px" py="6px" minH="38px" css={{ containerType: 'inline-size' }}>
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

          {/* Attach button — OS file picker via the @varic/ui FileButton primitive. */}
          {showAttach && (
            <Box as="span" display="inline-flex">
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

          {/* Sources — WHAT this conversation's turns may consult, so it sits in the left
              group with the other things that shape the send. ALWAYS THERE, count and all:
              empty, its popover carries the placeholder and the door to Integrations. */}
          <SourcesPicker
            sources={chatSources}
            selected={selectedSources}
            onChange={setSelectedSources}
            onOpenIntegrations={onOpenIntegrations}
            workspace={onWorkspace}
          />

          <Flex ml="auto" gap="6px" align="center">
            {renderSendControl({
              loading, handleStop, stopReady, sendHovered, setSendHovered, sendActive,
              setSendActive, handleSend, canSend,
            })}
          </Flex>
        </Flex>
      </Box>
  )
}

export { renderComposerCard }
