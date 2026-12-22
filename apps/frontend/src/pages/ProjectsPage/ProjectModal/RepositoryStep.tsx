// The wizard's Repository step: pick from the workspace's GitHub, never paste a key. Not
// connected, an admin connects here and lands back on this step with the list filled.
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { Spinner } from '../../../design-system/components/Spinner'
import { RepoPicker } from '../../../components/RepoPicker'
import { useCodeHost } from '../../../hooks/useCodeHost'
import type { CodeHostState } from '../../../hooks/useCodeHost'
import { useGitHubRoundTrip } from '../../../hooks/useGitHubRoundTrip'
import type { GitHubRoundTrip } from '../../../hooks/useGitHubRoundTrip'
import { codeHostService } from '../../../services/codeHostService'
import type { CodeHost, RepoCheck } from '../../../services/codeHostTypes'
import { extractError } from '../../../utils/apiError'
import { COPY, INTEGRATIONS_GITHUB, checkLine, fromLine, repoReady, repoView } from './repoStep'

export interface RepoPick {
  gh: CodeHostState
  trip: GitHubRoundTrip
  pick: string
  choose: (fullName: string) => void
  check: RepoCheck | null
  running: boolean
  ready: boolean
  reset: () => void
}

/** The step's state, held by the wizard so a pick survives Back and Next. */
export function useRepoPick(enabled: boolean): RepoPick {
  const gh = useCodeHost('github', undefined, enabled)
  const [pick, setPick] = useState('')
  const [check, setCheck] = useState<RepoCheck | null>(null)
  const [running, setRunning] = useState(false)
  const asked = useRef('')

  const choose = useCallback((fullName: string) => {
    setPick(fullName)
    setRunning(true)
    asked.current = fullName
    codeHostService.checkRepo('github', fullName)
      .then(c => { if (asked.current === fullName) setCheck(c) })
      .catch(e => {
        // Only an unreachable GitHub (a 200 `unchecked`) may go on; any refused check blocks.
        const error = extractError(e, `Couldn’t check access to ${fullName}. Try again.`)
        if (asked.current === fullName) setCheck({ full_name: fullName, state: 'refused', error })
      })
      .finally(() => { if (asked.current === fullName) setRunning(false) })
  }, [])

  const landed = useCallback((h: CodeHost) => {
    gh.set(h)
    if (!asked.current && h.repos.length) choose(h.repos[0].full_name)
  }, [gh, choose])
  const trip = useGitHubRoundTrip(undefined, landed)

  const reset = useCallback(() => {
    asked.current = ''
    setPick(''); setCheck(null); setRunning(false)
  }, [])
  const { cancel } = trip
  useEffect(() => { if (!enabled) { reset(); cancel() } }, [enabled, reset, cancel])

  return { gh, trip, pick, choose, check, running, ready: repoReady(pick, check, running), reset }
}

const TONE = { muted: 'fg.muted', ok: 'success.solid', bad: 'danger.solid' } as const

function Empty({ children }: { children: ReactNode }) {
  return (
    <Flex direction="column" align="center" textAlign="center" gap="10px" border="1px solid"
      borderColor="border.default" borderRadius="10px" bg="bg.subtle" px="20px" py="24px">
      <VendorMark id="github" tone="brand" />
      {children}
    </Flex>
  )
}

export function RepositoryStep({ r, disabled }: { r: RepoPick; disabled: boolean }) {
  const { gh, trip, pick, choose, check, running } = r
  const view = repoView(gh.host, gh.loading, trip.phase === 'waiting')
  const host = gh.host
  const line = checkLine(pick, check, running)
  const navigate = useNavigate()
  const toIntegrations = () => navigate(INTEGRATIONS_GITHUB)
  const link = (label: string) => (
    <Button variant="link" size="sm" h="auto" p="0" verticalAlign="baseline" onClick={toIntegrations}>{label}</Button>
  )

  if (view === 'loading') return <Flex justify="center" py="24px"><Spinner /></Flex>
  if (view === 'waiting') {
    return (
      <Empty>
        <Text role="status" aria-live="polite" textStyle="bodySmall">{trip.detail || COPY.waiting}</Text>
        <Button variant="ghost" size="sm" onClick={trip.cancel}>Cancel</Button>
      </Empty>
    )
  }
  if (view === 'ask') {
    return <Empty><Text textStyle="h4">{COPY.askAdmin}</Text><Text textStyle="caption" color="fg.muted">{COPY.askBody}</Text></Empty>
  }
  if (view === 'off') return <Empty><Text textStyle="bodySmall">{COPY.off}</Text>{link(COPY.manage)}</Empty>
  if (view === 'connect') {
    const app = host?.app_available !== false
    return (
      <Empty>
        <Text textStyle="h4">{COPY.title}</Text>
        <Text textStyle="caption" color="fg.muted" maxW="44ch">{COPY.body}</Text>
        {app ? (
          <Button size="sm" disabled={disabled} onClick={trip.connect}>{COPY.connect}</Button>
        ) : (
          <Button size="sm" onClick={toIntegrations}>{COPY.useToken}</Button>
        )}
        {(trip.error || gh.error) && <Text role="alert" textStyle="caption" color="danger.solid">{trip.error || gh.error}</Text>}
        {app && <Text textStyle="caption" color="fg.muted" mt="4px">{COPY.tokenHint} {link(COPY.tokenLink)}</Text>}
      </Empty>
    )
  }
  return (
    <Flex direction="column" gap="10px">
      <Text textStyle="caption" color="fg.muted">
        {fromLine(host!)} · {link(COPY.manage)}
      </Text>
      {host!.repos.length ? (
        <RepoPicker host="github" repos={host!.repos} value={pick} onChange={choose} disabled={disabled} />
      ) : (
        <Text textStyle="bodySmall">{host!.repos_error || COPY.noRepos}</Text>
      )}
      <Box minH="18px" role="status" aria-live="polite">
        {line.text && (
          <Flex align="center" gap="6px">
            {running && <Spinner size={12} />}
            <Text textStyle="caption" color={TONE[line.tone]}>{line.text}</Text>
          </Flex>
        )}
      </Box>
      {host!.via === 'app' && host!.can_manage && (
        <Text textStyle="caption" color="fg.muted">
          {COPY.missing}{' '}
          <Button variant="link" size="sm" h="auto" p="0" verticalAlign="baseline" disabled={disabled} onClick={trip.install}>
            {COPY.addRepos}
          </Button>
        </Text>
      )}
      {trip.error && <Text role="alert" textStyle="caption" color="danger.solid">{trip.error}</Text>}
    </Flex>
  )
}
