// The GitHub repos an agent works on, picked by the agent itself — never through a project. The
// list is what the GitHub it will use reaches: the team's for a cloud agent, the person's own on
// this computer for one here (`/api/agents/github-repos/`).
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Flex, Text } from '@varic/ui'
import { TriangleAlert, X } from '@varic/ui/icons'
import { RepoPicker } from '../../../components/RepoPicker'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentGithubRepos, AgentScope } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { scopeKey } from './agentScope'

export const NO_GITHUB_HERE = "GitHub isn't connected, so it can't work on your repos."

/** Why a chosen repo can be changed but not run: only a project's repo is copied to the worker. */
export const noCopy = (repos: string[]) => {
  const one = repos.length === 1
  return `${repos.join(', ')} ${one ? "isn't a project" : "aren't projects"} in this workspace, so the agent gets no copy of ${one ? 'it' : 'them'}. `
    + `It can still read ${one ? 'it' : 'them'} and open pull requests through GitHub, but can't run ${one ? 'its' : 'their'} code or tests. Create a project for ${one ? 'it' : 'each'} to allow that.`
}

/** Integrations, focused on GitHub, for the place this agent runs. */
export const githubHref = (s: AgentScope) => 'project_id' in s
  ? `/devtools?project_id=${s.project_id}&tab=integrations&section=github` : '/devtools?tab=integrations&section=github'

interface AgentReposProps {
  scope: AgentScope
  value: string[]
  onChange: (repos: string[]) => void
  disabled?: boolean
  /** Connects GitHub without leaving the page; absent, its button goes to Integrations. */
  onConnect?: () => void
}

export function AgentRepos({ scope, value, onChange, disabled, onConnect }: AgentReposProps) {
  const navigate = useNavigate()
  const [found, setFound] = useState<AgentGithubRepos | null>(null)
  const [error, setError] = useState('')
  const where = scopeKey(scope)
  useEffect(() => {
    setError('')
    service.githubRepos(scope).then(setFound).catch(e => setError(extractError(e, 'Could not list your GitHub repos.')))
  }, [where])
  if (error) return <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>
  if (!found) return <Text fontSize="12.5px" color="fg.muted">Loading repos…</Text>
  if (!found.connected) return <Text fontSize="12.5px" color="fg.muted">{NO_GITHUB_HERE}{' '}
    <Button variant="link" size="sm" h="auto" p="0" fontSize="12.5px" verticalAlign="baseline" onClick={onConnect ?? (() => navigate(githubHref(scope)))}>Connect GitHub ›</Button></Text>
  const apiOnly = found.repos.filter(r => r.clones === false && value.includes(r.full_name)).map(r => r.full_name)
  const left = found.repos.filter(r => !value.includes(r.full_name))
    .map(r => ({ full_name: r.full_name, private: r.private, push: true, used_by: [], problem: '' as const }))
  return <Flex direction="column" gap="8px" w="100%" minW="0">
    {value.length > 0 && <Flex gap="6px" wrap="wrap" aria-label="Chosen repos">
      {value.map(r => <Flex key={r} align="center" gap="2px" pl="10px" pr="2px" py="1px" borderRadius="999px" borderWidth="1px" maxW="100%" overflowWrap="anywhere"
        borderColor="border.default" fontFamily="mono" fontSize="12.5px">{r}
        <Button size="sm" h="22px" minH="22px" px="1" variant="ghost" aria-label={`Remove ${r}`} disabled={disabled}
          onClick={() => onChange(value.filter(x => x !== r))}><X size={12} /></Button>
      </Flex>)}
    </Flex>}
    <RepoPicker host="github" repos={left} value="" disabled={disabled} label={value.length ? 'Add a repo' : 'Choose a repo'}
      onChange={r => r && onChange([...value, r])} />
    {apiOnly.length > 0 && <Flex role="note" gap="6px" fontSize="12.5px" lineHeight="1.5">
      <Flex color="warning.solid" pt="3px" flexShrink={0}><TriangleAlert size={13} aria-hidden /></Flex>
      <Text minW="0" overflowWrap="anywhere">{noCopy(apiOnly)}</Text></Flex>}
  </Flex>
}
