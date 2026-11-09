// "Use this AI for": the workspace, or this project only (`aiScope.ts`). Drawn under the connect
// list once the draft holds an AI.
import { Field, Flex, Radio, Text } from '@varic/ui'
import { AI_SCOPE_LABEL, AI_SCOPE_OPTIONS, aiScopeHelper } from './aiScope'
import type { AiScope } from './aiScope'

interface AiScopeFieldProps {
  value: AiScope
  onChange: (next: AiScope) => void
  isCloudFlow: boolean
  workspaceName: string
  disabled: boolean
  /** The workspace's server a workspace-wide save would replace ('' for none). */
  replaces?: string
}

export function AiScopeField({ value, onChange, isCloudFlow, workspaceName, disabled, replaces = '' }: AiScopeFieldProps) {
  return (
    <Field label={AI_SCOPE_LABEL} helperText={aiScopeHelper(value, isCloudFlow, workspaceName)} maxW="420px">
      <Flex role="radiogroup" aria-label={AI_SCOPE_LABEL} gap="20px" wrap="wrap" py="4px">
        {AI_SCOPE_OPTIONS.map(o => (
          <Radio key={o.value} name="create-ai-scope" value={o.value} checked={value === o.value} disabled={disabled}
            onChange={on => { if (on) onChange(o.value) }}>
            {o.label}
          </Radio>
        ))}
      </Flex>
      {value === 'workspace' && replaces && <Text role="note" fontSize="12.5px" color="warning.solid" mt="4px">
        This replaces the server the workspace uses now, {replaces}. Choose “This project only” to keep it.</Text>}
    </Field>
  )
}
