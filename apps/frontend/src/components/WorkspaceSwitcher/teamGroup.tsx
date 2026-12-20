import { useCallback, useEffect, useState } from 'react'
import { Badge, Box, Flex, Menu, Skeleton, Text } from '@varic/ui'
import { Check, RefreshCw } from '@varic/ui/icons'
import { colors } from '../../design-system'
import { Place, placeText } from '../WorkspaceKind'
import { WorkspaceMark } from './WorkspaceMark'

// The switcher's Cloud group on the desktop's own page: the signed-in server's workspaces, asked
// by the shell (apps/desktop/lib/workspaces.js). The heading says the kind and the server, never a row.

export interface TeamWorkspace { id: number; name: string; slug: string; active: boolean; invited: boolean }

/** `state`: 'none' (no server yet), 'in', 'out', 'unreachable'. `ever`: signed in here before. */
export interface TeamList {
  origin: string | null
  host: string
  state: 'none' | 'in' | 'out' | 'unreachable'
  ever: boolean
  /** An invitation's link opened this app. */
  invited?: boolean
  /** IT fixed the server; absent on a shell that does not say. */
  locked?: boolean
  email: string
  workspaces: TeamWorkspace[]
  /** The list could not be read: `workspaces` is empty, and says nothing. */
  unread?: boolean
}

export type TeamGroupKind = 'join' | 'loading' | 'signed-out' | 'unreachable' | 'rows'

/** What the group draws. `undefined`: still asking. A person who never signed in to this server
 *  gets one way in, to set a workspace up or join one. */
export function teamGroupKind(list: TeamList | undefined): TeamGroupKind {
  if (list === undefined) return 'loading'
  if (list.state === 'in') return 'rows'
  if (list.state === 'none' || !list.ever) return 'join'
  return list.state === 'unreachable' ? 'unreachable' : 'signed-out'
}

/** The team list from the shell, asked again whenever the team page comes and goes. */
export function useTeamList(): { list: TeamList | undefined; reload: () => void } {
  const [list, setList] = useState<TeamList | undefined>(undefined)
  const read = useCallback(() => {
    window.varic?.teamWorkspaces?.()
      .then(setList)
      .catch(() => setList({ origin: null, host: '', state: 'unreachable', ever: true, email: '', workspaces: [] }))
  }, [])
  useEffect(() => {
    read()
    return window.varic?.onCloudChanged?.(read)
  }, [read])
  return { list, reload: () => { setList(undefined); read() } }
}

const caption = (text: string) => (
  <Box px="10px" py="6px">
    <Text textStyle="caption" color="fg.muted" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{text}</Text>
  </Box>
)

interface Props {
  list: TeamList | undefined
  /** Drawn over the team page: its active workspace is the one in front. */
  inFront?: boolean
  onOpen: (w: TeamWorkspace) => void
  onSignIn: () => void
  onRetry: () => void
  onSetUp: () => void
}

export function TeamGroup({ list, inFront = false, onOpen, onSignIn, onRetry, onSetUp }: Props) {
  const kind = teamGroupKind(list)
  const host = kind === 'loading' || kind === 'join' ? '' : list!.host
  return (
    <Box role="group" aria-label={placeText('cloud', host)} aria-busy={kind === 'loading' || undefined}>
      <Menu.Separator />
      <Menu.Label><Place kind="cloud" host={host} /></Menu.Label>
      {kind === 'loading' && [0, 1].map(i => <Box key={i} px="10px" py="6px"><Skeleton h="18px" w="140px" /></Box>)}
      {kind === 'join' && <Menu.Item value="team-set-up" onSelect={onSetUp}>Set up or join…</Menu.Item>}
      {kind === 'signed-out' && (
        <Menu.Item value="team-sign-in" onSelect={onSignIn}>Sign in to see your workspaces</Menu.Item>
      )}
      {kind === 'unreachable' && (
        <>
          {caption(`Can’t reach ${list!.host}`)}
          <Menu.Item value="team-retry" onSelect={onRetry}>
            <Flex as="span" align="center" gap="6px"><RefreshCw size={12} aria-hidden />Try again</Flex>
          </Menu.Item>
        </>
      )}
      {/* One radio set with this computer's rows. */}
      {kind === 'rows' && list!.workspaces.map(w => ({ w, checked: inFront && w.active })).map(({ w, checked }) => (
        <Menu.Item key={`team-${w.id}`} value={`team-${w.id}`} role="menuitemradio" aria-checked={checked}
          fontWeight={checked ? 600 : 400} onSelect={() => { if (!checked) onOpen(w) }}>
          <Flex as="span" align="center" gap="8px" flex="1" minW="0">
            <WorkspaceMark name={w.name} slug={w.slug} />
            <Box as="span" flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">{w.name}</Box>
            {w.invited && <Badge tone="warning" variant="subtle">Invited</Badge>}
            {checked && <Check size={12} color={colors.accent} aria-hidden />}
          </Flex>
        </Menu.Item>
      ))}
    </Box>
  )
}

/** Who is signed in where, and the server's two doors. Signed in only. */
export function ServerBlock({ list, onSwitch, onSignOut }: { list: TeamList; onSwitch: () => void; onSignOut: () => void }) {
  return (
    <>
      <Menu.Separator />
      {/* Not a Menu.Item: context, and a focusable row that does nothing is a dead end. */}
      {caption(`${list.email} on ${list.host}`)}
      <Menu.Item value="switch-server" onSelect={onSwitch}>Switch server…</Menu.Item>
      <Menu.Item value="sign-out" onSelect={onSignOut}>Sign out of {list.host}</Menu.Item>
    </>
  )
}
