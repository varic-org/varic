import { useEffect, useState } from 'react'
import { Badge, Box, Button, Flex, Menu, Modal, Text } from '@varic/ui'
import { ChevronDown, Check } from '@varic/ui/icons'
import { colors } from '..'
import { devtoolsService } from '../../services'
import type { Workspace } from '../../services/devtoolsService'
import { extractError, statusOf } from '../../utils/apiError'
import { isFixedUserHost } from '../../utils/runnerStatus'
import { hasCloudAccount, useCloudAccount } from '../../auth/useCloudAccount'
import { addWorkspaceTarget, shownEmail, switcherRows } from '../../utils/cloudAccount'
import type { SwitcherRow } from '../../utils/cloudAccount'
import { writeCloud } from '../../utils/cloudProjects'
import { WORKSPACES_CHANGED, pickActiveWorkspace } from '../../utils/activeWorkspace'

// ── Workspace mark ────────────────────────────────────────────────────────────

export type WorkspaceMarkSize = 'sm' | 'md'

const MARK_SIZE: Record<WorkspaceMarkSize, { box: string; font: string }> = {
  sm: { box: '18px', font: '10px' },
  md: { box: '32px', font: '14px' },
}

// Deliberately no danger tone: a red workspace mark reads as "something is wrong
// with this workspace" every time the user glances at the nav.
const MARK_TONES = [
  { bg: 'accent.subtle', fg: 'accent.solid' },
  { bg: 'info.subtle', fg: 'info.solid' },
  { bg: 'success.subtle', fg: 'success.solid' },
  { bg: 'warning.subtle', fg: 'warning.solid' },
  { bg: 'type.frontend.subtle', fg: 'type.frontend.solid' },
  { bg: 'type.fullstack.subtle', fg: 'type.fullstack.solid' },
] as const

// Keyed on the slug, not the name: the slug is globally unique and immutable in
// practice, so a workspace keeps the same colour after someone renames it.
function toneForSlug(slug: string) {
  let hash = 0
  for (let i = 0; i < slug.length; i++) hash = (hash * 31 + slug.charCodeAt(i)) | 0
  return MARK_TONES[Math.abs(hash) % MARK_TONES.length]
}

export interface WorkspaceMarkProps {
  name: string
  slug: string
  size?: WorkspaceMarkSize
}

// Renders as a <span> so it stays valid inside the trigger <button> and inside the
// <span>-based rows in the menu.
export function WorkspaceMark({ name, slug, size = 'sm' }: WorkspaceMarkProps) {
  const tone = toneForSlug(slug)
  const dims = MARK_SIZE[size]
  const letter = (name.trim().charAt(0) || slug.charAt(0) || '?').toUpperCase()
  return (
    <Flex
      as="span"
      aria-hidden="true"
      display="inline-flex"
      align="center"
      justify="center"
      flexShrink={0}
      w={dims.box}
      h={dims.box}
      borderRadius="6px"
      bg={tone.bg}
      color={tone.fg}
      fontSize={dims.font}
      fontWeight={700}
      lineHeight="1"
    >
      {letter}
    </Flex>
  )
}

// ── Switcher ──────────────────────────────────────────────────────────────────

export interface WorkspaceSwitcherProps {
  // Fired after the active workspace actually changed server-side. Every workspace
  // read (projects above all) is scoped to it, so the caller MUST refetch — hence
  // required rather than optional.
  onSwitched: (workspace: Workspace) => void
  // Create/Join own routes and modals this component cannot reach. Required so the
  // menu can never render an item that silently does nothing. A sentence they resolve
  // to is shown as the menu's error.
  onCreateWorkspace: () => Promise<string> | void
  onJoinWorkspace: () => Promise<string> | void
}

/**
 * Workspace context in the global header — the sibling of NavProjectSwitcher, and
 * the level above it: a project lives inside exactly one workspace.
 *
 * Invitations are listed but NOT switchable. An invited row grants nothing until
 * the invitee accepts, so selecting one opens a confirm instead of activating a
 * workspace the user has not agreed to join.
 */
export default function WorkspaceSwitcher({
  onSwitched,
  onCreateWorkspace,
  onJoinWorkspace,
}: WorkspaceSwitcherProps) {
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null)
  const [email, setEmail] = useState<string>('')
  const [meId, setMeId] = useState<number | null>(null)
  const [invite, setInvite] = useState<Workspace | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  // In the desktop app the person is the Varic server's account, not the app's local user.
  const account = useCloudAccount()
  const signedInAs = shownEmail(hasCloudAccount(), account, email)

  // Re-read after every mutation instead of patching the row we changed: activate and
  // accept both move `is_active` on OTHER rows too, which a local patch would miss.
  const load = () => devtoolsService.listWorkspaces().then(setWorkspaces)

  useEffect(() => {
    let cancelled = false
    // Read again in place when a workspace is renamed here or the shell's workspace changes.
    const read = () => devtoolsService.listWorkspaces()
      .then((list) => { if (!cancelled) setWorkspaces(list) })
      .catch(() => { if (!cancelled) setWorkspaces(w => w ?? []) }) // the header degrades to "No workspace"
    read()
    window.addEventListener(WORKSPACES_CHANGED, read)
    const off = window.varic?.onCloudChanged?.(read)
    // The footer needs the address and self-decline needs the id.
    devtoolsService.me()
      .then((user) => {
        if (cancelled) return
        setMeId(user.id)
        setEmail(user.email || user.username)
      })
      .catch(() => {}) // silent: the footer is context, not function
    return () => { cancelled = true; window.removeEventListener(WORKSPACES_CHANGED, read); off?.() }
  }, [])

  if (workspaces === null) return null

  const joined = workspaces.filter(w => w.status === 'active')
  const invitations = workspaces.filter(w => w.status === 'invited')
  // The server marks the one a write lands in when the session has picked none.
  const current = pickActiveWorkspace(workspaces)
  // Workspace names only. In the app they are the signed-in account's, and choosing one makes
  // it the active one on the Varic server (the shell sends it); the button names the checked row.
  const shell = hasCloudAccount()
  const rows = switcherRows(joined, current?.id ?? null, { shell, cloud: account?.workspaces })
  const currentRow = rows.find(r => r.current) ?? null
  const canAdd = addWorkspaceTarget('create', { shell, fixedUser: isFixedUserHost() }) !== null
  const add = (go: () => Promise<string> | void) => () => {
    setError(null)
    void Promise.resolve(go()).then(e => { if (e) setError(e) })
  }
  const pick = (row: SwitcherRow) => {
    setError(null)
    if (shell) {
      if (row.current) return
      void writeCloud(window.varic?.cloudProjectWrite, { action: 'activate', id: row.id })
        .then(e => { if (e) setError(e); else if (current) onSwitched(current) })
      return
    }
    const workspace = joined.find(w => w.id === row.id)
    if (workspace) switchTo(workspace)
  }

  const switchTo = (workspace: Workspace) => {
    if (workspace.id === current?.id) return
    setError(null)
    devtoolsService.activateWorkspace(workspace.id)
      .then((updated) => load().then(() => onSwitched(updated)))
      .catch(err => setError(extractError(err)))
  }

  const acceptInvite = (workspace: Workspace) => {
    setBusy(true); setError(null)
    devtoolsService.acceptWorkspaceInvite(workspace.id)
      .then((updated) => {
        setInvite(null)
        // Accepting also makes it the active workspace server-side, so the caller is
        // looking at another workspace's data until it refetches.
        return load().then(() => onSwitched(updated))
      })
      .catch(err => setError(extractError(err)))
      .finally(() => setBusy(false))
  }

  const declineInvite = (workspace: Workspace) => {
    if (meId === null) return
    setBusy(true); setError(null)
    devtoolsService.removeWorkspaceMember(workspace.id, meId)
      .then(() => { setInvite(null); return load() })
      .catch((err) => {
        // The delete route is admin-gated on the CALLER, and an invitee is not an
        // admin of the workspace that invited them — so this 403s until the backend
        // lets a subject remove their own non-active row. Say that, rather than let
        // "Only workspace admins can do that" land on someone declining an invite.
        setError(statusOf(err) === 403
          ? 'Declining isn’t available yet — ask a workspace admin to withdraw the invitation.'
          : extractError(err))
      })
      .finally(() => setBusy(false))
  }

  return (
    <>
      <Menu>
        <Menu.Trigger asChild>
          <Button
            variant="plain"
            title="Switch workspace"
            font="body"
            fontSize="13px"
            fontWeight={600}
            px="10px"
            py="5px"
            borderRadius="6px"
            display="inline-flex"
            alignItems="center"
            gap="6px"
            color="fg.default"
            _hover={{ bg: 'bg.subtle' }}
          >
            {currentRow && <WorkspaceMark name={currentRow.name} slug={currentRow.slug} />}
            {currentRow?.name ?? 'No workspace'}
            {/* lucide takes a CSS colour, not a Chakra token — same as NavProjectSwitcher. */}
            <ChevronDown size={12} color={colors.muted} />
          </Button>
        </Menu.Trigger>

        <Menu.Content minW="248px">
          {error && (
            <Box px="10px" py="7px">
              <Text role="alert" textStyle="caption" color="danger.solid">{error}</Text>
            </Box>
          )}

          {rows.length > 0 && <Menu.Label>Workspaces</Menu.Label>}
          {rows.map((row) => (
            <Menu.Item
              key={row.key}
              value={row.key}
              fontWeight={row.current ? 600 : 400}
              // One of a set, the current one checked: the ✓ is drawn for the eye only.
              role="menuitemradio"
              aria-checked={row.current}
              onSelect={() => pick(row)}
            >
              <Flex as="span" align="center" gap="8px" flex="1" minW="0">
                <WorkspaceMark name={row.name} slug={row.slug} />
                <Box as="span" flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                  {row.name}
                </Box>
                {row.current && <Check size={12} color={colors.accent} aria-hidden />}
              </Flex>
            </Menu.Item>
          ))}

          {invitations.length > 0 && (
            <>
              <Menu.Separator />
              <Menu.Label>Invitations</Menu.Label>
              {invitations.map((workspace) => (
                <Menu.Item
                  key={workspace.id}
                  value={`invite-${workspace.id}`}
                  onSelect={() => { setError(null); setInvite(workspace) }}
                >
                  <Flex as="span" align="center" gap="8px" flex="1" minW="0">
                    <WorkspaceMark name={workspace.name} slug={workspace.slug} />
                    <Box as="span" flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                      {workspace.name}
                    </Box>
                    <Badge tone="warning" variant="subtle">Invited</Badge>
                  </Flex>
                </Menu.Item>
              ))}
            </>
          )}

          {/* The backend inside the desktop app has one user and one workspace, so alone it
              offers neither; signed in to a Varic server the rows are that account's, and
              these act on that server (utils/cloudAccount addWorkspaceTarget). */}
          {canAdd && (
            <>
              <Menu.Separator />
              <Menu.Item value="create-workspace" onSelect={add(onCreateWorkspace)}>
                Create a workspace
              </Menu.Item>
              <Menu.Item value="join-workspace" onSelect={add(onJoinWorkspace)}>
                Join a workspace
              </Menu.Item>
            </>
          )}

          {signedInAs && (
            <>
              <Menu.Separator />
              {/* Not a Menu.Item: it is context, and a focusable row that does nothing
                  is a dead end for keyboard users. */}
              <Box px="10px" py="6px">
                <Text textStyle="caption" color="fg.muted" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                  Signed in as {signedInAs}
                </Text>
              </Box>
            </>
          )}
        </Menu.Content>
      </Menu>

      <Modal
        open={invite !== null}
        onOpenChange={(open) => { if (!open) setInvite(null) }}
        size="sm"
        aria-label="Workspace invitation"
      >
        <Modal.Header>
          <Modal.Title>Join {invite?.name}?</Modal.Title>
        </Modal.Header>
        <Modal.Body>
          <Text textStyle="bodySmall" color="fg.muted">
            You were invited to <Text as="span" color="fg.default">{invite?.name}</Text>. Joining
            makes it your active workspace and gives you access to its projects.
          </Text>
          {error && (
            <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="10px">{error}</Text>
          )}
        </Modal.Body>
        <Modal.Footer>
          <Button
            variant="outline"
            disabled={busy || meId === null}
            onClick={() => invite && declineInvite(invite)}
          >
            Decline
          </Button>
          <Button disabled={busy} onClick={() => invite && acceptInvite(invite)}>
            {busy ? 'Joining…' : 'Join workspace'}
          </Button>
        </Modal.Footer>
      </Modal>
    </>
  )
}
