// Every provider one scope may connect, as cards -- THE connect list. The scope's server says which
// providers and which ways (`useProviders`); each card's lines are keyed by who holds it
// (`holders.ts`). Settings › AI providers, a project's Settings › AI, the connect dialog and the
// create wizard all draw this, so one scope offers one list everywhere.
import { Button, Flex, Skeleton, Text } from '@varic/ui'
import { scopedRows } from '../../providers/registry'
import { useProviders } from '../../providers/useProviders'
import type { ProviderId, ProviderScope } from '../../providers/types'
import { HoldersRow } from './HoldersRow'
import type { Holder } from './holderParts'

export interface ProviderListProps {
  scope: ProviderScope
  /** Each card's lines, keyed by who holds it; `workspace` names the team in its sentences. */
  holders: { list: Holder[]; workspace: string }
  /** Only these providers (the dialog opened for one). */
  only?: string[]
  /** A word under a card's name ("Needed by the AI you chose"). */
  note?: (id: ProviderId) => string | undefined
  usedBy?: (id: ProviderId) => string
  onChange?: (id: ProviderId) => void
  /** The card opened on its models (`?open=endpoint`). */
  open?: string
}

export function ProviderList({ scope, holders, only, note, usedBy, onChange, open }: ProviderListProps) {
  const { view, error, reload } = useProviders(scope)
  if (error) {
    return <Flex gap="10px" align="center"><Text role="alert" color="danger.solid" fontSize="13px">Couldn’t read the AI providers.</Text>
      <Button size="sm" variant="ghost" onClick={() => void reload()}>Try again</Button></Flex>
  }
  // Each holder's own read answers on its own lines (`HeldLine`), never the whole list.
  if (!view) return <Flex direction="column" gap="8px" aria-busy="true">{[0, 1, 2, 3, 4].map(i => <Skeleton key={i} h="58px" borderRadius="14px" />)}</Flex>
  const draft = holders.list.some(h => h.target.draft)
  return <Flex direction="column" gap="12px">
    {scopedRows(view, { only, draft }).map(({ def, methods }) => <HoldersRow key={def.id} def={def} methods={methods} holders={holders.list}
      workspace={holders.workspace} open={open === def.id} note={note?.(def.id)} usedBy={usedBy?.(def.id)} onChange={id => onChange?.(id)} />)}
  </Flex>
}
