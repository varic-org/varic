import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Check, TriangleAlert } from '@varic/ui/icons'
import { useConnectProvider } from '../../../../components/ConnectProvider'
import type { AgentScope, ProviderGap, TemplateNeed } from '../../../../services/agentsLocalTypes'
import { cloudCredentialsPath } from '../../../../utils/cloudProjects'
import { MyGitHub } from '../../WorkspaceSettings/MyGitHub'
import { providersHref } from '../agentScope'
import type { Runs } from '../runsWhere'
import { NEED_LABEL } from './labels'

interface NeedsProps {
  needs: TemplateNeed[]
  missing: TemplateNeed[]
  /** Why there is no AI to run on (the catalog's `provider_gap`). */
  gap: ProviderGap
  scope: AgentScope
  runs: Runs
  /** THE model picker, when several AIs are connected and none is chosen. */
  picker?: ReactNode
  /** The repo picker, once GitHub is connected where the agent runs. */
  repoPicker?: ReactNode
  onConnections: () => void
  onRecheck: () => void
}

/** The workspace's Integrations, on GitHub: where a cloud agent's (the team's) GitHub is connected. */
export const TEAM_GITHUB_PATH = '/devtools?tab=integrations&section=github'
/** Settings › This computer: where the person's own GitHub on this computer is kept. */
export const MY_GITHUB_PATH = '/devtools?tab=settings&section=computer'
export const GITHUB_DETAIL = {
  cloud: 'Cloud agents use your team’s GitHub. Connect it once for the workspace in Integrations.',
  computer: 'Connect your GitHub on this computer. Only you use it; it never leaves this computer.',
  project: 'The agent reads this project’s repo through GitHub. Connect GitHub to it.',
  repos: 'Choose the repos this agent works on.',
}

const AI: Record<Exclude<ProviderGap, ''>, [string, string]> = {
  // [no project, a project's]
  none: ['Agents need an AI. Connect one, or test your own server.', 'Agents run on the AI this project chose. Connect its account.'],
  choose: ['Several AIs are connected. Pick the one this agent runs on.', 'No AI is chosen for this project. Choose one in its AI providers.'],
  untested: ['Your server is connected, but none of its models has passed Test server yet. Test it, then check again.',
    'Your server is connected, but none of its models has passed Test server yet. Test it, then check again.'],
}

export function Needs({ needs, missing, gap, scope, runs, picker, repoPicker, onConnections, onRecheck }: NeedsProps) {
  const navigate = useNavigate()
  const projectId = 'project_id' in scope ? scope.project_id : null
  const workspaceId = 'workspace_id' in scope ? scope.workspace_id : null
  // The one connect list, for the accounts this scope's agents spend; and its server's Test server.
  const connect = useConnectProvider({ projectId, workspaceId, onProviders: onRecheck })
  const action = (label: string, run: () => void) => <Button size="sm" onClick={run}>{label}</Button>
  const ai = gap === 'untested' ? action('Test your server', () => void connect.test().then(onRecheck))
    : gap === 'choose' ? (projectId === null ? picker : action('Choose the AI', () => navigate(providersHref(scope))))
      : action('Connect an AI provider', () => void connect.connectAny())
  // GitHub never asks for a project: connect the GitHub this agent will use, then pick its repos.
  const whose = projectId !== null ? 'project' : runs
  const connectGithub = whose === 'project' ? action('Connect GitHub', () => navigate(cloudCredentialsPath(projectId!)))
    : whose === 'cloud' ? action('Connect GitHub', () => navigate(TEAM_GITHUB_PATH))
      : workspaceId === null ? action('Connect GitHub', () => navigate(MY_GITHUB_PATH)) : null
  const detail: Record<TemplateNeed, string> = {
    provider: gap ? AI[gap][projectId === null ? 0 : 1] : '',
    slack: 'The agent talks through your Slack workspace.',
    github: repoPicker ? GITHUB_DETAIL.repos : GITHUB_DETAIL[whose],
  }
  const remedy: Record<TemplateNeed, ReactNode> = {
    provider: ai, slack: action('Set up Slack', onConnections), github: repoPicker ? null : connectGithub,
  }
  // Wide fixes sit under the words: the repo picker, and the paste field for this computer's GitHub.
  const below = (n: TemplateNeed, absent: boolean) => n !== 'github' ? null
    : repoPicker || (absent && whose === 'computer' && workspaceId !== null && <MyGitHub inline workspaceId={workspaceId} onChange={onRecheck} />)
  return <Box borderWidth="1px" borderColor="border.default" borderRadius="14px" overflow="hidden" bg="bg.canvas">
    <Text px="16px" pt="12px" pb="4px" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Needs</Text>
    {needs.map(n => {
      const absent = missing.includes(n)
      const fix = below(n, absent)
      return <Flex key={n} data-need={n} align="center" gap="12px" wrap="wrap" px="16px" py="10px" borderTopWidth="1px" borderColor="border.subtle">
        <Box color={absent ? 'warning.solid' : 'accent.solid'} flexShrink={0}>{absent ? <TriangleAlert size={16} aria-label="Missing" /> : <Check size={16} aria-label="Ready" />}</Box>
        <Box flex="1" minW="200px">
          <Text fontSize="14px" fontWeight={500}>{NEED_LABEL[n]}{absent ? '' : ' · ready'}</Text>
          {absent && <Text fontSize="12.5px" color="fg.muted">{detail[n]}</Text>}
          {fix && <Box mt="8px">{fix}</Box>}
        </Box>
        <Flex gap="6px" align="center" wrap="wrap">
          {n === 'provider' && !absent && picker}
          {absent && remedy[n]}
          {absent && !(n === 'provider' && gap === 'choose' && projectId === null) && !(n === 'github' && repoPicker)
            && <Button size="sm" variant="ghost" onClick={onRecheck}>Check again</Button>}
        </Flex>
      </Flex>
    })}
    {connect.dialog}
  </Box>
}
