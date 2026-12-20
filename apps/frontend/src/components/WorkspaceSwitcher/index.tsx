import { useEffect, useState } from 'react'
import type { MouseEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Badge, Box, Button, Flex, Menu, Modal, Text } from '@varic/ui'
import { ChevronDown, Check } from '@varic/ui/icons'
import { colors } from '../../design-system'
import { devtoolsService } from '../../services'
import type { Workspace } from '../../services/devtoolsService'
import { extractError, statusOf } from '../../utils/apiError'
import { WORKSPACES_CHANGED, pickActiveWorkspace } from '../../utils/activeWorkspace'
import { KIND_WORD, KindBadge, Place, kindHere, placeText } from '../WorkspaceKind'
import { WorkspaceMark } from './WorkspaceMark'
import { openTeam as openTeamPage } from './teamOpen'
import { ServerBlock, TeamGroup, useTeamList } from './teamGroup'
import type { TeamWorkspace } from './teamGroup'

export { WorkspaceMark } from './WorkspaceMark'
export type { WorkspaceMarkProps, WorkspaceMarkSize } from './WorkspaceMark'

/** Where the switcher is drawn: the desktop's own page (this computer's workspaces + the team
 *  server's), the team page inside the desktop (its button alone: the shell draws the menu), or a
 *  browser. */
export type SwitcherPlace = 'desktop' | 'teamPage' | 'browser'

export function switcherPlace(): SwitcherPlace {
  if (typeof window === 'undefined') return 'browser'
  if (window.varic?.teamWorkspaces) return 'desktop'
  return window.varicCloudHandsBack?.includes('menu') ? 'teamPage' : 'browser'
}

/** A team page opened to answer an invitation: `?invitation=<workspace id>`. */
const INVITATION = 'invitation'
/** The desktop's create page; the last opens it with Cloud picked. */
export const NEW_WORKSPACE_PATH = '/workspaces/new'
/** From a team page: Cancel goes back to it. */
export const NEW_WORKSPACE_FROM_CLOUD_PATH = `${NEW_WORKSPACE_PATH}?from=cloud`
export const NEW_CLOUD_WORKSPACE_PATH = `${NEW_WORKSPACE_PATH}?kind=team`

export interface WorkspaceSwitcherProps {
  // Fired after the active workspace actually changed server-side. Every workspace
  // read (projects above all) is scoped to it, so the caller MUST refetch — hence
  // required rather than optional.
  onSwitched: (workspace: Workspace) => void
  // A server's own Create/Join (the team page and the browser). A sentence they resolve to is
  // shown as the menu's error.
  onCreateWorkspace: () => Promise<string> | void
  onJoinWorkspace: () => Promise<string> | void
  /** The menu alone, under a team page's button at `at`, drawn by the shell over that page
   *  (MenuPage). `onDone`: closed, with this computer's page to put in front if one was chosen. */
  over?: MenuOver
}
export interface MenuOver {
  at: { x: number; y: number; w: number; h: number } | null
  onDone: (path?: string) => void
}

/**
 * Workspace context in the global header — the sibling of NavProjectSwitcher, and the level
 * above it: a project lives inside exactly one workspace.
 *
 * The trigger says whether the workspace in front is Local or Cloud. On the desktop's own page the
 * rows are grouped the same way (this computer's, then the server's) and every row is one radio set. Invitations are listed but NOT switchable: selecting one
 * opens a confirm (or, for a team, that server's page) instead of activating it.
 */
export default function WorkspaceSwitcher({ onSwitched, onCreateWorkspace, onJoinWorkspace, over }: WorkspaceSwitcherProps) {
  const navigate = useNavigate()
  const place = switcherPlace()
  const desktop = place === 'desktop'
  const [params, setParams] = useSearchParams()
  const asked = place === 'teamPage' ? Number(params.get(INVITATION)) : 0
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null)
  const [email, setEmail] = useState<string>('')
  const [meId, setMeId] = useState<number | null>(null)
  const [invite, setInvite] = useState<Workspace | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const team = useTeamList()

  // Re-read after every mutation instead of patching the row we changed: activate and
  // accept both move `is_active` on OTHER rows too, which a local patch would miss.
  const load = () => devtoolsService.listWorkspaces().then(setWorkspaces)

  useEffect(() => {
    let cancelled = false
    // Read again in place when a workspace is renamed here or the team page went away.
    const read = () => devtoolsService.listWorkspaces()
      .then((list) => { if (!cancelled) setWorkspaces(list) })
      .catch(() => { if (!cancelled) setWorkspaces(w => w ?? []) }) // the header degrades to "No workspace"
    read()
    window.addEventListener(WORKSPACES_CHANGED, read)
    const off = window.varic?.onCloudChanged?.(read)
    // The footer needs the address and self-decline needs the id. This computer has no account.
    if (!desktop) {
      devtoolsService.me()
        .then((user) => {
          if (cancelled) return
          setMeId(user.id)
          setEmail(user.email || user.username)
        })
        .catch(() => {}) // silent: the footer is context, not function
    }
    return () => { cancelled = true; window.removeEventListener(WORKSPACES_CHANGED, read); off?.() }
  }, [desktop])

  // Answer the invitation this page was opened for, then forget it. Read afresh: the page may have
  // been open since before it was sent.
  useEffect(() => {
    if (!asked) return
    let cancelled = false
    devtoolsService.listWorkspaces().then((list) => {
      if (cancelled) return
      setWorkspaces(list)
      setInvite(list.find(w => w.id === asked && w.status === 'invited') ?? null)
      setParams(p => { p.delete(INVITATION); return p }, { replace: true })
    }).catch(() => {}) // kept in the address: a reload asks again
    return () => { cancelled = true }
  }, [asked, setParams])

  if (workspaces === null) return null

  const joined = workspaces.filter(w => w.status === 'active')
  const invitations = desktop ? [] : workspaces.filter(w => w.status === 'invited')
  // The server marks the one a write lands in when the session has picked none.
  const current = pickActiveWorkspace(workspaces)
  const kind = kindHere()
  const name = current?.name ?? 'No workspace'
  const label = `${name}, ${KIND_WORD[kind]}. Switch workspace`
  const run = (go: () => Promise<string> | void) => () => {
    setError(null)
    void Promise.resolve(go()).then(e => { if (e) setError(e) })
  }
  const shell = window.varic
  const openTeam = (w: TeamWorkspace) => {
    setError(null)
    const opened = w.invited ? openTeamPage(`/devtools?${INVITATION}=${w.id}`)
      : shell?.openTeamWorkspace?.(w.id).then(res => (res.ok ? '' : res.error ?? ''), () => 'error')
    void opened?.then(e => { if (e) setError(`Couldn’t open ${w.name}. ${e === 'error' ? '' : e}`.trim()) })
  }
  const signedIn = team.list?.state === 'in'
  // This computer's page at `path`: here, or (over a team page) put in front of it.
  const goLocal = (path: string) => (over ? over.onDone(path) : navigate(path))

  const switchTo = (workspace: Workspace) => {
    if (workspace.id === current?.id) return over?.onDone('/this-computer')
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
        // The delete route is admin-gated on the CALLER, and an invitee is not an admin of the
        // workspace that invited them — so this 403s until the backend lets a subject remove
        // their own non-active row.
        setError(statusOf(err) === 403
          ? 'Declining isn’t available yet — ask a workspace admin to withdraw the invitation.'
          : extractError(err))
      })
      .finally(() => setBusy(false))
  }

  const rowOf = (workspace: Workspace) => {
    const checked = !over && workspace.id === current?.id
    return (
      <Menu.Item key={workspace.id} value={`ws-${workspace.id}`} fontWeight={checked ? 600 : 400}
        // One of a set, the current one checked: the ✓ is drawn for the eye only.
        role="menuitemradio" aria-checked={checked} onSelect={() => switchTo(workspace)}>
        <Flex as="span" align="center" gap="8px" flex="1" minW="0">
          <WorkspaceMark name={workspace.name} slug={workspace.slug} />
          <Box as="span" flex="1" minW="0" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
            {workspace.name}
          </Box>
          {checked && <Check size={12} color={colors.accent} aria-hidden />}
        </Flex>
      </Menu.Item>
    )
  }

  // The shell takes this address and draws the menu under the button; it is never loaded.
  const askMenu = (e: MouseEvent<HTMLElement>) => {
    const { x, y, width: w, height: h } = e.currentTarget.getBoundingClientRect()
    window.location.assign(`/workspace-menu?x=${x}&y=${y}&w=${w}&h=${h}`)
  }
  const trigger = (
    <Button variant="plain" onClick={place === 'teamPage' ? askMenu : undefined}
      aria-haspopup={place === 'teamPage' ? 'menu' : undefined} title={label} aria-label={label} font="body" fontSize="13px" fontWeight={600} px="10px" py="5px"
      borderRadius="6px" display="inline-flex" alignItems="center" gap="6px" color="fg.default" _hover={{ bg: 'bg.subtle' }}>
      {current && <WorkspaceMark name={current.name} slug={current.slug} />}
      <Text as="span" font="inherit" maxW="220px" truncate>{name}</Text>
      <KindBadge kind={kind} />
      {/* lucide takes a CSS colour, not a Chakra token — same as NavProjectSwitcher. */}
      <ChevronDown size={12} color={colors.muted} />
    </Button>
  )
  const at = over?.at
  const spot = <Box as="span" aria-hidden="true" position="fixed" left={`${at?.x ?? 0}px`} top={`${at?.y ?? 0}px`} w={`${at?.w ?? 0}px`} h={`${at?.h ?? 0}px`} />

  return (
    <>
      {place === 'teamPage' ? trigger : (
      <Menu {...(over ? { open: !!at, onOpenChange: ({ open }: { open: boolean }) => { if (!open) over.onDone() } } : {})}>
        <Menu.Trigger asChild>{over ? spot : trigger}</Menu.Trigger>

        <Menu.Content minW="264px">
          {error && (
            <Box px="10px" py="7px">
              <Text role="alert" textStyle="caption" color="danger.solid">{error}</Text>
            </Box>
          )}


          {joined.length > 0 && (
            <Box role="group" aria-label={placeText(kind, window.location.host)}>
              <Menu.Label><Place kind={kind} host={window.location.host} /></Menu.Label>
              {joined.map(rowOf)}
            </Box>
          )}

          {desktop && (
            <TeamGroup list={team.list} inFront={!!over} onOpen={openTeam} onRetry={team.reload} onSetUp={() => goLocal(NEW_CLOUD_WORKSPACE_PATH)}
              onSignIn={run(() => openTeamPage('/devtools'))} />
          )}

          {invitations.length > 0 && (
            <>
              <Menu.Separator />
              <Menu.Label>Invitations</Menu.Label>
              {invitations.map((workspace) => (
                <Menu.Item key={workspace.id} value={`invite-${workspace.id}`} onSelect={() => { setError(null); setInvite(workspace) }}>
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

          <Menu.Separator />
          {desktop ? (
            <>
              <Menu.Item value="new-workspace" onSelect={() => goLocal(over ? NEW_WORKSPACE_FROM_CLOUD_PATH : NEW_WORKSPACE_PATH)}>New workspace…</Menu.Item>
              {signedIn && (
                <Menu.Item value="join-team" onSelect={run(() => openTeamPage('/onboarding?mode=add&step=join'))}>Join a team…</Menu.Item>
              )}
            </>
          ) : (
            <>
              <Menu.Item value="create-workspace" onSelect={run(onCreateWorkspace)}>Create a workspace</Menu.Item>
              <Menu.Item value="join-workspace" onSelect={run(onJoinWorkspace)}>Join a workspace</Menu.Item>
            </>
          )}

          {desktop && signedIn && (
            <ServerBlock list={team.list!} onSwitch={() => void shell?.chooseServer?.()}
              onSignOut={() => void shell?.cloudSignOut().then(team.reload)} />
          )}

          {!desktop && email && (
            <>
              <Menu.Separator />
              {/* Not a Menu.Item: it is context, and a focusable row that does nothing
                  is a dead end for keyboard users. */}
              <Box px="10px" py="6px">
                <Text textStyle="caption" color="fg.muted" overflow="hidden" textOverflow="ellipsis" whiteSpace="nowrap">
                  Signed in as {email}
                </Text>
              </Box>
            </>
          )}
        </Menu.Content>
      </Menu>
      )}

      <Modal open={invite !== null} onOpenChange={(open) => { if (!open) setInvite(null) }} size="sm" aria-label="Workspace invitation">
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
          <Button variant="outline" disabled={busy || meId === null} onClick={() => invite && declineInvite(invite)}>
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
