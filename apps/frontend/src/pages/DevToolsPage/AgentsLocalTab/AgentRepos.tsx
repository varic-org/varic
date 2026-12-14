// The GitHub repos an agent works on, picked by the agent itself — never through a project. The
// list is what the GitHub it will use reaches: the team's for a cloud agent, the person's own on
// this computer for one here (`/api/agents/github-repos/`).
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Flex, Text } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { GitHubRepoPicker } from '../../../components/GitHubRepoPicker'
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { AgentGithubRepos, AgentScope } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { scopeKey } from './agentScope'

export const NO_GITHUB_HERE = "GitHub isn't connected, so it can't work on your repos."

/** Integrations, focused on GitHub, for the place this agent runs. */
export const githubHref = (s: AgentScope) => 'project_id' in s
  ? `/devtools?project_id=${s.project_id}&tab=integrations&section=github` : '/devtools?tab=integrations&section=github'

interface AgentReposProps {
  scope: AgentScope
  value: string[]
  onChange: (repos: string[]) => void
  disabled?: boolean
}

export function AgentRepos({ scope, value, onChange, disabled }: AgentReposProps) {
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
    <Button variant="link" size="sm" h="auto" p="0" fontSize="12.5px" verticalAlign="baseline" onClick={() => navigate(githubHref(scope))}>Connect GitHub ›</Button></Text>
  const left = found.repos.filter(r => !value.includes(r.full_name))
  return <Flex direction="column" gap="8px" w="100%" minW="0">
    {value.length > 0 && <Flex gap="6px" wrap="wrap" aria-label="Chosen repos">
      {value.map(r => <Flex key={r} align="center" gap="2px" pl="10px" pr="2px" py="1px" borderRadius="999px" borderWidth="1px"
        borderColor="border.default" fontFamily="mono" fontSize="12.5px">{r}
        <Button size="sm" h="22px" minH="22px" px="1" variant="ghost" aria-label={`Remove ${r}`} disabled={disabled}
          onClick={() => onChange(value.filter(x => x !== r))}><X size={12} /></Button>
      </Flex>)}
    </Flex>}
    <GitHubRepoPicker key={value.join()} repos={left} value="" disabled={disabled} aria-label={value.length ? 'Add a repo' : 'Choose a repo'}
      onChange={r => r && onChange([...value, r])} />
  </Flex>
}
