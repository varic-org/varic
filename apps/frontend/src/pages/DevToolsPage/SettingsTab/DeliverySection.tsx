// Settings › Delivery — what varic does with a finished run (open a PR, or
// push the branch only).

import { useState, useEffect, useRef, useCallback } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { DELIVERY_MODES } from './options'
import { RadioCard } from './RadioCard'

interface DeliverySectionProps {
  projectId: number
  savedMode: string | null
  onSaved: (mode: string) => void
}

function DeliverySection({ projectId, savedMode, onSaved }: DeliverySectionProps) {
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
    devtoolsService.updateDeliveryMode(projectId, selected)
      .then(p => {
        const mode = p.delivery_mode ?? 'pr'
        onSaved(mode)
        setSelected(mode)
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch(() => setError('Could not save. Please try again.'))
      .finally(() => setSaving(false))
  }, [dirty, selected, projectId, onSaved])

  const selectedIndex = DELIVERY_MODES.findIndex(m => m.value === selected)

  const handleKeyDown = (index: number) => (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
      e.preventDefault()
      const next = (index + 1) % DELIVERY_MODES.length
      const mode = DELIVERY_MODES[next]
      if (mode) { setSelected(mode.value); cardRefs.current[next]?.focus() }
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      e.preventDefault()
      const prev = (index - 1 + DELIVERY_MODES.length) % DELIVERY_MODES.length
      const mode = DELIVERY_MODES[prev]
      if (mode) { setSelected(mode.value); cardRefs.current[prev]?.focus() }
    } else if (e.key === ' ' || e.key === 'Enter') {
      e.preventDefault()
      const mode = DELIVERY_MODES[index]
      if (mode) setSelected(mode.value)
    }
  }

  // Roving tabindex: the selected card (or the first when none) is the single tab stop.
  const focusIndex = selectedIndex >= 0 ? selectedIndex : 0

  return (
    <Box maxW="640px">
      <Text textStyle="label" color="fg.muted" mb="6px">
        Delivery
      </Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        What varic does with a finished run — open a pull request, or just push the branch.
      </Text>

      <Box
        role="radiogroup"
        aria-label="Delivery mode"
        display="flex"
        flexDirection="column"
        gap="10px"
      >
        {DELIVERY_MODES.map((mode, i) => (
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

      <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="12px" lineHeight="1.5">
        Applies to runs varic pushes to GitHub. A local project with no GitHub credentials keeps its branch on your machine and opens no PR either way.
      </Text>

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

export { DeliverySection }
