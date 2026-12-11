import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Box, Button, Field, Flex, Input, Stack, Text } from '@varic/ui'
import { SettingsCard } from './TeamsPane'
import { devtoolsService } from '../../../services'
import { extractError } from '../../../utils/apiError'

function PasswordCard() {
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [changed, setChanged] = useState(false)
  const toggle = useRef<HTMLButtonElement>(null)
  const refocus = useRef(false)

  const mismatch = !!confirm && confirm !== next
  const canSubmit = !!current && !!next && next === confirm && !saving

  // The button is unmounted while the form is open, so focus can only return once it is back.
  useEffect(() => {
    if (!open && refocus.current) {
      refocus.current = false
      toggle.current?.focus()
    }
  }, [open])

  const close = () => {
    setCurrent('')
    setNext('')
    setConfirm('')
    setError(null)
    refocus.current = true
    setOpen(false)
  }

  const submit = () => {
    setSaving(true)
    setError(null)
    devtoolsService.changePassword(current, next)
      .then(() => { setChanged(true); close() })
      .catch(err => setError(extractError(err)))
      .finally(() => setSaving(false))
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && canSubmit) submit()
    if (e.key === 'Escape' && !saving) close()
  }

  return (
    <SettingsCard title="Password">
      {!open ? (
        <Flex justify="space-between" align="center" gap="12px" wrap="wrap">
          {/* One live region that stays mounted, so the text change is announced. */}
          <Text textStyle="caption" color="fg.muted" aria-live="polite">
            {changed
              ? 'Password changed. Other browser and desktop sessions were signed out; this one stays signed in.'
              : 'Used to sign in on other devices and in the browser.'}
          </Text>
          <Button ref={toggle} variant="outline" size="sm" aria-expanded={open} onClick={() => { setChanged(false); setOpen(true) }}>
            Change password
          </Button>
        </Flex>
      ) : (
        <Box role="group" aria-label="Change password">
          <Stack gap="16px">
            <Field label="Current password">
              <Input type="password" autoComplete="current-password" autoFocus value={current}
                disabled={saving} onChange={e => { setCurrent(e.target.value); setError(null) }} onKeyDown={onKeyDown} />
            </Field>
            <Field label="New password" helperText="At least 10 characters. Not only numbers, and not close to your email.">
              <Input type="password" autoComplete="new-password" value={next}
                disabled={saving} onChange={e => { setNext(e.target.value); setError(null) }} onKeyDown={onKeyDown} />
            </Field>
            <Field
              label="Confirm new password"
              invalid={mismatch}
              errorText="Doesn't match the new password."
            >
              <Input type="password" autoComplete="new-password" value={confirm}
                disabled={saving} onChange={e => { setConfirm(e.target.value); setError(null) }} onKeyDown={onKeyDown} />
            </Field>
          </Stack>
          {error && (
            <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="12px">
              {error}
            </Text>
          )}
          <Flex gap="8px" mt="16px">
            <Button variant="solid" size="sm" loading={saving} disabled={!canSubmit} onClick={submit}>
              Update password
            </Button>
            <Button variant="ghost" size="sm" onClick={close}>
              Cancel
            </Button>
          </Flex>
        </Box>
      )}
    </SettingsCard>
  )
}

export { PasswordCard }
