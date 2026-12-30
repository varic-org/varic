import type { ReactNode } from 'react'
import { Badge, Box, Button, Flex, Menu, MenuContent, MenuItem, MenuLabel, MenuTrigger, Text, Tooltip } from '@varic/ui'
import { ChevronDown } from '@varic/ui/icons'
import { Person } from './Person'
import { when } from '../AgentsLocalTab/turnPresentation'
import { viaLabel } from '../../../utils/personVia'
import { personName } from '../../../utils/outsidePeople'
import type { OutsidePerson, WorkspaceMember } from '../../../services/devtoolsService'

export const OUTSIDE_COLUMNS = 'minmax(0, 1.4fr) minmax(0, 1fr) 72px 88px 96px'

const NUM = { textAlign: 'right', fontVariantNumeric: 'tabular-nums' } as const

/** One grid row of the Outside people table; the header row uses it too. */
export function OutsideGridRow({ children, header }: { children: ReactNode; header?: boolean }) {
  return (
    <Box
      role="row"
      display="grid"
      gridTemplateColumns={OUTSIDE_COLUMNS}
      columnGap="16px"
      alignItems="center"
      pt={header ? '0' : '12px'}
      pb={header ? '8px' : '12px'}
      borderBottom="1px solid"
      borderColor="border.subtle"
      _last={{ pb: '0', borderBottom: 'none' }}
    >
      {children}
    </Box>
  )
}

interface Props {
  person: OutsidePerson
  /** Active members, best match first. */
  candidates: WorkspaceMember[]
  busy: string | null
  onLink: (person: OutsidePerson, member: WorkspaceMember) => void
  onUnlink: (person: OutsidePerson) => void
  actionRef: (el: HTMLButtonElement | null) => void
}

export function OutsidePersonRow({ person: p, candidates, busy, onLink, onUnlink, actionRef }: Props) {
  const name = personName(p)
  const lastSeen = p.last_seen ? new Date(p.last_seen) : null

  const member = p.user ? (
    <Box minW="0">
      <Text textStyle="bodySmall" truncate>{p.user.name}</Text>
      <Text textStyle="caption" color="fg.muted">
        {p.linked_how === 'auto' ? 'Matched by email' : 'Linked by an admin'}
      </Text>
    </Box>
  ) : p.vouched ? (
    <Text textStyle="bodySmall" color="fg.muted">No account</Text>
  ) : (
    <Box>
      <Tooltip label="Webhooks don't prove who sent them, so this person can't be linked to a member.">
        <Badge tone="warning" variant="subtle" tabIndex={0}>Not verified</Badge>
      </Tooltip>
    </Box>
  )

  const action = p.user ? (
    <Button
      ref={actionRef}
      size="sm"
      variant="ghost"
      aria-label={`Unlink ${name} from ${p.user.name}`}
      loading={busy === `unlink:${p.id}`}
      disabled={busy !== null}
      onClick={() => onUnlink(p)}
    >
      Unlink
    </Button>
  ) : p.vouched ? (
    <Menu onSelect={({ value }) => {
      const m = candidates.find(c => String(c.user_id) === value)
      if (m) onLink(p, m)
    }}>
      <MenuTrigger asChild>
        <Button
          ref={actionRef}
          size="sm"
          variant="outline"
          aria-label={`Link ${name} to a member`}
          loading={busy === `link:${p.id}`}
          disabled={busy !== null}
        >
          Link <ChevronDown size={14} />
        </Button>
      </MenuTrigger>
      <MenuContent maxH="280px" overflowY="auto">
        <MenuLabel>Link to a member</MenuLabel>
        {candidates.map(m => (
          <MenuItem key={m.user_id} value={String(m.user_id)}>
            <Person name={m.username} email={m.email} />
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  ) : null

  return (
    <OutsideGridRow>
      <Flex role="cell" align="center" gap="8px" minW="0">
        <Person name={name} email={p.email} />
        <Badge tone="neutral" variant="subtle" flexShrink={0}>{viaLabel(p.via)}</Badge>
      </Flex>
      <Box role="cell" minW="0">{member}</Box>
      <Text role="cell" textStyle="bodySmall" {...NUM}>{p.runs_30d}</Text>
      <Text role="cell" textStyle="bodySmall" color="fg.muted" title={lastSeen?.toLocaleString()}>
        {p.last_seen ? when(p.last_seen) : '—'}
      </Text>
      <Flex role="cell" justify="flex-end">{action}</Flex>
    </OutsideGridRow>
  )
}
