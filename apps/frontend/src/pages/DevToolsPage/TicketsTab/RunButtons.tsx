import { useState, useEffect } from 'react'
import { Flex, Text, colors } from '../../../design-system'
import { Button } from '@varic/ui'

export const PlayIcon = () => (
  <svg width="10" height="10" viewBox="0 0 14 14" fill="currentColor">
    <polygon points="3,2 11,7 3,12" />
  </svg>
)

// Toolbar run buttons share a 28px-high pill — matches today's height exactly.
const baseBtn = {
  display: 'flex',
  alignItems: 'center',
  gap: '5px',
  h: '28px',
  minH: '28px',
  px: '10px',
  borderRadius: '6px',
  fontFamily: 'body',
  fontSize: '12px',
  fontWeight: 600,
  flexShrink: 0,
} as const

export function RunAllButton({ count, onRun, hasActiveRuns }: { count: number; onRun: () => void; hasActiveRuns: boolean }) {
  const [confirming, setConfirming] = useState(false)
  const disabled = count === 0

  useEffect(() => {
    if (!confirming) return
    const t = setTimeout(() => setConfirming(false), 4000)
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setConfirming(false) }
    window.addEventListener('keydown', onKey)
    return () => { clearTimeout(t); window.removeEventListener('keydown', onKey) }
  }, [confirming])

  const click = () => {
    if (disabled) return
    if (count > 5) setConfirming(true)
    else onRun()
  }

  if (confirming) {
    return (
      <Flex align="center" gap="6px" flexShrink={0}>
        <Text fontFamily="body" fontSize="12px" fontWeight={600} color={colors.text}>
          Run {count}?
        </Text>
        <Button
          autoFocus
          onClick={() => { setConfirming(false); onRun() }}
          {...baseBtn}
          border="none"
          bg={colors.accent}
          color={colors.bg}
          _hover={{ opacity: 1 }}
        >
          Confirm
        </Button>
        <Button
          onClick={() => setConfirming(false)}
          {...baseBtn}
          border={`1px solid ${colors.border}`}
          bg="transparent"
          color={colors.muted}
          _hover={{ bg: 'transparent' }}
        >
          Cancel
        </Button>
      </Flex>
    )
  }

  return (
    <Button
      onClick={click}
      disabled={disabled}
      title={hasActiveRuns ? 'Will queue if a run is already in progress' : 'Run all ready tickets'}
      {...baseBtn}
      border={`1px solid ${colors.border}`}
      bg="transparent"
      color={colors.muted}
      cursor={disabled ? 'default' : 'pointer'}
      opacity={disabled ? 0.5 : hasActiveRuns ? 0.7 : 1}
      transition="color 0.15s, border-color 0.15s, opacity 0.15s"
      _disabled={{ cursor: 'default', opacity: 0.5 }}
      _hover={disabled ? {} : { color: colors.riskOn, borderColor: `${colors.riskOn}66` }}
    >
      <PlayIcon />
      Run all ready ({count})
    </Button>
  )
}

export function RunSelectedButton({ count, batching, onRun }: { count: number; batching: boolean; onRun: () => void }) {
  return (
    <Button
      onClick={onRun}
      disabled={batching}
      {...baseBtn}
      border="none"
      bg={colors.accent}
      color={colors.bg}
      cursor={batching ? 'default' : 'pointer'}
      opacity={batching ? 0.6 : 1}
      _disabled={{ cursor: 'default', opacity: 0.6 }}
      _hover={{ opacity: batching ? 0.6 : 1 }}
    >
      {batching ? 'Queuing…' : (<><PlayIcon />Run {count} selected</>)}
    </Button>
  )
}

export function DeselectAllButton({ onClick }: { onClick: () => void }) {
  return (
    <Button
      onClick={onClick}
      {...baseBtn}
      border={`1px solid ${colors.border}`}
      bg="transparent"
      color={colors.muted}
      transition="color 0.15s"
      _hover={{ color: colors.text, bg: 'transparent' }}
    >
      Deselect all
    </Button>
  )
}
