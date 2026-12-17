import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Flex, Button, Link, Logo, Tooltip } from '@varic/ui'
import { useColorMode } from '@varic/ui/color-mode'
import { colors } from '..'
import { devtoolsService } from '../../services'
import { FEEDBACK_SLOT_ID } from '../../FeedbackWidget'
import { clearCloudSessionBreadcrumb, useCloudSessionControls } from '../../auth/CloudSessionContext'
import { useDebugDrawer } from './DebugDrawerContext'
import NavProjectSwitcher from './NavProjectSwitcher'
import WorkspaceSwitcher from './WorkspaceSwitcher'
// Lives under its own tab, not in this tree: it is a shrinking shim nothing new may be
// added to (CODEBASE_RULEBOOK, Components/UI). It is only MOUNTED here, in the ambient-
// chip slot.
import { RunRepoControl } from '../../pages/DevToolsPage/HowToRunTab/RunRepoControl'
import { UpdateBanner } from './UpdateBanner'
import { useUpdateApp } from '../../hooks/useUpdateApp'
import { WorkersBehindBanner } from '../../components/WorkersBehindBanner'
import { AppBehindBanner } from '../../components/AppBehindBanner'
import { ServerChip } from '../../components/ServerChip'
import { isCloudWindowHost, isFixedUserHost } from '../../utils/runnerStatus'
import { addWorkspaceTarget, logoutLane } from '../../utils/cloudAccount'
import { hasCloudAccount } from '../../auth/useCloudAccount'
import { openTeam } from '../../pages/DevToolsPage/WorkspaceSettings/teamOpen'
import { extensionInstallUrl } from '../../utils/webDistribution'
import { Sun, Moon, Bug, Puzzle } from '@varic/ui/icons'

// Desktop app: a Download button inside the installed shell is wrong. Gate it
// to the web app by checking for the Electron preload bridge.
const isDesktop = typeof window !== 'undefined' && !!window.varic

function updateLabel(u: { version: string; ready?: boolean }): string {
  return u.ready && window.varic?.installShellUpdate
    ? `Update to v${u.version} — installs it and restarts Varic`
    : `Update to v${u.version} — opens the download page`
}

export default function Nav() {
  const { colorMode, toggleColorMode } = useColorMode()
  const navigate = useNavigate()
  const { markConnected } = useCloudSessionControls()
  const { open: debugOpen, toggle: toggleDebug } = useDebugDrawer()
  // The cloud window has no local services to tail; the button stays so its absence
  // isn't a mystery, and the tooltip says why.
  const logUnavailable = !isDesktop && isCloudWindowHost()
  const [update, setUpdate] = useState<{ version: string; ready?: boolean } | null>(null)
  const { busy: installing, press: pressUpdate } = useUpdateApp()
  // Same-session UI OTA: a staged bundle → the Reload banner. Pull-on-mount covers
  // detection before React loaded; the subscription covers detection after. "Later"
  // dismisses for this session (the staged bundle still applies on next relaunch).
  const [uiUpdate, setUiUpdate] = useState<{ version: string } | null>(null)

  // Project context: a DevTools project view carries ?project_id=<n> (see
  // DevToolsPage). When present, the header shows the project switcher + mode chip.
  const [searchParams] = useSearchParams()
  const rawProjectId = searchParams.get('project_id')
  const projectId: number | null = rawProjectId ? parseInt(rawProjectId, 10) : null

  // The switcher only offers these when there is a target.
  const addWorkspace = (step: 'create' | 'join') => {
    const target = addWorkspaceTarget(step, { shell: hasCloudAccount(), fixedUser: isFixedUserHost() })
    if (target?.cloud) return openTeam(target.path)
    if (target) navigate(target.path)
  }

  // Desktop-only: ask the shell whether a newer signed version is available (pull on mount,
  // in case it was detected before React loaded) and subscribe to the push. The Update button
  // below mirrors the web-only Download button.
  useEffect(() => {
    if (!isDesktop) return
    window.varic?.getShellUpdate?.()
      .then((u) => { if (u?.version) setUpdate({ version: u.version, ready: u.ready }) })
      .catch(() => {})
    const off = window.varic?.onShellUpdate?.((info) => { if (info?.version) setUpdate(info) })
    // A shell older than this page hands back no unsubscribe (the page updates on its own).
    return typeof off === 'function' ? off : undefined
  }, [])

  // Same-session UI OTA — mirror the shell-update pull+subscribe, unsubscribe included:
  // this header mounts per page, and a listener left behind is one more per visit. Only surface
  // the banner when the staged version differs from the bundle we're RUNNING (injected
  // as window.__VARIC_UI_VERSION__): after a Reload they match, so it stays hidden —
  // and a no-op "already running the staged bundle" never shows a banner at all.
  useEffect(() => {
    if (!isDesktop) return
    const applyStaged = (info?: { version: string } | null) => {
      if (info?.version && info.version !== window.__VARIC_UI_VERSION__) setUiUpdate(info)
    }
    window.varic?.getUiUpdate?.().then(applyStaged).catch(() => {})
    const off = window.varic?.onUiUpdate?.(applyStaged)
    return off
  }, [])

  // Deliberate sign-out: invalidate the gate (SPA nav keeps the module loaded, so a
  // stale `true` would let the user walk back into a guarded route) and drop the
  // breadcrumb — "you signed out" is not "your session ended".
  // In the desktop app the account is the Varic server's and the shell holds it: Log out is
  // the shell's, and it puts the sign-in page back over the whole window. (The app's own
  // local session is not the user's to end.)
  const lane = logoutLane({ shell: !!window.varic?.cloudSignOut, fixedUser: isFixedUserHost() })
  const handleLogout = () => {
    if (lane === 'shell') return void window.varic?.cloudSignOut()
    const done = () => {
      // Inside the desktop app's window: a REAL navigation to the sign-in page, which the
      // shell reads as "signed out" — it takes the app away until someone signs in again.
      if (isCloudWindowHost()) {
        clearCloudSessionBreadcrumb() // a sign-out is not "your session ended"
        window.location.assign('/login')
        return
      }
      markConnected(false)
      navigate('/login')
    }
    devtoolsService.logout().then(done).catch(done)
  }

  return (
    <>
    {uiUpdate && (
      <UpdateBanner variant="reload" onDismiss={() => setUiUpdate(null)} />
    )}
    <Flex
      as="nav"
      // Shorter now that it holds only icons, and tinted rather than the same
      // white as the page beneath it — on desktop this strip IS the title bar, and
      // a title bar you cannot see is one you never think to grab. 46px still
      // clears the macOS traffic lights, which sit at a fixed offset.
      h="40px" align="center" justify="space-between" px="28px"
      bg={colors.sectionBg} borderBottom={`1px solid ${colors.border}`}
    >
      {/* Left — Logo (color-mode-aware; fits light + dark) + the workspace, and inside a
          project "workspace / project" with the project's plane badge */}
      {/* minW=0 lets this side give way; the right-hand icons never do. Inside a project it
          also carries the project switcher and run chip, and without this a long name pushed
          the log toggle and everything after it off the bar. */}
      <Flex align="center" gap="10px" minW="0" flex="1">
        <Button
          variant="plain"
          onClick={() => navigate('/devtools')}
          title="Workspace home"
          aria-label="Workspace home"
          display="flex"
          alignItems="center"
        >
          <Logo height={28} />
        </Button>
        {/* Workspace sits ABOVE project in the hierarchy — a project lives inside
            exactly one workspace — so it reads left of the project switcher and is
            present on every signed-in route, not just project ones. Switching
            reloads rather than patching state: the whole page is scoped to the
            active workspace, and a partial refetch would leave stale rows behind. */}
        <WorkspaceSwitcher
          onSwitched={() => { window.location.href = '/devtools' }}
          onCreateWorkspace={() => addWorkspace('create')}
          onJoinWorkspace={() => addWorkspace('join')}
        />
        {projectId !== null && !Number.isNaN(projectId) && (
          <>
            {/* "workspace / project": the project lives inside the workspace beside it. */}
            <Box as="span" aria-hidden="true" color={colors.muted} fontSize="15px">/</Box>
            <NavProjectSwitcher projectId={projectId} />
            {/* THE entry point to "How to run this project" — it moved here off the icon
                rail, so this is not merely an ambient signal any more. */}
            <RunRepoControl projectId={projectId} />
          </>
        )}
      </Flex>


      {/* Right — Workspace settings + Theme + Update/Download + Logout */}
      <Flex align="center" gap="12px" flexShrink={0} ml="12px">
        {/* People, NOT a gear. The gear already means PROJECT settings in the project
            icon rail (DevToolsPage), and two gears pointing at different scopes is
            exactly the confusion worth spending a different icon to avoid. */}
        {/* Which Varic server this app talks to, first in the group (components/ServerChip). */}
        {(isDesktop || isCloudWindowHost()) && <ServerChip />}
        {(isDesktop || isCloudWindowHost()) && (
          <Tooltip
            label={
              logUnavailable
                ? "The live log shows services on this computer. This project runs in the cloud, so there's nothing here to show."
                : 'Toggle the live service log'
            }
          >
            <Button
              variant="plain"
              // aria-disabled, never native disabled: a disabled button takes no focus
              // and fires no hover, so the tooltip saying WHY would never show.
              aria-disabled={logUnavailable || undefined}
              onClick={logUnavailable ? undefined : toggleDebug}
              aria-pressed={logUnavailable ? undefined : debugOpen}
              // The word was the last text button in a header of icons. Same metrics
              // as Logout/theme/settings beside it — only the pressed state differs,
              // because this one is a toggle and they are actions.
              aria-label={
                logUnavailable ? 'Live service log (not available for cloud projects)' : 'Toggle the live service log'
              }
              px="8px"
              py="4px"
              borderRadius="6px"
              display="flex"
              alignItems="center"
              color={debugOpen && !logUnavailable ? colors.text : colors.muted}
              bg={debugOpen && !logUnavailable ? colors.sectionBg : 'transparent'}
              opacity={logUnavailable ? 0.45 : undefined}
              cursor={logUnavailable ? 'not-allowed' : undefined}
              _hover={logUnavailable ? {} : { color: colors.text, bg: colors.sectionBg }}
            >
              <Bug size={15} />
            </Button>
          </Tooltip>
        )}
        {/* Feedback lives HERE now, beside the log toggle rather than as a floating puck
            over the app. Only the SLOT is here: FeedbackWidget
            portals its trigger in and keeps the panel, the submission, the voice dictation
            and the log-bundle attach on its own side. Rendering the button here instead
            would drag all of that into the nav. */}
        <Box id={FEEDBACK_SLOT_ID} display="flex" alignItems="center" />
        <Tooltip label={colorMode === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}>
          <Button
            aria-label={colorMode === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            variant="plain"
            onClick={toggleColorMode}
            fontSize="16px"
            px="8px"
            py="4px"
            borderRadius="6px"
            color={colors.muted}
          >
            {colorMode === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
          </Button>
        </Tooltip>
        {/* Gated the same way as the download link beside it, for a DIFFERENT reason worth
            writing down: a desktop user may well want the Chrome extension too — being in the
            shell says nothing about their browser. It is hidden there only because the shell
            lets no page open a window (apps/desktop/lib/mainlock.js): a target="_blank" link to
            the app's own origin opens nothing, and a dead link is worse than an absent one. If the extension ever
            needs to be reachable from the shell, route it through the `open-external` IPC
            (main.js) rather than un-gating this. */}
        {!isDesktop && (
          <Tooltip label="Get the Chrome extension">
            <Link
              href={extensionInstallUrl()}
              target="_blank"
              rel="noopener"
              aria-label="Get the Chrome extension"
              color={colors.muted}
              px="8px"
              py="4px"
              borderRadius="6px"
              display="flex"
              alignItems="center"
              textDecoration="none"
              _hover={{ color: colors.text, bg: colors.sectionBg, textDecoration: 'none' }}
            >
              <Puzzle size={14} />
            </Link>
          </Tooltip>
        )}
        {!isDesktop && (
          <Tooltip label="Download for macOS">
            <Link
              href="/desktop/"
              target="_blank"
              rel="noopener"
              aria-label="Download for macOS"
              color={colors.muted}
              px="8px"
              py="4px"
              borderRadius="6px"
              display="flex"
              alignItems="center"
              textDecoration="none"
              _hover={{ color: colors.text, bg: colors.sectionBg, textDecoration: 'none' }}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                <polyline points="7 10 12 15 17 10" />
                <line x1="12" y1="15" x2="12" y2="3" />
              </svg>
            </Link>
          </Tooltip>
        )}
        {isDesktop && update && (
          <Tooltip label={installing ? `Installing v${update.version}…` : updateLabel(update)}>
            <Button
              variant="plain"
              onClick={pressUpdate}
              disabled={installing}
              aria-label={`Update to v${update.version}`}
              px="8px"
              py="4px"
              borderRadius="6px"
              display="flex"
              alignItems="center"
              // Keeps the accent colour where the others are muted: an available
              // update is the one thing in this group worth noticing unprompted, and
              // dropping the label costs it some of that.
              color={colors.accent}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="23 4 23 10 17 10" />
                <polyline points="1 20 1 14 7 14" />
                <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
              </svg>
            </Button>
          </Tooltip>
        )}
        {/* Icon-only, like the theme and settings buttons it sits beside. The label
            was the odd one out in that group, and the icon plus its tooltip carry it. */}
        {lane && (
          <Tooltip label="Log out">
            <Button
              variant="plain"
              onClick={handleLogout}
              aria-label="Log out"
              px="8px"
              py="4px"
              borderRadius="6px"
              display="flex"
              alignItems="center"
              color={colors.muted}
              _hover={{ color: colors.text, bg: colors.sectionBg }}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
            </Button>
          </Tooltip>
        )}
      </Flex>
    </Flex>
    {isDesktop && <AppBehindBanner />}
    <WorkersBehindBanner />
    </>
  )
}
