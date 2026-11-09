// The fields "My model" draws under the AI picker: My model's connect form, without
// its Use/Cancel pair — Create is the save here, and the picker is the way out.
//
// The same controls in the same order as `ConnectProvider/server/ConnectForm.tsx`, and the same Test
// server panel in one column, so a person who connected a server once recognises the form.
import { useRef } from 'react'
import { Box, Button, Field, Flex, Input, PasswordInput, Select, Text } from '@varic/ui'
import { CheckPanel } from '../../../components/ConnectProvider/server/CheckPanel'
import { STOPPING_LABEL, STOP_LABEL, chatModels, connectionFailure, isActive, testLabel } from '../../../components/ConnectProvider/server/endpointChecks'
import type { MyModelState } from './myModel'
import { SERVER_PLACEHOLDER } from '../../../components/ConnectProvider/server/placeholders'

const MODEL_LABEL = 'Model'
const MODEL_PLACEHOLDER = 'Blank tests the first model your server lists'
// The cloud form refuses a private address, so its example is a public one (as `ServerPane`).
const URL_PLACEHOLDER_LOCAL = SERVER_PLACEHOLDER.local
const URL_PLACEHOLDER_CLOUD = SERVER_PLACEHOLDER.cloud
const KEY_NOTE = 'Stored for this project and sent only to this server.'
/** The caption that says why Create is held; Create points at it (`aria-describedby`). */
export const MY_MODEL_CAPTION = 'my-model-caption'

function caption(state: MyModelState): string {
  const { run } = state.checks
  if (state.checks.running) return 'Testing My model…'
  if (state.payload) return 'Create project stores this server.'
  if (run && !isActive(run) && run.state === 'done' && !state.stale) {
    if (connectionFailure(run)) return 'My model couldn’t connect.'
    const toFix = run.blocking.filter(id => !run.unfinished.includes(id) && !run.unconfirmed.includes(id))
    return toFix.length ? 'Fix the failing checks, then Create.' : 'Test again, then Create.'
  }
  return 'Test the server, then Create.'
}

export function MyModelFields(
  { state, disabled, cloud, onRemove }: { state: MyModelState; disabled: boolean; cloud: boolean; onRemove?: () => void },
) {
  const { checks } = state
  const testButton = useRef<HTMLButtonElement>(null)
  const busy = disabled || checks.running
  const listed = chatModels(checks.run)
  const host = state.url.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '')
  return (
    <Box mt="16px" p="14px 16px" border="1px solid" borderColor="border.default" borderRadius="8px" bg="bg.subtle">
      <Field label="Server URL">
        <Input
          value={state.url}
          onChange={e => state.setUrl(e.target.value)}
          placeholder={cloud ? URL_PLACEHOLDER_CLOUD : URL_PLACEHOLDER_LOCAL}
          fontFamily="mono"
          spellCheck={false}
          disabled={busy}
        />
      </Field>

      <Box mt="12px">
        <Field label={MODEL_LABEL}>
          {listed.length > 0 ? (
            <Select value={state.model || checks.run?.tested_model || ''} onChange={e => state.setModel(e.target.value)} disabled={busy}>
              {listed.map(m => <option key={m} value={m}>{m}</option>)}
            </Select>
          ) : (
            <Input
              value={state.model}
              onChange={e => state.setModel(e.target.value)}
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
            value={state.key}
            onChange={e => state.setKey(e.target.value)}
            placeholder="API key — some servers don’t need one"
            toggleLabel="API key"
            disabled={busy}
          />
        </Field>
      </Box>

      <Flex align="center" gap="8px" mt="14px" wrap="wrap">
        <Button ref={testButton} variant={state.payload ? 'outline' : 'solid'} size="sm" onClick={state.test}
          aria-disabled={checks.running || undefined} disabled={disabled || (!checks.running && !state.canTest)}>
          {testLabel(checks.run, checks.total, state.stale)}
        </Button>
        {checks.running && <Button variant="outline" size="sm" onClick={() => { checks.stop(); testButton.current?.focus() }}
          disabled={checks.stopping}>{checks.stopping ? STOPPING_LABEL : STOP_LABEL}</Button>}
        <Text id={MY_MODEL_CAPTION} textStyle="caption" fontSize="12px" color="fg.muted">{caption(state)}</Text>
      </Flex>

      <CheckPanel checks={checks} host={host} columns={1} staleFor={state.stale} />

      <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="14px" lineHeight="1.5">
        {KEY_NOTE}
      </Text>
      {onRemove && (
        // Added from the menu rather than chosen as the AI: it can be taken away again.
        <Button variant="ghost" size="sm" color="fg.muted" mt="6px" disabled={busy} onClick={onRemove}>
          Remove My model
        </Button>
      )}
    </Box>
  )
}
