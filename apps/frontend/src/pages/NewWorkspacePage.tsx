// New workspace (desktop): Local or Cloud is chosen here, once. Local is made on this computer's
// backend; Cloud goes on to the Varic server's sign-up, sign-in or create step, name in hand.
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, ChoiceCards, Field, Flex, Input, Span, Text } from '@varic/ui'
import { ChevronLeft, Cloud, Laptop } from '@varic/ui/icons'
import PageShellSimple from '../design-system/components/PageShellSimple'
import { devtoolsService } from '../services/devtoolsService'
import { extractError } from '../utils/apiError'
import { isAppBackendHost } from '../utils/runnerStatus'
import { createWorkspacePath, loginHref, workspaceNameFrom } from '../utils/signupHref'
import { WORKSPACES_CHANGED } from '../utils/activeWorkspace'
import { openTeam } from '../components/WorkspaceSwitcher/teamOpen'
import { useTeamList } from '../components/WorkspaceSwitcher/teamGroup'
import type { TeamList } from '../components/WorkspaceSwitcher/teamGroup'

type Kind = 'personal' | 'team'

// A card is a button, so its rows are spans.
const facts = (rows: [string, string][]): ReactNode => (
  <Span display="grid" gridTemplateColumns="56px 1fr" gap="4px 8px" mt="6px">
    {rows.map(([k, v]) => [<Span key={k}>{k}</Span>, <Span key={`${k}-v`} color="fg.default">{v}</Span>])}
  </Span>
)
const title = (icon: ReactNode, word: string, where: string) => (
  <>{icon}<Span>{word}<Span fontWeight={400} color="fg.muted">, {where}</Span></Span></>
)
const CARDS = [
  { value: 'personal', title: title(<Laptop size={16} aria-hidden />, 'Local', 'on this computer'), description: facts([
    ['Who', 'Just you'], ['Code', 'A folder on this computer'],
    ['AI', 'Your own key or plan'], ['Account', 'None needed'],
  ]) },
  { value: 'team', title: title(<Cloud size={16} aria-hidden />, 'Cloud', 'on a Varic server'), description: facts([
    ['Who', 'You and your team'], ['Code', 'GitHub repos'],
    ['AI', 'One key the team shares'], ['Account', 'Your email'],
  ]) },
]

/** Where Continue goes on the server: sign-up the first time here, sign-in after that, and the
 *  create step for someone signed in (or who was, when the server does not answer). */
export function cloudPathFor(team: TeamList, name: string): string {
  if (team.state === 'in' || (team.state === 'unreachable' && team.ever)) return createWorkspacePath(name)
  return team.ever ? loginHref({ workspace: name }) : `/signup?workspace=${encodeURIComponent(name)}`
}

/** A server's own page has no kind to choose: its create step. */
export default function NewWorkspacePage() {
  return isAppBackendHost() ? <NewWorkspace /> : <Navigate to={createWorkspacePath()} replace />
}

function NewWorkspace() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const askedCloud = params.get('kind') === 'team'
  const [kind, setKind] = useState<Kind | ''>(askedCloud ? 'team' : '')
  const [name, setName] = useState(() => workspaceNameFrom(params.get('name')))
  const [tried, setTried] = useState(false)
  const [busy, setBusy] = useState<'' | 'go' | 'signin' | 'server'>('')
  const [error, setError] = useState('')
  const team = useTeamList().list
  const asking = !team && !!window.varic?.teamWorkspaces
  const server = team && team.state !== 'none' && team.host ? team : null
  const cloud = kind === 'team'
  const signedIn = server?.state === 'in'
  const trimmed = name.trim()
  // With no server there is nothing to continue to: the one button picks it.
  const choosing = cloud && !asking && !server

  // Opened from a cloud workspace's menu: back to that workspace. Loaded afresh here (a server
  // was changed), there is no page before this one.
  const leave = () => {
    if (params.get('from') !== 'cloud') {
      return window.history.state?.idx > 0 ? navigate(-1) : navigate('/devtools', { replace: true })
    }
    void openTeam('/devtools').then(e => { if (e) setError(e) })
  }

  const createLocal = async () => {
    setBusy('go'); setError('')
    try {
      const ws = await devtoolsService.createWorkspace(trimmed)
      window.varic?.workspaceCreated?.()?.catch(() => {})
      await devtoolsService.activateWorkspace(ws.id)
      window.dispatchEvent(new Event(WORKSPACES_CHANGED))
      navigate('/devtools', { replace: true })
    } catch (e) {
      setError(extractError(e, 'Couldn’t create that workspace. Try again.'))
      setBusy('')
    }
  }
  const go = async (what: 'go' | 'signin' | 'server', open: () => Promise<string | void>) => {
    setBusy(what); setError('')
    const e = await open()
    setBusy('')
    if (e) setError(e)
  }
  const chooseServer = () => go('server', async () => {
    const res = await window.varic?.chooseServer?.({ workspaceName: trimmed })
    return res && !res.ok ? res.error ?? '' : ''
  })
  const submit = () => {
    if (busy) return
    if (choosing) { void chooseServer(); return }
    setTried(true)
    if (!trimmed) return
    if (!cloud) void createLocal()
    else if (server) void go('go', () => openTeam(cloudPathFor(server, trimmed)))
  }
  const action = !cloud ? 'Create workspace' : choosing ? 'Choose a server…'
    : server && !signedIn && server.ever && server.state !== 'unreachable' ? 'Continue to sign in' : 'Continue'

  return (
    <PageShellSimple>
      <Box flex="1" minHeight="0" overflowY="auto">
      <Box as="main" maxW="620px" w="100%" mx="auto" px="24px" py="40px">
        <Button variant="plain" size="sm" fontSize="13px" px="0" h="auto" mb="14px" color="fg.muted" _hover={{ color: 'fg.default' }}
          onClick={leave} disabled={!!busy}><ChevronLeft size={16} aria-hidden />Back</Button>
        <Text as="h1" textStyle="h2">New workspace</Text>
        <Text textStyle="bodySmall" color="fg.muted" mt="4px" mb="20px">
          Where should it run? A workspace stays where it starts. You can have both.
        </Text>
        <ChoiceCards aria-label="Where should it run?" gap="12px" value={kind} disabled={!!busy} items={CARDS}
          gridTemplateColumns={{ base: '1fr', sm: 'repeat(2, minmax(0, 1fr))' }}
          onChange={v => { setKind(v as Kind); setError('') }} />

        <Box aria-live="polite">
          {cloud && (asking || (server && !signedIn)) && (
            <Flex mt="20px" px="14px" py="12px" gap="10px 16px" wrap="wrap" align="center" justify="space-between"
              border="1px solid" borderColor="border.default" borderRadius="10px">
              <Text textStyle="bodySmall">Already have an account, or joining a team?</Text>
              <Button variant="outline" disabled={asking || !!busy} loading={busy === 'signin'} loadingText="Opening…"
                onClick={() => void go('signin', () => openTeam(loginHref({ next: '/onboarding' })))}>Sign in</Button>
            </Flex>
          )}
          {kind && (
            <Box as="form" mt="20px" onSubmit={e => { e.preventDefault(); submit() }}>
              {cloud && (asking || (server && !signedIn)) && (
                <Text as="h2" textStyle="bodySmall" fontWeight={600} mb="12px">Or start a new workspace</Text>
              )}
              <Field label="Workspace name" invalid={tried && !trimmed} errorText="Give your workspace a name.">
                {/* Enter with no name: the disabled button swallows the form's own submit. */}
                <Input value={name} maxLength={120} disabled={!!busy} autoFocus={askedCloud}
                  placeholder={cloud ? 'Acme' : 'My side projects'} onChange={e => setName(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter' && !trimmed) setTried(true) }} />
              </Field>
              {server?.state === 'unreachable' && cloud && (
                <Text textStyle="bodySmall" color="fg.muted" mt="12px" role="status">
                  Couldn’t reach {server.host}. Check your connection{server.locked ? '.' : ', or use another server.'}
                </Text>
              )}
              {choosing && team?.locked && (
                <Text textStyle="bodySmall" color="fg.muted" mt="12px" role="status">
                  Your company sets the server for this app, and that address doesn’t work. Ask them to fix it.
                </Text>
              )}
              <Flex gap="8px" mt="16px" wrap="wrap">
                <Button type="submit" loading={busy === 'go' || (choosing && busy === 'server')}
                  loadingText={cloud ? 'Opening…' : 'Creating…'} disabled={!!busy || (choosing ? !!team?.locked : asking || !trimmed)}>{action}</Button>
                <Button type="button" variant="ghost" onClick={leave} disabled={!!busy}>Cancel</Button>
              </Flex>
              {cloud && server && (
                <Box mt="14px">
                  {signedIn ? server.email && <Text textStyle="caption" color="fg.muted">Signed in as {server.email}</Text>
                    : !server.ever && <Text textStyle="caption" color="fg.muted">Next: create your account with your email.</Text>}
                  <Text textStyle="caption" color="fg.muted" mt="4px">
                    Server: {server.host}
                    {!server.locked && <> · <Button type="button" variant="link" fontSize="inherit" h="auto" minH="0" p="0" verticalAlign="baseline" textDecoration="underline"
                      onClick={() => void chooseServer()} disabled={!!busy}>Use your own server</Button></>}
                  </Text>
                </Box>
              )}
            </Box>
          )}
        </Box>

        {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="12px">{error}</Text>}
      </Box>
      </Box>
    </PageShellSimple>
  )
}
