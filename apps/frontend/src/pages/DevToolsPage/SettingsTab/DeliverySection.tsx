// Settings › Delivery — what varic does with a finished run (open a PR, or
// push the branch only).

import { useState, useEffect, useRef } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { DELIVERY_MODES } from './options'
import { RadioGroup } from './RadioGroup'

interface DeliverySectionProps {
  projectId: number
  savedMode: string | null
  onSaved: (mode: string) => void
}

function DeliverySection({ projectId, savedMode, onSaved }: DeliverySectionProps) {
  const [selected, setSelected] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const loading = savedMode === null && selected === null

  // Adopt the loaded mode as the initial selection once it arrives.
  useEffect(() => {
    if (savedMode !== null) setSelected(prev => (prev === null ? savedMode : prev))
  }, [savedMode])

  useEffect(() => () => { if (savedTimer.current) clearTimeout(savedTimer.current) }, [])

  const dirty = selected !== null && selected !== savedMode

  const handleSave = () => {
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
  }

  return (
    <Box maxW="640px">
      <Text textStyle="label" color="fg.muted" mb="6px">
        Delivery
      </Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        What varic does with a finished run — open a pull request, or just push the branch.
      </Text>

      <RadioGroup
        label="Delivery mode"
        options={DELIVERY_MODES}
        value={selected}
        loading={loading}
        onChange={setSelected}
      />

      <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="12px" lineHeight="1.5">
        Applies to runs varic pushes to GitHub. A project on this computer with no GitHub credentials keeps its branch here and opens no PR either way.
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
