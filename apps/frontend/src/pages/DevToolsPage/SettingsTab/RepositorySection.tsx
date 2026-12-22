// Settings › Repository: the one choice a project owns about its code host. The connection
// itself is edited only in Integrations; picking or changing runs the push check for that repo.
import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Menu, MenuContent, MenuItem, MenuTrigger, Text, VendorMark } from '@varic/ui'
import { MoreHorizontal } from '@varic/ui/icons'
import { RepoPicker } from '../../../components/RepoPicker'
import { useCodeHost } from '../../../hooks/useCodeHost'
import { useGitHubRoundTrip } from '../../../hooks/useGitHubRoundTrip'
import { codeHostService } from '../../../services/codeHostService'
import type { ProjectRepository } from '../../../services/codeHostTypes'
import { extractError } from '../../../utils/apiError'
import { REPO_COPY, fromFooter, repoRowState, repoSentence } from './repoSection'

const TONE = { muted: 'fg.muted', ok: 'success.solid', bad: 'danger.solid' } as const

export function RepositorySection({ projectId, projectName, workspaceId, isLocal }: {
  projectId: number
  projectName: string
  workspaceId: number | null
  isLocal: boolean
}) {
  const navigate = useNavigate()
  const gh = useCodeHost('github', workspaceId ?? undefined)
  const [repo, setRepo] = useState<ProjectRepository | null>(null)
  const [checking, setChecking] = useState(false)
  const [changing, setChanging] = useState(false)
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())

  const settle = useCallback((p: Promise<ProjectRepository>, fallback: string) => {
    setChecking(true); setError('')
    return p.then(r => { setRepo(r); setNow(Date.now()); return true })
      .catch(e => { setError(extractError(e, fallback)); return false })
      .finally(() => setChecking(false))
  }, [])
  useEffect(() => { void settle(codeHostService.repository(projectId), 'Couldn’t read this project’s repository.') }, [projectId, settle])

  const trip = useGitHubRoundTrip(workspaceId ?? undefined, h => {
    gh.set(h)
    void settle(codeHostService.checkRepository(projectId), 'Couldn’t check the repository. Try again.')
  })
  const toIntegrations = () => navigate(`/devtools?project_id=${projectId}&tab=integrations&section=github`)
  const save = () => {
    void settle(codeHostService.setRepository(projectId, 'github', draft), 'Couldn’t change the repository. Try again.')
      .then(ok => { if (ok) { setChanging(false); void gh.reload() } })
  }
  const toggle = () => { setDraft(repo?.full_name ?? ''); setError(''); setChanging(c => !c) }

  const host = gh.host
  const state = repoRowState(repo, host, checking || trip.phase === 'waiting')
  const canManage = !!host?.can_manage
  const line = repoSentence(state, repo, isLocal, canManage, now)
  const title = repo?.full_name || (state === 'unconnected' ? 'Repository' : REPO_COPY.none)

  const action = state === 'gone' ? <Button size="sm" onClick={toIntegrations}>{REPO_COPY.fix}</Button>
    : state === 'unconnected' ? (canManage && host?.app_available
      ? <Button size="sm" onClick={trip.connect}>Connect GitHub</Button>
      : canManage ? <Button size="sm" onClick={toIntegrations}>Use a token</Button> : null)
    : state === 'off' ? <Button variant="outline" size="sm" onClick={toIntegrations}>Open Integrations</Button>
    : state === 'loading' ? null
    : <Button variant="outline" size="sm" disabled={checking} onClick={toggle}>{repo?.full_name ? 'Change' : 'Choose'}</Button>

  return (
    <Box maxW="640px">
      <Text textStyle="bodySmall" color="fg.muted" mb="12px">Where Varic works on this project.</Text>
      <Box border="1px solid" borderColor="border.default" borderRadius="10px" px="16px" py="12px">
        <Flex role="group" aria-label="Repository" align="center" gap="12px" minH="32px">
          <VendorMark id="github" tone={state === 'gone' ? 'muted' : 'brand'} />
          <Box flex="1" minW="0">
            <Text textStyle="h4" fontFamily={repo?.full_name ? 'mono' : undefined} truncate>{title}</Text>
            <Text role="status" aria-live="polite" textStyle="caption" color={TONE[line.tone]} mt="2px">{trip.detail || line.text}</Text>
          </Box>
          <Flex align="center" gap="8px" flexShrink={0}>
            {action}
            {repo?.full_name && host?.connected && host.enabled !== false && (
              <Menu>
                <MenuTrigger asChild>
                  <Button variant="ghost" size="sm" px="8px" color="fg.muted" aria-label="Repository actions">
                    <MoreHorizontal size={14} />
                  </Button>
                </MenuTrigger>
                <MenuContent>
                  <MenuItem value="check" onClick={() => void settle(codeHostService.checkRepository(projectId), 'Couldn’t check the repository. Try again.')}>Check now</MenuItem>
                  {repo.web_url && <MenuItem value="open" onClick={() => window.open(repo.web_url, '_blank', 'noopener')}>Open on GitHub</MenuItem>}
                </MenuContent>
              </Menu>
            )}
          </Flex>
        </Flex>
        {changing && host?.connected && (
          <Box mt="12px">
            <RepoPicker host="github" repos={host.repos} value={draft} onChange={setDraft}
              self={projectName} disabled={checking} />
            {repo?.full_name && draft !== repo.full_name && (
              <Text textStyle="caption" color="fg.muted" mt="8px">{REPO_COPY.resets}</Text>
            )}
            <Flex gap="8px" mt="8px">
              <Button size="sm" loading={checking} disabled={checking || !draft || draft === repo?.full_name} onClick={save}>
                Use this repository
              </Button>
              <Button variant="ghost" size="sm" disabled={checking} onClick={() => setChanging(false)}>Cancel</Button>
            </Flex>
          </Box>
        )}
        {(error || trip.error || gh.error) && (
          <Text role="alert" textStyle="caption" color="danger.solid" mt="8px">{error || trip.error || gh.error}</Text>
        )}
      </Box>
      {host?.connected && (
        <Text textStyle="caption" color="fg.muted" mt="8px">
          {fromFooter(host)}
          <Button variant="link" size="sm" h="auto" p="0" verticalAlign="baseline" onClick={toIntegrations}>Integrations</Button>.
        </Text>
      )}
    </Box>
  )
}
