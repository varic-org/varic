// A chat app's own-bot setup: numbered steps, one open at a time, done ones folded to a summary,
// and fields that check themselves while you paste.
import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Field, Flex, Input, PasswordInput, Text } from '@varic/ui'
import { Check } from '@varic/ui/icons'
import type { Check as FieldCheck } from './model'

export type StepState = 'done' | 'current' | 'err' | 'future'
const FOCUSABLE = 'input:not([disabled]), button:not([disabled]), a[href], textarea, select'

export function Step({ id, n, title, summary, state, open, onToggle, disabled, children }: {
  /** Unique on the page: the step's body is `${id}-${n}`. */
  id: string; n: number; title: string; summary: string; state: StepState; open: boolean
  onToggle: () => void; disabled: boolean; children: ReactNode
}) {
  const body = `${id}-${n}`
  // A step that opens takes the focus to its first control: the button that moved it is gone.
  const ref = useRef<HTMLDivElement>(null)
  const was = useRef(open)
  useEffect(() => {
    if (open && !was.current) ref.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus()
    was.current = open
  }, [open])
  return <Box as="li" listStyleType="none" borderTopWidth="1px" borderColor="border.subtle" py="10px">
    <Flex align="center" gap="10px">
      <Flex aria-hidden="true" align="center" justify="center" w="24px" h="24px" borderRadius="full" fontSize="12px" fontWeight={700} flexShrink={0}
        bg={state === 'err' ? 'danger.solid' : state === 'done' ? 'accent.solid' : state === 'current' ? 'accent.subtle' : 'bg.hover'}
        color={state === 'err' || state === 'done' ? 'accent.fg' : state === 'current' ? 'accent.solid' : 'fg.muted'}>
        {state === 'err' ? '!' : state === 'done' && !open ? <Check size={12} /> : n}</Flex>
      <Button variant="ghost" size="sm" flex="1" justifyContent="flex-start" aria-expanded={open} aria-controls={body} disabled={disabled} onClick={onToggle}>
        <Text as="span" fontWeight={600}>{title}</Text>
        {state === 'done' && !open && summary && <Text as="span" ml="8px" fontSize="12px" color="fg.muted">{summary}</Text>}
        <Text as="span" srOnly>{state === 'err' ? ', needs attention' : state === 'done' ? ', done' : open ? ', current step' : ''}</Text>
      </Button>
    </Flex>
    {open && <Flex ref={ref} id={body} direction="column" gap="10px" pl="34px" pt="8px">{children}</Flex>}
  </Box>
}

/** A pasted value and its live check; `forced` overrides the check (the vendor refused it). */
export function CheckedField({ label, value, onChange, check, forced = '', disabled, placeholder, secret }: {
  label: string; value: string; onChange: (v: string) => void; check: FieldCheck; forced?: string
  disabled: boolean; placeholder: string; secret?: boolean
}) {
  const tone = forced ? 'bad' : check.tone
  return <Field label={label} invalid={tone === 'bad'}
    helperText={<Text as="span" aria-live="polite" color={tone === 'ok' ? 'success.solid' : tone === 'bad' ? 'danger.solid' : 'fg.muted'}>{forced || check.text}</Text>}>
    {secret
      ? <PasswordInput toggleLabel={label.toLowerCase()} autoComplete="off" value={value} disabled={disabled} placeholder={placeholder} onChange={e => onChange(e.target.value)} />
      : <Input fontFamily="mono" autoComplete="off" value={value} disabled={disabled} placeholder={placeholder} onChange={e => onChange(e.target.value)} />}
  </Field>
}
