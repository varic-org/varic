// A radiogroup of option cards with one tab stop: arrows move and select, Space selects.

import { useRef } from 'react'
import { Box } from '@varic/ui'
import type { TierOption } from './options'
import { RadioCard } from './RadioCard'

interface RadioGroupProps {
  label: string
  options: TierOption[]
  value: string | null
  loading?: boolean
  onChange: (value: string) => void
}

export function RadioGroup({ label, options, value, loading = false, onChange }: RadioGroupProps) {
  const cards = useRef<(HTMLDivElement | null)[]>([])
  const selected = options.findIndex(o => o.value === value)
  const focusable = Math.max(selected, 0)

  const onKeyDown = (index: number) => (e: React.KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1, ' ': 0, Enter: 0 }[e.key]
    if (step === undefined) return
    e.preventDefault()
    const next = (index + step + options.length) % options.length
    const option = options[next]
    if (!option) return
    onChange(option.value)
    cards.current[next]?.focus()
  }

  return (
    <Box role="radiogroup" aria-label={label} display="flex" flexDirection="column" gap="10px">
      {options.map((option, i) => (
        <RadioCard
          key={option.value}
          tier={option}
          selected={value === option.value}
          loading={loading}
          focusable={i === focusable}
          cardRef={el => { cards.current[i] = el }}
          onSelect={() => onChange(option.value)}
          onKeyDown={onKeyDown(i)}
        />
      ))}
    </Box>
  )
}
