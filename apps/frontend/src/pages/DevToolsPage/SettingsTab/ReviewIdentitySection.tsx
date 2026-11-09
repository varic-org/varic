// Settings › Reviews — whose GitHub identity an approved review posts under.

import { useState, useEffect, useRef, useCallback } from 'react'
import { Box, Flex, Text, Button } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { REVIEW_IDENTITIES } from './options'
import { RadioCard } from './RadioCard'

interface ReviewIdentitySectionProps {
  projectId: number
  savedIdentity: string | null
  onSaved: (identity: string) => void
}

function ReviewIdentitySection({ projectId, savedIdentity, onSaved }: ReviewIdentitySectionProps) {
  const saved = savedIdentity
  const [selected, setSelected] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cardRefs = useRef<(HTMLDivElement | null)[]>([])

  const loading = savedIdentity === null && selected === null

  useEffect(() => {
    if (savedIdentity !== null) setSelected(prev => (prev === null ? savedIdentity : prev))
  }, [savedIdentity])

  useEffect(() => () => { if (savedTimer.current) clearTimeout(savedTimer.current) }, [])

  const dirty = selected !== null && selected !== saved

  const handleSave = useCallback(() => {
    if (!dirty || selected === null) return
    setSaving(true)
    setError(null)
    devtoolsService.updateReviewIdentity(projectId, selected)
      .then(p => {
        const identity = p.review_identity ?? 'account'
        onSaved(identity)
        setSelected(identity)
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch(() => setError('Could not save. Please try again.'))
      .finally(() => setSaving(false))
  }, [dirty, selected, projectId, onSaved])

  const selectedIndex = REVIEW_IDENTITIES.findIndex(m => m.value === selected)

  const handleKeyDown = (index: number) => (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
      e.preventDefault()
      const next = (index + 1) % REVIEW_IDENTITIES.length
      const opt = REVIEW_IDENTITIES[next]
      if (opt) { setSelected(opt.value); cardRefs.current[next]?.focus() }
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      e.preventDefault()
      const prev = (index - 1 + REVIEW_IDENTITIES.length) % REVIEW_IDENTITIES.length
      const opt = REVIEW_IDENTITIES[prev]
      if (opt) { setSelected(opt.value); cardRefs.current[prev]?.focus() }
    } else if (e.key === ' ' || e.key === 'Enter') {
      e.preventDefault()
      const opt = REVIEW_IDENTITIES[index]
      if (opt) setSelected(opt.value)
    }
  }

  const focusIndex = selectedIndex >= 0 ? selectedIndex : 0

  return (
    <Box maxW="640px">
      <Text textStyle="label" color="fg.muted" mb="6px">
        Post reviews as
      </Text>
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        Whose GitHub identity a human-approved review is posted under.
      </Text>

      <Box role="radiogroup" aria-label="Review identity" display="flex" flexDirection="column" gap="10px">
        {REVIEW_IDENTITIES.map((opt, i) => (
          <RadioCard
            key={opt.value}
            tier={opt}
            selected={selected === opt.value}
            loading={loading}
            focusable={i === focusIndex}
            cardRef={el => { cardRefs.current[i] = el }}
            onSelect={() => setSelected(opt.value)}
            onKeyDown={handleKeyDown(i)}
          />
        ))}
      </Box>

      {/* WHEN it applies, and nothing else. The cards above already say what each option
          NEEDS — those sentences are `REVIEW_IDENTITIES` in options.ts, and this footer was
          a second, drifting copy of them. It drifted: it still named “Credentials”, the
          Settings section this epic deleted, while the card beside it said Integrations
          (R294). One statement, one place. */}
      <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="12px" lineHeight="1.5">
        Applies when a review is approved at the human gate.
      </Text>

      {error && (
        <Box mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">{error}</Text>
        </Box>
      )}

      <Flex align="center" gap="14px" mt="20px">
        <Button variant="solid" onClick={handleSave} disabled={!dirty || saving}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {dirty && !saving && <Text textStyle="bodySmall" color="accent.solid">unsaved changes</Text>}
        {showSaved && <Text textStyle="bodySmall" color="success.solid">Saved ✓</Text>}
      </Flex>
    </Box>
  )
}

export { ReviewIdentitySection }
