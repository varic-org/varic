// The model of a gateway chosen as the project's AI (`aiLane.picksModel`): THE model picker,
// locked to that provider, so its model is typed or picked from what the workspace used before.
// One model, as "My model" takes one: the harness Create makes starts every role on it, each
// editable later in Settings › Harness.
import { Field } from '@varic/ui'
import { ModelPicker } from '../../../components/ModelPicker'
import { providerLabel } from '../../../providers/registry'

const NO_MODELS: never[] = []

export function AiModelField({ provider, value, onChange, workspaceId, disabled }: {
  provider: string
  /** The model's stored id, '' while none is picked. */
  value: string
  onChange: (model: string) => void
  /** The workspace the create lands in: whose "Used before" is listed and whose key is named. */
  workspaceId?: number
  disabled: boolean
}) {
  const label = `${providerLabel(provider)} model`
  return (
    <Field label={label} required maxW="360px"
      helperText="It writes and reviews. Change either any time in project Settings › Harness.">
      <ModelPicker
        models={NO_MODELS}
        value={{ model: value }}
        onChange={sel => onChange(sel.model)}
        onlyProvider={provider}
        connectedProviders={[provider]}
        scope={workspaceId ? { workspaceId } : undefined}
        hideThinking
        disabled={disabled}
        ariaLabel={label}
      />
    </Field>
  )
}
