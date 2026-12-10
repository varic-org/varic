import { useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { Badge, Box, Button, Flex, Heading, Span, Text } from '@varic/ui'
import { EmptyState } from '../../../design-system/components/EmptyState'
import AddPeopleModal from './AddPeopleModal'
import { CopyInviteLink } from './CopyInviteLink'
import { devtoolsService } from '../../../services'
import { extractError } from '../../../utils/apiError'
import { isFixedUserHost } from '../../../utils/runnerStatus'

// ── The roster wire shape ─────────────────────────────────────────────────────
// `GET /api/devtools/workspaces/{id}/members/` answers the whole Teams question in
// one read — members, join requests and pending invitations together — precisely so
// the two tab counts and the requests card can never disagree with each other.
//
// Field names mirror WorkspaceRosterOut in `services/backend/devtools/api/__init__.py`
// The wire shape and its calls live in devtoolsService — one definition, because a
// parallel copy in a component is exactly how `status: string` and a proper union
// drift apart. Re-exported here so the shell keeps a single import from this module.
import type { WorkspaceRoster, WorkspaceMember as RosterMember,
  WorkspaceInvitation as RosterInvitation } from '../../../services/devtoolsService'

export type { WorkspaceRoster, RosterMember, RosterInvitation }

export const fetchRoster = (workspaceId: number) => devtoolsService.workspaceRoster(workspaceId)
const suspendMember = (id: number, userId: number) => devtoolsService.suspendMember(id, userId)
const restoreMember = (id: number, userId: number) => devtoolsService.restoreMember(id, userId)
const revokeInvitation = (id: number, inviteId: number) => devtoolsService.revokeInvitation(id, inviteId)

/** The one card treatment on this screen. Exported so the shell's Account and
 *  Workspace panes use the same box rather than inventing a second one. */
export function SettingsCard({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <Box
      bg="bg.surface"
      border="1px solid"
      borderColor="border.default"
      borderRadius="10px"
      p="16px"
      mb="16px"
    >
      {title && <Text textStyle="label" color="fg.muted" mb="12px">{title}</Text>}
      {children}
    </Box>
  )
}

function formatWhen(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

/** Identity column — shared by request rows and member rows so a person looks the
 *  same wherever they appear.
 *
 *  Collapses to ONE line when `name` and `email` are the same address. Since signup
 *  sets the username to the email, the two slots would otherwise print the identical
 *  string in two type sizes, which reads as a rendering bug. Compared
 *  case-insensitively because older accounts carry a derived username that may differ
 *  from the address only in case. */
function Person({ name, email }: { name: string; email?: string }) {
  const primary = name || email || '—'
  const secondary = email && email.toLowerCase() !== primary.toLowerCase() ? email : null
  return (
    <Box minW="0">
      <Text textStyle="bodySmall" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
        {primary}
      </Text>
      {secondary && (
        <Text
          textStyle="caption"
          color="fg.muted"
          overflow="hidden"
          textOverflow="ellipsis"
          whiteSpace="nowrap"
        >
          {secondary}
        </Text>
      )}
    </Box>
  )
}

function ListRow({ children, below }: { children: ReactNode; below?: ReactNode }) {
  return (
    <Box
      py="12px"
      borderBottom="1px solid"
      borderColor="border.subtle"
      _first={{ pt: '0' }}
      _last={{ pb: '0', borderBottom: 'none' }}
    >
      <Flex justify="space-between" align="center" gap="12px">{children}</Flex>
      {below}
    </Box>
  )
}

type TabKey = 'members' | 'invitations'
const TAB_ORDER: TabKey[] = ['members', 'invitations']

interface TeamsPaneProps {
  roster: WorkspaceRoster
  /** The signed-in user's id, so their own row can withhold destructive controls.
   *  Null when /me/ hasn't answered — in which case nobody is treated as self,
   *  which is the safe direction: the backend still refuses a self-remove. */
  meUserId: number | null
  /** Refetches the roster in the shell. Every mutation calls it. */
  onChanged: () => Promise<unknown>
}

/**
 * Teams — who is in this workspace, who asked to be, and who was invited.
 *
 * Two rules shape everything below:
 *
 *  1. **Requests sit above the tabs.** A join request is the only thing on this
 *     screen where somebody is blocked on the viewer. Burying it in a third tab
 *     would make the one urgent item the one you have to go looking for.
 *  2. **Every mutation refetches rather than patching local state.** Two tab counts,
 *     a requests card and a member list are four views of one roster; patching one
 *     of them locally is how they start disagreeing.
 */
export default function TeamsPane({ roster, meUserId, onChanged }: TeamsPaneProps) {
  const [tab, setTab] = useState<TabKey>('members')
  const [inviteOpen, setInviteOpen] = useState(false)
  // A single in-flight key rather than a per-row boolean: every action refetches the
  // whole roster, so two overlapping clicks race the same read and the loser's
  // response overwrites the winner's.
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const tabRefs = useRef<Record<TabKey, HTMLDivElement | null>>({ members: null, invitations: null })

  const act = (key: string, run: () => Promise<unknown>) => {
    setBusy(key)
    setError(null)
    run()
      .then(() => onChanged())
      .catch(err => setError(extractError(err)))
      .finally(() => setBusy(null))
  }

  const selectTab = (key: TabKey, focus = false) => {
    setTab(key)
    if (focus) tabRefs.current[key]?.focus()
  }

  // Arrow keys move selection AND focus (automatic activation) — correct here
  // because switching tabs costs nothing: both panels are already loaded.
  const onTabKeyDown = (e: KeyboardEvent<HTMLDivElement>, index: number) => {
    const last = TAB_ORDER.length - 1
    let next: number | null = null
    if (e.key === 'ArrowRight') next = index === last ? 0 : index + 1
    else if (e.key === 'ArrowLeft') next = index === 0 ? last : index - 1
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = last
    else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      selectTab(TAB_ORDER[index])
      return
    }
    if (next === null) return
    e.preventDefault()
    selectTab(TAB_ORDER[next], true)
  }

  const tabLabel: Record<TabKey, string> = {
    members: 'Members',
    invitations: 'Pending invitations',
  }
  const tabCount: Record<TabKey, number> = {
    members: roster.members.length,
    invitations: roster.invitations.length,
  }

  return (
    <Box>
      <Flex justify="space-between" align="flex-start" gap="16px" mb="20px">
        <Box minW="0">
          <Heading level={2} mb="4px">Teams</Heading>
          <Text textStyle="bodySmall" color="fg.muted">
            Everyone in {roster.name}, and everyone waiting to get in.
          </Text>
        </Box>
        {roster.is_admin && !isFixedUserHost() && (
          <Button flexShrink={0} onClick={() => setInviteOpen(true)}>
            Add people
          </Button>
        )}
      </Flex>

      {error && (
        <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="16px">
          {error}
        </Text>
      )}

      {roster.requests.length > 0 && (
        <SettingsCard title={`Requests · ${roster.requests.length}`}>
          <Text textStyle="bodySmall" color="fg.muted" mb="12px">
            {roster.is_admin
              ? 'These people asked to join. A request grants nothing until you approve it.'
              : 'These people asked to join. An admin has to approve them.'}
          </Text>
          {roster.requests.map(member => (
            <ListRow key={member.user_id}>
              {/* `username` is the only name the roster carries, and since signup it IS
                  the email — so most rows now show one line. FOLLOW-UP (separate PR, a
                  product call): a real `display_name` on the backend is the actual fix.
                  Deriving one from the address local part is not — it invents a name the
                  person never chose. */}
              <Person name={member.username} email={member.email} />
              {roster.is_admin && (
                <Flex gap="8px" flexShrink={0}>
                  <Button
                    size="sm"
                    loading={busy === `approve:${member.user_id}`}
                    disabled={busy !== null}
                    onClick={() => act(`approve:${member.user_id}`,
                      () => devtoolsService.approveWorkspaceMember(roster.id, member.user_id))}
                  >
                    Approve
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    loading={busy === `deny:${member.user_id}`}
                    disabled={busy !== null}
                    onClick={() => act(`deny:${member.user_id}`,
                      () => devtoolsService.removeWorkspaceMember(roster.id, member.user_id))}
                  >
                    Deny
                  </Button>
                </Flex>
              )}
            </ListRow>
          ))}
        </SettingsCard>
      )}

      <Flex
        role="tablist"
        aria-label="Team lists"
        borderBottom="1px solid"
        borderColor="border.default"
        gap="20px"
        mb="16px"
      >
        {TAB_ORDER.map((key, index) => {
          const active = key === tab
          return (
            <Box
              key={key}
              ref={(el: HTMLDivElement | null) => { tabRefs.current[key] = el }}
              role="tab"
              id={`teams-tab-${key}`}
              aria-controls={`teams-panel-${key}`}
              aria-selected={active}
              // Roving tabindex: one stop for the whole tablist, arrows move within it.
              tabIndex={active ? 0 : -1}
              onClick={() => selectTab(key)}
              onKeyDown={e => onTabKeyDown(e, index)}
              cursor="pointer"
              pb="10px"
              mb="-1px"
              borderBottom="2px solid"
              borderBottomColor={active ? 'accent.solid' : 'transparent'}
              _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
            >
              <Text
                textStyle="bodySmall"
                fontWeight={600}
                color={active ? 'accent.solid' : 'fg.muted'}
              >
                {tabLabel[key]}
                <Span color="fg.muted" fontWeight={400} ml="6px">{tabCount[key]}</Span>
              </Text>
            </Box>
          )
        })}
      </Flex>

      {/* Both panels stay MOUNTED but `hidden`, so each tab's `aria-controls` resolves
          to a real element; their contents are still gated on the active tab so the
          inactive list isn't built. */}
      <Box
        role="tabpanel"
        id="teams-panel-members"
        aria-labelledby="teams-tab-members"
        tabIndex={0}
        hidden={tab !== 'members'}
      >
        {tab === 'members' && (
          <SettingsCard>
            {roster.members.length === 0 ? (
              <EmptyState
                compact
                title="No members yet"
                description="Nobody has joined this workspace."
              />
            ) : (
              roster.members.map(member => {
                const isSelf = meUserId !== null && member.user_id === meUserId
                const suspended = member.status === 'suspended'
                return (
                  <ListRow key={member.user_id}>
                    <Person name={member.username} email={member.email} />
                    <Flex align="center" gap="8px" flexShrink={0}>
                      {suspended && <Badge tone="warning" variant="subtle">Suspended</Badge>}
                      {isSelf && <Badge tone="neutral" variant="subtle">You</Badge>}
                      {/* Nobody gets destructive controls on their own row — leaving is a
                          different decision from being removed, and it does not belong on
                          the screen you administer other people from. */}
                      {roster.is_admin && !isSelf && (suspended ? (
                        <Button
                          size="sm"
                          variant="outline"
                          loading={busy === `restore:${member.user_id}`}
                          disabled={busy !== null}
                          onClick={() => act(`restore:${member.user_id}`,
                            () => restoreMember(roster.id, member.user_id))}
                        >
                          Restore
                        </Button>
                      ) : (
                        <>
                          {/* Suspend is the quiet, reversible one; Remove carries the
                              border and the danger colour because it is not undoable. */}
                          <Button
                            size="sm"
                            variant="ghost"
                            loading={busy === `suspend:${member.user_id}`}
                            disabled={busy !== null}
                            onClick={() => act(`suspend:${member.user_id}`,
                              () => suspendMember(roster.id, member.user_id))}
                          >
                            Suspend
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            color="danger.solid"
                            borderColor="danger.solid"
                            _hover={{ bg: 'danger.subtle' }}
                            loading={busy === `remove:${member.user_id}`}
                            disabled={busy !== null}
                            onClick={() => act(`remove:${member.user_id}`,
                              () => devtoolsService.removeWorkspaceMember(roster.id, member.user_id))}
                          >
                            Remove
                          </Button>
                        </>
                      ))}
                    </Flex>
                  </ListRow>
                )
              })
            )}
          </SettingsCard>
        )}
      </Box>

      <Box
        role="tabpanel"
        id="teams-panel-invitations"
        aria-labelledby="teams-tab-invitations"
        tabIndex={0}
        hidden={tab !== 'invitations'}
      >
        {tab === 'invitations' && (
          <SettingsCard>
            {roster.invitations.length === 0 ? (
              <EmptyState
                compact
                title="Nobody has been invited yet"
                description={isFixedUserHost()
                  ? 'This copy of Varic runs on this computer for one person.'
                  : roster.is_admin
                    ? 'Use Add people to invite someone.'
                    : 'An admin can invite people.'}
              />
            ) : (
              roster.invitations.map(invite => (
                <CopyInviteLink
                  key={invite.id}
                  url={roster.is_admin && !invite.expired ? invite.invite_url : null}
                  email={invite.email}
                >
                  {(copyButton, copyFallback) => (
                    <ListRow below={copyFallback}>
                      <Box minW="0">
                        <Text
                          textStyle="bodySmall"
                          overflow="hidden"
                          textOverflow="ellipsis"
                          whiteSpace="nowrap"
                        >
                          {invite.email}
                        </Text>
                        <Text textStyle="caption" color="fg.muted">
                          {invite.invited_by ? `Invited by ${invite.invited_by}` : 'Invited'}
                          {formatWhen(invite.created_at) && ` · ${formatWhen(invite.created_at)}`}
                          {!invite.expired && formatWhen(invite.expires_at) && ` · expires ${formatWhen(invite.expires_at)}`}
                        </Text>
                      </Box>
                      <Flex align="center" gap="8px" flexShrink={0}>
                        {invite.expired && <Badge tone="warning" variant="subtle">Expired</Badge>}
                        {copyButton}
                        {roster.is_admin && (
                          <Button
                            size="sm"
                            variant="outline"
                            loading={busy === `invite:${invite.id}`}
                            disabled={busy !== null}
                            onClick={() => act(`invite:${invite.id}`,
                              () => revokeInvitation(roster.id, invite.id))}
                          >
                            Cancel
                          </Button>
                        )}
                      </Flex>
                    </ListRow>
                  )}
                </CopyInviteLink>
              ))
            )}
          </SettingsCard>
        )}
      </Box>

      <AddPeopleModal
        workspaceId={roster.id}
        open={inviteOpen}
        emailEnabled={roster.email_enabled}
        onClose={() => setInviteOpen(false)}
        onInvited={() => { void onChanged() }}
      />
    </Box>
  )
}
