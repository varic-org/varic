import { useEffect, useRef, useState } from 'react'
import type { ClipboardEvent, KeyboardEvent } from 'react'
import { Box, Button, Field, Flex, Input, Modal, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { InviteBatch } from '../../../services/devtoolsService'
import { InviteOutcome } from './InviteOutcome'
import { extractError } from '../../../utils/apiError'

// ── Address handling ─────────────────────────────────────────────────────────

// Shape only. The backend accepts anything containing '@' and the bounce is the real
// verdict — this exists to catch the typo while the person is still looking at it,
// not to adjudicate deliverability.
const EMAIL_RE = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]{2,}$/
// A paste separates on anything; TYPING only commits on , or ; — splitting on a
// space mid-word would reject half-finished addresses as the user types them.
const SPLIT_RE = /[\s,;]+/
const TYPED_SEPARATOR = /[,;]/
// The backend processes the first 50 of a batch and silently drops the rest, so the
// list must never be allowed to grow past what would actually be sent.
const MAX_EMAILS = 50

interface CommitResult {
  emails: string[]
  // Whatever was refused stays in the field so fixing it is one edit, never a retype.
  leftover: string
  error: string | null
}

function commitEmails(current: string[], raw: string): CommitResult {
  const parts = raw.split(SPLIT_RE).map(p => p.trim()).filter(Boolean)
  const next = [...current]
  const bad: string[] = []
  const dupes: string[] = []
  const overflow: string[] = []

  for (const part of parts) {
    // The backend lowercases before matching against existing members, so the client
    // has to as well or "Ana@acme.com" and "ana@acme.com" look like two invitations
    // here and one there.
    const email = part.toLowerCase()
    if (!EMAIL_RE.test(email)) { bad.push(part); continue }
    if (next.includes(email)) { dupes.push(email); continue }
    if (next.length >= MAX_EMAILS) { overflow.push(part); continue }
    next.push(email)
  }

  let error: string | null = null
  if (bad.length === 1) error = `“${bad[0]}” doesn’t look like an email address.`
  else if (bad.length > 1) error = `${bad.length} of those don’t look like email addresses.`
  else if (overflow.length > 0) error = `${MAX_EMAILS} addresses at a time — the rest are still in the box.`
  else if (dupes.length === 1) error = `${dupes[0]} is already in the list.`
  else if (dupes.length > 1) error = `${dupes.length} of those are already in the list.`

  return { emails: next, leftover: [...bad, ...overflow].join(', '), error }
}

interface AddPeopleModalProps {
  workspaceId: number
  open: boolean
  // False on a server with no mail provider: the copied link is then the only delivery.
  emailEnabled: boolean
  onClose: () => void
  onInvited: () => void
}

/**
 * Invite people to a workspace by email.
 *
 * One invitation per address, bound to that address. Each one's link can be copied,
 * but it only redeems for the address it was sent to — a forwarded link is inert, so
 * copying it does not turn it into a link that works for whoever holds it.
 *
 * The create endpoint is PARTIAL SUCCESS by design: it returns what it created and,
 * for every other address, why it was not sent. Reporting a flat "invited!" for a batch
 * that half did nothing is the failure this screen exists to avoid.
 */
export default function AddPeopleModal({ workspaceId, open, emailEnabled, onClose, onInvited }: AddPeopleModalProps) {
  const [emails, setEmails] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [apiError, setApiError] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<InviteBatch | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [focused, setFocused] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  // A reopen must never inherit the last batch's chips or its outcome banner.
  useEffect(() => {
    if (!open) return
    setEmails([]); setDraft(''); setFieldError(null)
    setApiError(null); setOutcome(null); setSubmitting(false)
  }, [open])

  const apply = (result: CommitResult) => {
    setEmails(result.emails)
    setDraft(result.leftover)
    setFieldError(result.error)
    // A previous outcome describes a batch that is no longer on screen.
    setOutcome(null)
    return result
  }

  const handleChange = (value: string) => {
    if (TYPED_SEPARATOR.test(value)) { apply(commitEmails(emails, value)); return }
    setDraft(value)
    if (fieldError) setFieldError(null)
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      if (draft.trim()) apply(commitEmails(emails, draft))
      return
    }
    if (e.key === 'Backspace' && draft === '' && emails.length > 0) {
      e.preventDefault()
      setEmails(prev => prev.slice(0, -1))
      setFieldError(null)
    }
  }

  // A pasted block of addresses is the common case for this screen — six lines out of
  // an email thread — and none of them are comma-separated.
  const handlePaste = (e: ClipboardEvent<HTMLInputElement>) => {
    const text = e.clipboardData.getData('text')
    if (!SPLIT_RE.test(text)) return   // single address: let it land in the field normally
    e.preventDefault()
    apply(commitEmails(emails, draft + text))
  }

  const handleSubmit = () => {
    if (submitting) return
    let list = emails
    // Typing an address and clicking Send without pressing Enter must not send an
    // empty batch. Blur commits first in practice; this is the belt.
    if (draft.trim()) {
      const result = apply(commitEmails(emails, draft))
      if (result.error) return       // an unresolved address blocks the whole batch
      list = result.emails
    }
    if (list.length === 0) { setFieldError('Add at least one email address.'); return }

    setSubmitting(true); setApiError(null); setOutcome(null)
    devtoolsService.createInvitations(workspaceId, list)
      .then(batch => {
        setOutcome(batch)
        setEmails([]); setDraft(''); setFieldError(null)
        onInvited()
      })
      .catch(err => setApiError(extractError(err)))
      .finally(() => setSubmitting(false))
  }

  const pending = emails.length + (draft.trim() ? 1 : 0)
  // Nothing left to send and an outcome on screen: the useful button is the one that
  // dismisses it, not a disabled Send.
  const showDone = outcome !== null && pending === 0

  return (
    <Modal
      open={open}
      onOpenChange={(next) => { if (!next) onClose() }}
      size="sm"
      // Closing mid-send would throw away the only report of what actually happened.
      closeOnOverlayClick={!submitting}
      closeOnEsc={!submitting}
      aria-label="Add people"
    >
      <Modal.Header>
        <Box>
          <Modal.Title>Add people</Modal.Title>
          <Text textStyle="caption" color="fg.muted" mt="2px">
            Each person gets their own invitation link. It only works for the address you enter.
          </Text>
        </Box>
      </Modal.Header>

      <Modal.Body>
        <Flex direction="column" gap="14px">
          <Field
            label="Email addresses"
            invalid={!!fieldError}
            errorText={fieldError}
            helperText={
              emails.length > 0
                ? `${emails.length} of ${MAX_EMAILS} added. Press Enter or type a comma after each address.`
                : 'Press Enter or type a comma after each address.'
            }
          >
            <Flex
              w="100%"
              alignSelf="stretch"
              wrap="wrap"
              gap="6px"
              align="center"
              minH="38px"
              px="8px"
              py="6px"
              bg="bg.input"
              border="1px solid"
              borderColor={fieldError ? 'danger.solid' : focused ? 'border.emphasis' : 'border.default'}
              boxShadow={focused && !fieldError ? 'focus' : undefined}
              borderRadius="6px"
              cursor="text"
              transition="border-color 0.12s, box-shadow 0.12s"
              onClick={() => inputRef.current?.focus()}
            >
              {emails.map((email) => (
                <Flex
                  key={email}
                  align="center"
                  gap="6px"
                  maxW="100%"
                  px="8px"
                  py="2px"
                  bg="bg.subtle"
                  border="1px solid"
                  borderColor="border.subtle"
                  borderRadius="6px"
                >
                  <Text
                    as="span"
                    textStyle="caption"
                    color="fg.default"
                    overflow="hidden"
                    textOverflow="ellipsis"
                    whiteSpace="nowrap"
                  >
                    {email}
                  </Text>
                  {/* A real <button> (via `as`) rather than a clickable span: Enter/Space
                      and the a11y tree come free, and there is no form here to submit. */}
                  <Box
                    as="button"
                    aria-label={`Remove ${email}`}
                    aria-disabled={submitting || undefined}
                    p="0"
                    bg="transparent"
                    border="none"
                    color="fg.muted"
                    fontSize="12px"
                    lineHeight="1"
                    cursor={submitting ? 'not-allowed' : 'pointer'}
                    _hover={{ color: submitting ? 'fg.muted' : 'fg.default' }}
                    onClick={() => {
                      if (submitting) return
                      setEmails(prev => prev.filter(e => e !== email))
                      setFieldError(null)
                    }}
                  >
                    ✕
                  </Box>
                </Flex>
              ))}
              <Input
                ref={inputRef}
                value={draft}
                onChange={(e) => handleChange(e.target.value)}
                onKeyDown={handleKeyDown}
                onPaste={handlePaste}
                onFocus={() => setFocused(true)}
                onBlur={() => {
                  setFocused(false)
                  // Committing on blur is what makes a chip appear when someone types an
                  // address and reaches for the button instead of the Enter key.
                  if (draft.trim()) apply(commitEmails(emails, draft))
                }}
                placeholder={emails.length === 0 ? 'name@company.com' : 'Add another…'}
                disabled={submitting}
                autoFocus
                flex="1"
                width="auto"
                minW="150px"
                height="24px"
                px="0"
                border="none"
                bg="transparent"
                _focusVisible={{ boxShadow: 'none', borderColor: 'transparent' }}
              />
            </Flex>
          </Field>

          {apiError && (
            <Box
              role="alert"
              px="12px"
              py="8px"
              borderRadius="6px"
              bg="danger.subtle"
              border="1px solid"
              borderColor="danger.solid"
            >
              <Text textStyle="caption" color="fg.default">⚠ {apiError}</Text>
            </Box>
          )}

          {outcome && <InviteOutcome batch={outcome} emailEnabled={emailEnabled} />}
        </Flex>
      </Modal.Body>

      <Modal.Footer>
        {showDone ? (
          <Button onClick={onClose}>Done</Button>
        ) : (
          <>
            <Button variant="outline" onClick={onClose} disabled={submitting}>Cancel</Button>
            <Button
              onClick={handleSubmit}
              disabled={pending === 0}
              loading={submitting}
              loadingText="Sending…"
            >
              {pending > 1 ? `Send ${pending} invitations` : 'Send invitation'}
            </Button>
          </>
        )}
      </Modal.Footer>
    </Modal>
  )
}
