// The project's model, on the create wizard's AI step: THE model picker, limited to the chosen
// provider. A vendor's catalog rows; a gateway's typed or used-before ids; for My model, the
// model Test server answered on.
import { Field, Text } from '@varic/ui'
import { ModelPicker } from '../../../components/ModelPicker'
import type { CatalogModel } from '../../../components/modelCatalog'
import { modelHelper } from '../../../components/ScopeModelField'
import { providerLabel } from '../../../providers/registry'
import { MY_MODEL, picksModel } from './aiLane'

const NO_MODELS: CatalogModel[] = []

export function ModelField({ choice, value, onChange, catalog, served, connected, workspaceId, disabled }: {
  choice: string
  /** The model's stored id, '' while none is picked. */
  value: string
  onChange: (model: string) => void
  catalog: CatalogModel[]
  /** My model: the model Test server answered on, '' until a run passed. */
  served: string
  /** The chosen provider will have a credential: a gateway's models are looked up with it. */
  connected: boolean
  /** The workspace the create lands in: whose "Used before" is listed and whose key is named. */
  workspaceId?: number
  disabled: boolean
}) {
  const gateway = picksModel(choice)
  const body = choice === MY_MODEL
    ? <Text textStyle="bodySmall" color={served ? 'fg.default' : 'fg.muted'}>{served || 'Test your server below: the model it answers on is the one used.'}</Text>
    : gateway && !connected
      ? <Text textStyle="bodySmall" color="fg.muted">Connect {providerLabel(choice)} below, then choose its model.</Text>
      : <ModelPicker
          models={gateway ? NO_MODELS : catalog.filter(m => m.provider === choice)}
          value={{ model: value }}
          onChange={sel => onChange(sel.model)}
          onlyProvider={choice}
          connectedProviders={gateway ? [choice] : undefined}
          scope={gateway && workspaceId ? { workspaceId } : undefined}
          hideThinking
          disabled={disabled}
          ariaLabel="Model"
        />
  return (
    <Field label="Model" required helperText={modelHelper('project')} maxW="360px">
      {body}
    </Field>
  )
}
