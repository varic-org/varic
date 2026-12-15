// Push under a different name — the editor. Lives in the side panel only: a board column
// is too narrow for a 200-character name, a pattern and its preview.
//
// Every verdict is the server's (`deliver-as/check/`, debounced and aborted per keystroke,
// the NamingSection pattern). The push validates again, so an unreachable check never
// blocks it: GitHub has the final say either way.

import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Box, Button, Checkbox, Code, Field, Flex, Input, Link, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { DeliverAsCheck } from '../../../services/devtoolsService'
import { saveRefusal, splitAppendedId } from '../SettingsTab/namingState'
import type { SaveRefusal } from '../SettingsTab/namingState'
import { ISSUE_KEYS_HREF, NAMING_HREF, UNCHECKED, canSubmit } from './deliveryFailure'

const CHECK_DEBOUNCE_MS = 300
const DIM_AFTER_MS = 250

interface Props {
  ticketId: string
  projectId: number
  startName: string
  /** The push is with the runner: under this name, saving this pattern if it succeeds. */
  onSent: (name: string, pattern: string | null) => void
  onCancel: () => void
}

export function RenameDeliveryEditor({ ticketId, projectId, startName, onSent, onCancel }: Props) {
  const [name, setName] = useState(startName)
  const [patternWanted, setPatternOn] = useState(false)
  const [pattern, setPattern] = useState('')
  // Once the person edits the pattern it is theirs: the server previews it, never replaces it.
  const [patternTouched, setPatternTouched] = useState(false)
  const [check, setCheck] = useState<DeliverAsCheck | null>(null)
  const [checkedFor, setCheckedFor] = useState<string | null>(null)
  const [unreachable, setUnreachable] = useState(false)
  const [dim, setDim] = useState(false)
  const [refusal, setRefusal] = useState<SaveRefusal | null>(null)
  const [sending, setSending] = useState(false)
  const nameRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    nameRef.current?.focus()
    nameRef.current?.select()
  }, [])

  // Only the project's owner or a workspace admin may save a pattern; the server says who.
  const mayPattern = !!check?.can_save_pattern
  const patternOn = mayPattern && patternWanted
  const sentTemplate = patternOn && patternTouched ? pattern : null
  const key = `${name}\n${sentTemplate ?? ''}`

  useEffect(() => {
    let live = true
    const controller = new AbortController()
    let dimTimer: ReturnType<typeof setTimeout> | null = null
    const timer = setTimeout(() => {
      dimTimer = setTimeout(() => { if (live) setDim(true) }, DIM_AFTER_MS)
      devtoolsService.checkDeliverAs(ticketId, projectId, name.trim(), sentTemplate, controller.signal)
        .then(c => {
          if (!live) return
          setCheck(c)
          setUnreachable(false)
          if (!patternTouched) setPattern(c.suggested_template ?? '')
        })
        .catch(() => { if (live) setUnreachable(true) })
        .finally(() => {
          if (dimTimer) clearTimeout(dimTimer)
          if (live) { setCheckedFor(key); setDim(false) }
        })
    }, CHECK_DEBOUNCE_MS)
    return () => {
      live = false
      clearTimeout(timer)
      if (dimTimer) clearTimeout(dimTimer)
      controller.abort()
    }
  }, [ticketId, projectId, key])

  const current = checkedFor === key && !unreachable ? check : null
  const nameError = refusal?.field === 'branch' ? refusal.detail : current?.detail ?? null
  const preview = patternOn ? current?.template_preview ?? null : null
  const patternError = refusal?.field === 'branch_template'
    ? refusal.detail
    : preview && !preview.valid ? preview.detail : null
  const enabled = canSubmit({
    name,
    startName,
    checking: checkedFor !== key && !unreachable,
    nameError,
    patternOn,
    patternError,
    sending,
  })

  const submit = () => {
    if (!enabled) return
    const sentPattern = patternOn && pattern.trim() ? pattern.trim() : null
    setSending(true)
    setRefusal(null)
    devtoolsService.deliverAs(ticketId, projectId, name.trim(), sentPattern)
      .then(() => onSent(name.trim(), sentPattern))
      .catch((e: unknown) => setRefusal(saveRefusal(e)))
      .finally(() => setSending(false))
  }

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel() }
    if (e.key === 'Enter' && (e.target as HTMLElement).tagName === 'INPUT' && (e.target as HTMLInputElement).type !== 'checkbox') {
      e.preventDefault()
      submit()
    }
  }

  const split = preview && preview.valid ? splitAppendedId(preview) : null
  const note = patternOn && current?.template_note && !patternError ? current.template_note : null
  const nothingVaries = patternOn && !patternTouched && checkedFor === key && !pattern

  return (
    <Box mt="12px" pt="12px" borderTop="1px solid" borderColor="border.subtle" onKeyDown={onKeyDown}>
      <Field
        label="New branch name"
        helperText="The same commits are pushed under this name, and the pull request opens from it. This Workstream keeps the name."
        errorText={nameError ?? undefined}
        invalid={!!nameError}
      >
        <Input
          ref={nameRef}
          size="sm"
          textStyle="codeSmall"
          spellCheck={false}
          autoComplete="off"
          value={name}
          onChange={e => { setRefusal(null); setName(e.target.value) }}
        />
      </Field>
      {unreachable && <Text textStyle="caption" color="fg.muted" mt="4px">{UNCHECKED}</Text>}

      {mayPattern && (
        <Checkbox mt="12px" checked={patternOn} onChange={setPatternOn} label="Use this pattern for future Workstreams" />
      )}

      {patternOn && (
        <Box mt="12px">
          {nothingVaries ? (
            <Text textStyle="caption" color="fg.muted">
              Nothing in this name changes from one Workstream to the next.{' '}
              <Link href={NAMING_HREF} color="accent.solid">Set a pattern in Branches & PRs settings</Link>
            </Text>
          ) : (
            <Field label="Pattern" errorText={patternError ?? undefined} invalid={!!patternError}>
              <Input
                size="sm"
                textStyle="codeSmall"
                spellCheck={false}
                autoComplete="off"
                value={pattern}
                onChange={e => { setRefusal(null); setPatternTouched(true); setPattern(e.target.value) }}
              />
            </Field>
          )}
          {split && (
            <Box mt="4px" opacity={dim ? 0.6 : 1}>
              <Text textStyle="caption" color="fg.muted">Next Workstream would be named:</Text>
              <Code textStyle="codeSmall" wordBreak="break-all">
                {split.head}
                {split.appended && <Code textStyle="codeSmall" color="fg.muted">{split.appended}</Code>}
              </Code>
            </Box>
          )}
          {note && <Text textStyle="caption" color="warning.solid" mt="4px" lineHeight="1.4">{note}</Text>}
          {check?.suggested_rule && (
            <Text textStyle="caption" color="fg.muted" mt="6px" lineHeight="1.4">
              This name carries a ticket key. To make every Workstream carry one, also{' '}
              <Link href={ISSUE_KEYS_HREF} color="accent.solid">
                require <Code textStyle="codeSmall">{check.suggested_rule.pattern}</Code> in Branches & PRs
              </Link>.
            </Text>
          )}
        </Box>
      )}

      {refusal && !refusal.field && (
        <Box mt="12px" p="8px 10px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">{refusal.detail}</Text>
        </Box>
      )}

      <Flex gap="8px" mt="12px">
        <Button size="sm" variant="solid" disabled={!enabled} onClick={submit}>
          {sending ? 'Pushing…' : 'Push under this name'}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
      </Flex>
    </Box>
  )
}
