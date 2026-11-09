// The right pane for "Use a model ID…": whose model (no vendor preselected when there is a
// choice), the exact id, and Use. Enter in the field uses it too.
import { useState } from 'react'
import type { RefObject } from 'react'
import { Button, Input, SegmentedControl, Text, VStack } from '@varic/ui'
import { providerVendor } from '../../providers/registry'
import { splitTyped, typedIdError } from './typedId'
import type { ModelSelection } from './types'

interface TypedIdPaneProps {
  providers: string[]
  /** What the search box held: the id the person was looking for. */
  initial: string
  value: ModelSelection
  onUse: (model: string, provider: string) => void
  inputRef?: RefObject<HTMLInputElement>
}

export function TypedIdPane({ providers, initial, value, onUse, inputRef }: TypedIdPaneProps) {
  const typed = splitTyped(value.model)
  const was = typed?.provider ?? value.provider
  const [provider, setProvider] = useState(
    was && providers.includes(was) ? was : providers.length === 1 ? providers[0] : '')
  const [id, setId] = useState(initial.trim() || (typed?.id ?? (value.provider ? value.model : '')))
  const error = id ? typedIdError(id, provider) : null
  const ready = !!provider && !typedIdError(id, provider)
  const use = () => { if (ready) onUse(id.trim(), provider) }
  return (
    <VStack align="stretch" gap="10px">
      <Text textStyle="h4">Use a model ID</Text>
      <Text textStyle="caption" color="fg.muted" lineHeight="1.5">
        For a model the list doesn’t show yet. Type its exact ID — a wrong one fails when it runs, with the provider’s error.
      </Text>
      {providers.length > 1 ? (
        <SegmentedControl size="sm" semantics="radio" aria-label="Provider" value={provider} onChange={setProvider}
          items={providers.map(p => ({ value: p, label: providerVendor(p) }))} />
      ) : (
        <Text textStyle="caption" color="fg.muted">{providerVendor(providers[0] ?? '')}</Text>
      )}
      <Input ref={inputRef} size="sm" fontFamily="mono" aria-label="Model ID" placeholder="exact-model-id" value={id}
        invalid={!!error} onChange={e => setId(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); use() } }} />
      {error && <Text textStyle="caption" color="danger.solid" role="alert">{error}</Text>}
      <Button size="sm" alignSelf="start" disabled={!ready} onClick={use}>Use this ID</Button>
    </VStack>
  )
}
