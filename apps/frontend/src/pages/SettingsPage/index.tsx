import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Code, Flex, Heading, Text } from '@varic/ui'
import { ArrowLeft } from '@varic/ui/icons'
import PageShellSimple from '../../design-system/components/PageShellSimple'
import TeamsPane, { fetchRoster } from './TeamsPane'
import { extractError } from '../../utils/apiError'
import type { WorkspaceRoster } from './TeamsPane'
import { AccountPane } from './AccountPane'
import { hasCloudAccount, useCloudAccount } from '../../auth/useCloudAccount'
import { shownEmail } from '../../utils/cloudAccount'
import { WorkspacePane } from './WorkspacePane'
import { PaneSkeleton } from './PaneSkeleton'
import { devtoolsService } from '../../services'
import type { MeOut, Workspace } from '../../services/devtoolsService'
import { pickActiveWorkspace } from '../../utils/activeWorkspace'
import HostedTab from '../DevToolsPage/HostedTab'
import { hostedSettingsPath } from '../DevToolsPage/hostedTabs'

type Section = 'account' | 'teams' | 'workspace'
const SECTIONS: Section[] = ['account', 'teams', 'workspace']

/**
 * Settings — one left rail, one pane, deep-linkable by `?section=`.
 *
 * The chrome is lifted from DevToolsPage/SettingsTab rather than reinvented: 240px
 * rail, active row marked by a 3px accent border and an accent label, mono
 * value-subtitle underneath. Two settings screens that look like two different
 * products is worse than either of them individually.
 *
 * The section lives in the URL, not in state, so the browser's back button and a
 * pasted link both behave. The roster is loaded ONCE here and handed down; the panes
 * mutate and then call back here to refetch, which is what keeps the tab counts, the
 * requests card and the rail subtitle telling the same story.
 *
 * Not routed by this change — mount it wherever the settings route lands.
 */
/** In the desktop app the account and team settings are the hosted server's own page: the
 *  people in a workspace are the hosted workspace's, never this computer's own record. */
export default function SettingsPage() {
  const { search } = useLocation()
  return hasCloudAccount() ? <HostedTab path={hostedSettingsPath(search)} /> : <LocalSettingsPage />
}

function LocalSettingsPage() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const rawSection = searchParams.get('section')
  const section: Section = SECTIONS.includes(rawSection as Section)
    ? (rawSection as Section)
    : 'teams'

  const [me, setMe] = useState<MeOut | null>(null)
  // In the desktop app the address is the Varic server account's, not the app's local user's.
  const email = shownEmail(hasCloudAccount(), useCloudAccount(), me?.email ?? '')
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [roster, setRoster] = useState<WorkspaceRoster | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const workspace = pickActiveWorkspace(workspaces)

  const load = useCallback(() => {
    setError(null)
    return devtoolsService.listWorkspaces()
      .then((list) => {
        setWorkspaces(list)
        const target = pickActiveWorkspace(list)
        if (!target) { setRoster(null); return }
        return fetchRoster(target.id).then(setRoster)
      })
      .catch(err => setError(extractError(err)))
  }, [])

  const reload = useCallback(() => {
    setLoading(true)
    return load().finally(() => setLoading(false))
  }, [load])

  useEffect(() => { void reload() }, [reload])

  useEffect(() => {
    let cancelled = false
    devtoolsService.me()
      .then(me => { if (!cancelled) setMe(me) })
      // Silent: /me/ only labels the rail and identifies the viewer's own row. A 401
      // is already handled globally, and anything else must not blank the page.
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  const setSection = (next: Section) =>
    setSearchParams(p => {
      const n = new URLSearchParams(p)
      n.set('section', next)
      return n
    }, { replace: true })

  const workspaceLabel = roster?.name ?? workspace?.name ?? 'Workspace'
  const memberSubtitle = roster
    ? `${roster.member_count} member${roster.member_count === 1 ? '' : 's'}`
    : undefined

  const railRow = (id: Section, label: string, subtitle?: string) => {
    const active = id === section
    return (
      <Box
        key={id}
        // The chrome is SettingsTab's verbatim; the keyboard handling is not, because
        // that rail has none and a click-only div leaves the whole screen unreachable
        // without a mouse. None of this changes a pixel.
        role="button"
        tabIndex={0}
        aria-current={active || undefined}
        px="16px"
        py="12px"
        cursor="pointer"
        bg={active ? 'bg.hover' : 'transparent'}
        borderLeft={active ? '3px solid' : '3px solid transparent'}
        borderLeftColor={active ? 'accent.solid' : undefined}
        borderBottom="1px solid"
        borderBottomColor="border.subtle"
        onClick={() => setSection(id)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' && e.key !== ' ') return
          e.preventDefault()
          setSection(id)
        }}
        _hover={{ bg: 'bg.hover' }}
        _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '-2px' }}
      >
        <Text textStyle="bodySmall" fontWeight={600} color={active ? 'accent.solid' : 'fg.default'}>
          {label}
        </Text>
        {subtitle && (
          <Code
            textStyle="codeSmall"
            color="fg.muted"
            mt="2px"
            display="block"
            overflow="hidden"
            textOverflow="ellipsis"
            whiteSpace="nowrap"
          >
            {subtitle}
          </Code>
        )}
      </Box>
    )
  }

  const railGroup = (label: string) => (
    <Flex
      align="center"
      px="16px"
      py="10px"
      borderBottom="1px solid"
      borderColor="border.default"
      flexShrink={0}
    >
      <Text
        textStyle="label"
        color="fg.muted"
        overflow="hidden"
        textOverflow="ellipsis"
        whiteSpace="nowrap"
      >
        {label}
      </Text>
    </Flex>
  )

  const renderPane = () => {
    if (loading) return <PaneSkeleton />

    // A failed load and an empty workspace list are different facts and get different
    // screens — "we couldn't reach the server" is retryable, "you have no workspace"
    // is not, and showing one for the other sends people to the wrong remedy.
    if (error) {
      return (
        <Box>
          <Heading level={2} mb="8px">Settings</Heading>
          <Text role="alert" textStyle="bodySmall" color="danger.solid" mb="16px">{error}</Text>
          <Button variant="outline" onClick={() => { void reload() }}>Try again</Button>
        </Box>
      )
    }

    if (section === 'account') return <AccountPane me={me} email={email} workspaces={workspaces} />

    if (!workspace || !roster) {
      return (
        <Box>
          <Heading level={2} mb="8px">Settings</Heading>
          <Text textStyle="bodySmall" color="fg.muted">
            You aren't in a workspace yet, so there is nobody to manage and nothing to
            configure. Join or create one, then come back.
          </Text>
        </Box>
      )
    }

    if (section === 'workspace') {
      return (
        <WorkspacePane
          // Remount on a workspace switch so the name field re-seeds from the new row
          // instead of carrying the previous workspace's text over.
          key={workspace.id}
          workspace={workspace}
          roster={roster}
          onSaved={load}
        />
      )
    }

    return <TeamsPane roster={roster} meUserId={me?.id ?? null} onChanged={load} />
  }

  return (
    <PageShellSimple>
      <Flex flex="1" minH="0" overflow="hidden">
        <Box
          w="240px"
          flexShrink={0}
          borderRight="1px solid"
          borderColor="border.default"
          display="flex"
          flexDirection="column"
          overflow="hidden"
        >
          {/* Settings is a dead end otherwise: the rail replaces the page you came
              from, and the logo is the only other way out — discoverable once you
              already know it. An explicit exit costs one row. */}
          <Box px="16px" pt="14px" pb="6px">
            <Button
              variant="plain"
              onClick={() => navigate('/devtools')}
              textStyle="bodySmall"
              color="fg.muted"
              display="flex"
              alignItems="center"
              gap="6px"
              _hover={{ color: 'fg.default' }}
            >
              <ArrowLeft size={14} aria-hidden="true" />
              Back to workspace
            </Button>
          </Box>
          <Box as="nav" aria-label="Settings sections" overflowY="auto" flex="1">
            {railGroup('Your account')}
            {railRow('account', 'Account', email || undefined)}
            {railGroup(workspaceLabel)}
            {railRow('teams', 'Teams', memberSubtitle)}
            {railRow('workspace', 'Workspace', roster?.slug ?? workspace?.slug)}
          </Box>
        </Box>

        {/* Each pane owns its own heading — Teams needs an action button on the same
            line as its title, which a shared heading in the shell can't carry. */}
        <Box flex="1" overflowY="auto" px="28px" py="20px">
          {renderPane()}
        </Box>
      </Flex>
    </PageShellSimple>
  )
}
