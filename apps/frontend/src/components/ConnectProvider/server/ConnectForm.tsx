// The mock's `.hflane`: the lane REPLACES the add-footer inside the same card, never a
// panel bolted on below it. Nothing sits above it here, so it carries no dashed edge — the
// same rule as the footer it replaced.
//
// Test server (R552–R554): the button runs Varic's checks on the named model in the
// background (`useEndpointChecks`), the panel shows them (`CheckPanel`), and "Use this
// server" saves on the finished run. The decisions live in endpointChecks.ts, tested there.

import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Box, Button, Field, Flex, Input, PasswordInput, Select, Text } from '@varic/ui'
import { endpointService } from '../../../services/endpointService'
import type { EndpointScope } from '../../../services/endpointService'
import type { EndpointStatus } from '../../../services/endpointTypes'
import { extractError } from '../../../utils/apiError'
import { canTest } from './endpointState'
import { CheckPanel } from './CheckPanel'
import { CLEAR_DISABLED } from '../rowParts'
import { ProbeLine } from './serverParts'
import { useEndpointChecks } from './useEndpointChecks'
import { STOPPING_LABEL, STOP_LABEL, canSave, chatModels, isActive, staleFor, testLabel } from './endpointChecks'

interface ConnectFormProps {
  /** A project's own server, or the workspace's. */
  scope: EndpointScope
  /** The address example, ALREADY CHOSEN. A cloud project's prober is varic.ai, which refuses
   *  a private or unresolvable address, so the example differs per plane — but the plane fact
   *  stops at ServerPane (see its header). A sentence crosses this boundary; a fact that once
   *  leaked into a write lane does not. */
  urlPlaceholder: string
  /** Where the key is kept (`keyHome`), already worded for the scope. */
  keyNote: string
  onConnected: (status: EndpointStatus) => void
  /** Absent inside a dialog: its footer holds the one Cancel. */
  onCancel?: () => void
  /** Inside a dialog: its footer, where Test and Connect go (the body holds no primary). */
  actions?: HTMLElement | null
  /** Change on a connected server: its address to start from (`scheme://host:port`; the path and
   *  any key are never read back, so a path is typed again). */
  initialUrl?: string
  /** Told while a save is in flight, so a dialog's Cancel waits for it. */
  onSaving?: (saving: boolean) => void
}

/**
 * THE MODEL IS WHAT GETS TESTED (R552). Blank tests the first chat model the server lists,
 * and the panel says which; once a run has listed the server's models the field becomes a
 * picker of them. A server that lists nothing needs a name typed, and the run says so.
 */
const MODEL_LABEL = 'Model'
const MODEL_PLACEHOLDER = 'Blank tests the first model your server lists'

export function ConnectForm({ scope, urlPlaceholder, keyNote, onConnected, onCancel, initialUrl = '', actions, onSaving }: ConnectFormProps) {
  const [url, setUrl] = useState(initialUrl)
  const [key, setKey] = useState('')
  const [model, setModel] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const checks = useEndpointChecks()
  const testButton = useRef<HTMLButtonElement>(null)
  const { run } = checks
  const running = checks.running
  const listed = chatModels(run)
  const stale = staleFor(run, checks.tested?.model, model)
  const savable = !stale && canSave(run)
  const finished = !!run && !isActive(run)

  // An address or key edit is a different server: its results go. A model change keeps them,
  // dimmed, until Test again (design §6, "Model changed after a run").
  const edit = (set: (v: string) => void) => (value: string) => {
    set(value)
    checks.clear()
    setSaveError(null)
  }

  const handleTest = () => {
    if (running) return
    setSaveError(null)
    checks.start(scope, { base_url: url.trim(), token: key, model: model.trim() })
  }

  const handleUse = () => {
    if (!checks.tested) return
    setSaving(true)
    setSaveError(null)
    // Exactly what the run tested, and the run: the save adopts it (R553).
    const payload = { ...checks.tested, check_run_id: run?.run_id }
    endpointService.save(scope, payload)
      .then(onConnected)
      .catch(e => setSaveError(extractError(e, 'Could not save that server. Please try again.')))
      .finally(() => setSaving(false))
  }

  useEffect(() => { onSaving?.(saving) }, [saving, onSaving])
  const busy = running || saving
  const inDialog = actions !== undefined
  // In a dialog the footer's primary is Test until a run passes, then Connect.
  const buttons = (size: 'sm' | 'md') => <>
    {running && <Button variant="outline" size={size} onClick={() => { checks.stop(); testButton.current?.focus() }}
      disabled={checks.stopping}>{checks.stopping ? STOPPING_LABEL : STOP_LABEL}</Button>}
    <Button ref={testButton} variant={savable ? 'outline' : 'solid'} size={size} onClick={handleTest} {...CLEAR_DISABLED}
      aria-disabled={running || undefined} disabled={saving || (!running && !canTest(url))}>
      {testLabel(run, checks.total, stale)}
    </Button>
    {(finished || inDialog) && (
      <Button variant="solid" size={size} onClick={handleUse} {...CLEAR_DISABLED}
        disabled={busy || !savable} aria-describedby="check-verdict">
        {saving ? 'Connecting…' : inDialog ? 'Connect' : 'Use this server'}
      </Button>
    )}
    {onCancel && <Button variant="ghost" size={size} color="fg.muted" onClick={onCancel} disabled={saving}>Cancel</Button>}
  </>
  const host = url.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '')

  return (
    <Box p={inDialog ? 0 : '12px 16px 14px'}>
      <Field label="Server URL">
        <Input
          value={url}
          onChange={e => edit(setUrl)(e.target.value)}
          placeholder={urlPlaceholder}
          fontFamily="mono"
          spellCheck={false}
          disabled={busy}
        />
      </Field>
      {/* The server's word, on the address it accepted (R797 §5): never guessed from the URL. */}
      {run?.http_note && <Text textStyle="caption" color="fg.muted" mt="4px">{run.http_note}</Text>}

      <Box mt="12px">
        <Field label={MODEL_LABEL}>
          {listed.length > 0 ? (
            <Select value={model || run?.tested_model || ''} onChange={e => setModel(e.target.value)} disabled={busy}>
              {listed.map(m => <option key={m} value={m}>{m}</option>)}
            </Select>
          ) : (
            <Input
              value={model}
              onChange={e => setModel(e.target.value)}
              placeholder={MODEL_PLACEHOLDER}
              fontFamily="mono"
              spellCheck={false}
              disabled={busy}
            />
          )}
        </Field>
      </Box>

      <Box mt="12px">
        <Field label="API key">
          <PasswordInput
            value={key}
            onChange={e => edit(setKey)(e.target.value)}
            placeholder="API key — some servers don’t need one"
            toggleLabel="API key"
            disabled={busy}
          />
        </Field>
      </Box>

      {actions === undefined ? <Flex align="center" gap="8px" mt="14px" wrap="wrap">{buttons('sm')}</Flex>
        : actions && createPortal(buttons('md'), actions)}

      <CheckPanel checks={checks} host={host} columns={2} staleFor={stale} />
      {saveError && <ProbeLine message={{ tone: 'error', text: saveError }} />}

      <Text fontSize={inDialog ? '14px' : '12px'} color="fg.muted" mt="14px" lineHeight="1.5">
        The key is stored {keyNote} and sent only to this server.
      </Text>
    </Box>
  )
}
