// The holder-keyed card's small parts (`HoldersRow`): who holds a credential, what one holder
// holds in a line of words, and the sentences its Remove asks with.
import { Box, Skeleton, Text } from '@varic/ui'
import type { EndpointScope } from '../../services/endpointService'
import type { MethodKind, ProviderDef } from '../../providers/types'
import { modelChip } from './server/endpointChecks'
import { isHeld } from './target'
import type { Held, ProviderTarget } from './target'

export type Who = 'team' | 'mine' | 'project'

/** One holder of a provider's credentials: the team's on the Varic server, this person's on
 *  this computer, or a project's own (its Settings › AI). */
export interface Holder {
  who: Who
  /** How it is worded is HolderBadge's (`holderText`), never the holder's own. */
  target: ProviderTarget
  /** May hold a personal sign-in (a Claude subscription, a ChatGPT sign-in): this computer's. */
  personal: boolean
  /** Where its model server is read and written. */
  server: EndpointScope
  /** Why its credentials cannot be changed now ('' when they can). */
  locked: string
  /** Offline: "last seen 14:02" ('' when the rows are live). */
  stale: string
  /** Its rows are not known: offline with nothing kept. */
  unknown: boolean
  /** The badge to draw when it differs from `who`: the create wizard's line says where Create will store it. */
  shown?: Who
  /** A server address example for its prober (a project's plane). */
  placeholder?: string
  /** false: what it holds is never spent by work in this scope (just me, for a cloud project),
   *  so it is never the line "In use". */
  spent?: boolean
}

/** One holder line: badge, what it holds, its acts -- one row, one height, hairline between. */
export const HOLDER_LINE = { align: 'center', gap: '12px', h: '44px', fontSize: '13px', borderColor: 'border.subtle' } as const
/** Every act on a holder line: one size, one height, one baseline. */
export const LINE_BUTTON = { size: 'sm', h: '28px', px: '10px' } as const

/** The models a held server serves, and how many passed Test server. */
export function serverCounts(target: ProviderTarget): { models: number; pass: number } {
  const st = target.serverStatus
  if (!st) return { models: 0, pass: 0 }
  const models = [...new Set(st.models)]
  return { models: models.length, pass: models.filter(id => modelChip(st.checks, id).usable).length }
}

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

/** What one holder holds, in words: "API key ··x7Qa", "Claude subscription · ash@", a server. */
export function HeldLine({ def, holder, held, inUse }: { def: ProviderDef; holder: Holder; held: Held; inUse: boolean }) {
  if (holder.unknown) return <Text color="fg.muted">Unknown while offline</Text>
  if (holder.target.error) return <Text role="alert" color="danger.solid" fontSize="12.5px">{holder.target.error}</Text>
  if (!holder.target.ready) return <Skeleton w="140px" h="12px" />
  if (!isHeld(held)) return <Text color="fg.muted" fontSize="13.5px">Not set up</Text>
  const plan = def.methods.find(m => m.personal)
  const counts = serverCounts(holder.target)
  return <Text truncate>
    {held.server && <><Text as="span" fontFamily="mono" fontSize="12.5px">{held.server}</Text>
      {holder.target.serverStatus && <Text as="span" color="fg.muted">{` · ${plural(counts.models, 'model')} · ${counts.pass} pass`}</Text>}</>}
    {held.plan && plan && <>{plan.label}{held.account && <Text as="span" color="fg.muted">{` · ${held.account}`}</Text>}</>}
    {held.plan && held.key && ' · '}
    {held.key && <>API key{held.tail && <Text as="span" fontFamily="mono" fontSize="12.5px">{` ··${held.tail}`}</Text>}</>}
    {held.key && held.check && checkLine(def, held.check)}
    {held.inherited && <Text as="span" color="fg.muted">{' · from your workspace'}</Text>}
    {holder.stale && <Text as="span" color="fg.muted">{` · ${holder.stale}`}</Text>}
    {inUse && <Box as="span" ml="8px" fontSize="12px" fontWeight={600} color="accent.solid">In use</Box>}
  </Text>
}

/** What the vendor's last check of a key said: accepted (quiet), refused, or could not be asked. */
function checkLine(def: ProviderDef, check: NonNullable<Held['check']>) {
  if (check.ok === false) return <Text as="span" color="danger.solid">{` · Refused by ${def.vendor}`}</Text>
  return check.ok ? <Text as="span" color="success.solid">{` · Key accepted by ${def.vendor}`}</Text>
    : <Text as="span" color="fg.muted">{` · Couldn’t reach ${def.vendor} to check`}</Text>
}

export type Removing = 'key' | 'plan' | 'server'

/** What Remove asks before it acts, and what happens next on this computer. */
export function removeAsk(def: ProviderDef, holder: Holder, what: Removing, ws: string, teamHolds: boolean): { title: string; then: string; act: string } {
  const plan = def.methods.find(m => m.personal)
  if (what === 'plan') {
    return { title: `Sign out of ${plan?.label ?? def.label} on this computer?`,
      then: teamHolds ? 'Runs here will use the team key instead.' : 'Runs here stop using it.', act: 'Sign out' }
  }
  const server = what === 'server'
  const act = server ? 'Disconnect' : 'Remove'
  const thing = server ? 'model server' : `${def.label} key`
  if (holder.who === 'project') {
    return { title: `${act} this project’s ${thing}?`, then: 'The project then uses the workspace’s.', act }
  }
  if (holder.who === 'team') {
    return { title: `${act} the ${thing} for everyone in ${ws}?`, then: 'Teammates and cloud agents stop using it.', act }
  }
  return { title: server ? 'Disconnect your model server?' : `Remove your ${thing} from this computer?`,
    then: teamHolds ? `Runs here will use the team ${server ? 'server' : 'key'} instead.` : 'Runs here stop using it.', act }
}

/** The ways a holder may connect a provider: the scope's own, less a sign-in where it holds none. */
export function holderMethods(def: ProviderDef, scoped: MethodKind[], holder: Holder): MethodKind[] {
  return scoped.filter(m => holder.personal || !def.methods.find(x => x.kind === m)?.personal)
}
