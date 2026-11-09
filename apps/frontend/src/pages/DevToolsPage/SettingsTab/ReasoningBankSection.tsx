// Settings › ReasoningBank — the off/shadow/on radiogroup plus the memory-health
// panel. Save is explicit; nothing autosaves.

import { useState, useEffect, useRef, useCallback } from 'react'
import { Box, Flex, Text, Button, Separator } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { REASONINGBANK_MODES } from './options'
import { RadioCard } from './RadioCard'
import { MemoryHealthPanel } from './MemoryHealthPanel'
import { isAppBackendHost } from '../../../utils/runnerStatus'

interface ReasoningBankSectionProps {
  projectId: number
  savedMode: string | null
  onSaved: (mode: string) => void
}

function ReasoningBankSection({ projectId, savedMode, onSaved }: ReasoningBankSectionProps) {
  const saved = savedMode
  const [selected, setSelected] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cardRefs = useRef<(HTMLDivElement | null)[]>([])

  const loading = savedMode === null && selected === null

  // Adopt the loaded mode as the initial selection once it arrives.
  useEffect(() => {
    if (savedMode !== null) setSelected(prev => (prev === null ? savedMode : prev))
  }, [savedMode])

  useEffect(() => () => { if (savedTimer.current) clearTimeout(savedTimer.current) }, [])

  const dirty = selected !== null && selected !== saved

  const handleSave = useCallback(() => {
    if (!dirty || selected === null) return
    setSaving(true)
    setError(null)
    devtoolsService.updateReasoningBankMode(projectId, selected)
      .then(p => {
        const mode = p.reasoningbank_mode ?? 'shadow'
        onSaved(mode)
        setSelected(mode)
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch(() => setError('Could not save. Please try again.'))
      .finally(() => setSaving(false))
  }, [dirty, selected, projectId, onSaved])

  const selectedIndex = REASONINGBANK_MODES.findIndex(m => m.value === selected)

  const handleKeyDown = (index: number) => (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
      e.preventDefault()
      const next = (index + 1) % REASONINGBANK_MODES.length
      const mode = REASONINGBANK_MODES[next]
      if (mode) { setSelected(mode.value); cardRefs.current[next]?.focus() }
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      e.preventDefault()
      const prev = (index - 1 + REASONINGBANK_MODES.length) % REASONINGBANK_MODES.length
      const mode = REASONINGBANK_MODES[prev]
      if (mode) { setSelected(mode.value); cardRefs.current[prev]?.focus() }
    } else if (e.key === ' ' || e.key === 'Enter') {
      e.preventDefault()
      const mode = REASONINGBANK_MODES[index]
      if (mode) setSelected(mode.value)
    }
  }

  // Roving tabindex: the selected card (or the first when none) is the single tab stop.
  const focusIndex = selectedIndex >= 0 ? selectedIndex : 0

  return (
    <Box maxW="640px">
      <Text textStyle="label" color="fg.muted" mb="6px">
        ReasoningBank
      </Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        Per-project learned memory — distills lessons from runs and recalls them into future runs.
      </Text>

      <Box
        role="radiogroup"
        aria-label="ReasoningBank mode"
        display="flex"
        flexDirection="column"
        gap="10px"
      >
        {REASONINGBANK_MODES.map((mode, i) => (
          <RadioCard
            key={mode.value}
            tier={mode}
            selected={selected === mode.value}
            loading={loading}
            focusable={i === focusIndex}
            cardRef={el => { cardRefs.current[i] = el }}
            onSelect={() => setSelected(mode.value)}
            onKeyDown={handleKeyDown(i)}
          />
        ))}
      </Box>

      {/* Not on the desktop app's own backend: lessons are stored beside the project there,
          and a project on this computer runs in the mode it is set to. */}
      {!isAppBackendHost() && (
        <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="12px" lineHeight="1.5">
          Local-execution projects always run as Off (lessons are stored server-side).
        </Text>
      )}

      <Separator mt="24px" mb="0" />
      <MemoryHealthPanel projectId={projectId} />

      {error && (
        <Box
          mt="16px"
          p="10px 14px"
          borderRadius="6px"
          bg="danger.subtle"
          border="1px solid"
          borderColor="danger.solid"
        >
          <Text textStyle="bodySmall" color="danger.solid">
            {error}
          </Text>
        </Box>
      )}

      <Flex align="center" gap="14px" mt="20px">
        <Button
          variant="solid"
          onClick={handleSave}
          disabled={!dirty || saving}
        >
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {dirty && !saving && (
          <Text textStyle="bodySmall" color="accent.solid">
            unsaved changes
          </Text>
        )}
        {showSaved && (
          <Text textStyle="bodySmall" color="success.solid">
            Saved ✓
          </Text>
        )}
      </Flex>
    </Box>
  )
}

export { ReasoningBankSection }
