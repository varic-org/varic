// Workspace settings › Branches & PRs › "Act on GitHub as Varic": the one place it is chosen,
// for every project, and the repositories where Varic cannot act yet. Saves on the switch.

import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, HelpPopover, Switch, Text } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { GitHubIdentity as Identity } from '../../../services/devtoolsService/githubIdentityTypes'
import { openConsent } from '../../../hooks/githubConsent'
import { extractError } from '../../../utils/apiError'
import { isCloudWindowHost } from '../../../utils/runnerStatus'
import { outcomes, reposOf, standing } from './identityChoices'
import type { RepoCheck, RepoProblem } from './identityChoices'

const ASK_EVERY_MS = 5000
const STOP_ASKING_MS = 180000

/** One repository in the way. GitHub says nothing to this window when Varic is added there, so
 *  it asks every few seconds once GitHub is open, and on coming back. */
function ProblemRow({ problem, onBack }: { problem: RepoProblem; onBack: () => void }) {
  const [opening, setOpening] = useState(false)
  const [opened, setOpened] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!opened) return
    const asking = setInterval(onBack, ASK_EVERY_MS)
    const enough = setTimeout(() => clearInterval(asking), STOP_ASKING_MS)
    window.addEventListener('focus', onBack)
    return () => {
      clearInterval(asking)
      clearTimeout(enough)
      window.removeEventListener('focus', onBack)
    }
  }, [opened, onBack])
  const install = () => {
    setOpening(true)
    setError('')
    devtoolsService.varicInstallPage(problem.projectId)
      .then(url => {
        const how = openConsent(url, {
          openExternal: window.varic?.openExternal?.bind(window.varic),
          open: (u, t, f) => window.open(u, t, f),
          cloudWindow: isCloudWindowHost(),
        })
        if (how === 'blocked') setError('Your browser blocked the GitHub window. Allow pop-ups for this site and try again.')
        else setOpened(true)
      })
      .catch((e: unknown) => setError(extractError(e, 'Couldn’t open GitHub. Please try again.')))
      .finally(() => setOpening(false))
  }
  return (
    <Box py="6px">
      <Flex align="center" gap="12px" minH="32px">
        <Text textStyle="bodySmall" color="fg.default" flex="1" minW="0" truncate title={problem.repo}>{problem.repo}</Text>
        {problem.install
          ? <Button variant="outline" size="sm" disabled={opening} aria-label={`Install on ${problem.repo}`} onClick={install}>Install</Button>
          : <Text textStyle="bodySmall" color="fg.muted" maxW="60%">{problem.text}</Text>}
      </Flex>
      {opened && !error && (
        <Text role="status" textStyle="bodySmall" color="fg.muted">
          On GitHub, check that this repository is selected and save. This updates by itself.
        </Text>
      )}
      {error && <Text textStyle="bodySmall" color="danger.solid" role="alert">{error}</Text>}
    </Box>
  )
}

/** Mount with `key={workspaceId}`: a choice belongs to one workspace. */
export function GitHubIdentity({ workspaceId, readOnly }: { workspaceId: number; readOnly: boolean }) {
  const [saved, setSaved] = useState<Identity | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [checks, setChecks] = useState<RepoCheck[] | null>(null)
  const [checking, setChecking] = useState(false)
  const latest = useRef(0)
  const on = saved === 'varic'
  const [, setSearch] = useSearchParams()
  const openGitHub = () => setSearch(p => { const n = new URLSearchParams(p); n.set('tab', 'integrations'); n.set('section', 'github'); return n })

  useEffect(() => {
    let active = true
    devtoolsService.getGitHubIdentity(workspaceId)
      .then(v => { if (active) setSaved(v) })
      .catch(() => { if (active) setError('Couldn’t load this setting. Refresh to try again.') })
    return () => { active = false }
  }, [workspaceId])

  // `quiet`: nobody pressed anything, so the button does not flicker.
  const ask = useCallback((quiet = false) => {
    const mine = ++latest.current
    if (!quiet) setChecking(true)
    devtoolsService.listProjects()
      .then(projects => Promise.all(reposOf(projects, workspaceId).map(async p => ({
        projectId: p.id, repo: p.github_repo ?? '',
        check: await devtoolsService.checkVaricOnGitHub(p.id).catch(() => null),
      }))))
      .then(found => { if (latest.current === mine) { setChecks(found); setError('') } })
      .catch(() => { if (latest.current === mine) setError('Couldn’t check this workspace’s repositories.') })
      .finally(() => { if (latest.current === mine) setChecking(false) })
  }, [workspaceId])
  const askQuietly = useCallback(() => ask(true), [ask])
  useEffect(() => {
    if (on) ask()
    return () => { latest.current += 1 }
  }, [on, ask])

  const flip = (next: boolean) => {
    const before = saved
    const identity: Identity = next ? 'varic' : 'account'
    setSaved(identity)
    setSaving(true)
    setError('')
    devtoolsService.saveGitHubIdentity(workspaceId, identity)
      .then(setSaved)
      .catch(() => { setSaved(before); setError('Couldn’t save. Please try again.') })
      .finally(() => setSaving(false))
  }

  const logins = new Set((checks ?? []).map(c => c.check?.account_login ?? ''))
  const login = logins.size === 1 ? [...logins][0] ?? '' : ''
  const now = on && checks ? standing(checks) : null

  return (
    <Box maxW="1120px" mb="28px" p="12px 14px" border="1px solid" borderColor="border.default" borderRadius="lg">
      <Switch checked={on} disabled={readOnly || saved === null || saving} display="flex" justifyContent="space-between" w="100%" onChange={flip}>
        <Text as="span" textStyle="body" fontWeight="medium" color="fg.default">Act on GitHub as Varic</Text>
      </Switch>
      <Flex align="center" gap="6px" mt="4px">
        <Text textStyle="bodySmall" color="fg.muted">Whose name is on the pull requests and comments Varic makes, in every project here.</Text>
        <HelpPopover label="Acting as Varic" size={14}>
          <Text textStyle="bodySmall" color="fg.muted">
            Approving, requesting changes and pushing code always use the connected account.
          </Text>
        </HelpPopover>
      </Flex>
      <Box as="dl" m="0" mt="10px">
        {outcomes(login).map(o => (
          <Flex key={o.label} gap="12px" py="4px">
            <Text as="dt" textStyle="bodySmall" fontWeight="medium" w="28px" flexShrink={0} color={saved !== null && o.on === on ? 'fg.default' : 'fg.muted'}>{o.label}</Text>
            <Box as="dd" m="0" minW="0">
              <Text textStyle="bodySmall" color={saved !== null && o.on === on ? 'fg.default' : 'fg.muted'}>{o.text}</Text>
              <Text textStyle="bodySmall" color="fg.muted">Example: “{o.example}”</Text>
            </Box>
          </Flex>
        ))}
      </Box>

      {on && (!now ? checking && <Text role="status" textStyle="bodySmall" color="fg.muted" mt="12px">Checking repositories…</Text>
        : now.summary && (
          <Box role="status" mt="12px" pt="10px" borderTop="1px solid" borderColor="border.subtle">
            <Flex align="center" gap="8px" minH="28px">
              <Box w="8px" h="8px" borderRadius="full" flexShrink={0} bg={now.ok ? 'success.solid' : now.noRepo ? 'fg.muted' : 'warning.solid'} />
              <Text textStyle="bodySmall" color="fg.default" flex="1">{now.summary}</Text>
              {now.noRepo
                ? <Button variant="ghost" size="sm" onClick={openGitHub}>Connect GitHub</Button>
                : !now.ok && <Button variant="ghost" size="sm" onClick={() => ask()} disabled={checking}>{checking ? 'Checking…' : 'Check again'}</Button>}
            </Flex>
            <Box pl="16px">{now.problems.map(p => <ProblemRow key={p.repo} problem={p} onBack={askQuietly} />)}</Box>
          </Box>
        ))}
      {error && <Text role="alert" textStyle="bodySmall" color="danger.solid" mt="10px">{error}</Text>}
      {readOnly && <Text role="note" textStyle="bodySmall" color="fg.muted" mt="10px">Only an admin of this workspace can change this.</Text>}
    </Box>
  )
}
