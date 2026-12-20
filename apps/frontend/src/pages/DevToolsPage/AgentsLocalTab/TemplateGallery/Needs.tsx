import { useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text } from '@varic/ui'
import { Check, TriangleAlert } from '@varic/ui/icons'
import { useConnectProvider } from '../../../../components/ConnectProvider'
import type { AgentScope, ProviderGap, TemplateNeed } from '../../../../services/agentsLocalTypes'
import { useActiveWorkspaceId } from '../../../../hooks/useActiveWorkspaceId'
import { MyGitHub } from '../../WorkspaceSettings/MyGitHub'
import { providersHref } from '../agentScope'
import { ConnectDialog } from '../ConnectDialog'
import type { Place } from '../ConnectDialog'
import type { Runs } from '../agentScope'
import { onBox } from '../../../../services/agentsLocalService'
import { NEED_LABEL } from './labels'

interface NeedsProps {
  needs: TemplateNeed[]
  missing: TemplateNeed[]
  /** Why there is no AI to run on (the catalog's `provider_gap`). */
  gap: ProviderGap
  scope: AgentScope
  /** THE model picker, when several AIs are connected and none is chosen. */
  picker?: ReactNode
  /** The repo picker, once GitHub is connected where the agent runs. */
  repoPicker?: ReactNode
  onRecheck: () => void
}

export const GITHUB_DETAIL = {
  cloud: 'Your team’s agents use its GitHub. Connect it once for the workspace in Integrations.',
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

/** What connects each need where this agent runs, in a dialog over the page; the AI panel's needs
 *  card uses the same. `onConnected`: its dialog closed, connected or not. */
export function useNeedFix({ scope, runs, onRecheck, onConnected }: Pick<NeedsProps, 'scope' | 'onRecheck'> & { runs: Runs; onConnected: () => void }) {
  const navigate = useNavigate()
  const projectId = 'project_id' in scope ? scope.project_id : null
  const workspaceId = 'workspace_id' in scope ? scope.workspace_id : null
  const active = useActiveWorkspaceId()
  // The one connect list, for the accounts this scope's agents spend; and its server's Test server.
  const connect = useConnectProvider({ projectId, workspaceId, onProviders: onRecheck })
  // GitHub never asks for a project: connect the GitHub this agent will use.
  const whose: 'project' | Runs = projectId !== null ? 'project' : runs
  const [place, setPlace] = useState<Place | null>(null)
  const open = (p: Place) => () => setPlace(p)
  const mine = workspaceId ?? active ?? undefined
  const github = open(whose === 'project' ? { title: 'Connect GitHub', section: 'github', projectId }
    : whose === 'computer' && mine !== undefined ? { title: 'Your GitHub on this computer', projectId: null, mine }
      : { title: 'Connect GitHub', section: 'github', projectId: null })
  /** `label`: the need in words, which may name the tracker. */
  const run: Record<TemplateNeed, (label?: string) => void> = {
    provider: () => void connect.connectAny().then(onConnected),
    slack: open({ title: 'Connect Slack', slack: runs === 'computer' ? 'computer' : 'cloud', projectId }),
    source: open({ title: 'Connect a source', section: 'sources', projectId: null }),
    // GitHub Issues is the GitHub connection; every other tracker is connected for the whole workspace.
    tracker: (label = '') => /^\s*github\b/i.test(label) ? github()
      : setPlace({ title: 'Connect a tracker', section: 'sources', projectId: null, tracker: label }),
    github,
  }
  const dialog = <>{connect.dialog}
    <ConnectDialog place={place} here={runs === 'computer'} onClose={() => { setPlace(null); onConnected() }} /></>
  return { navigate, projectId, workspaceId, connect, whose, run, dialog }
}

export function Needs({ needs, missing, gap, scope, picker, repoPicker, onRecheck }: NeedsProps) {
  const { navigate, projectId, workspaceId, connect, whose, run, dialog } = useNeedFix({ scope, runs: onBox() ? 'cloud' : 'computer', onRecheck, onConnected: onRecheck })
  const action = (label: string, run: () => void) => <Button size="sm" onClick={() => run()}>{label}</Button>
  const ai = gap === 'untested' ? action('Test your server', () => void connect.test().then(onRecheck))
    : gap === 'choose' ? (projectId === null ? picker : action('Choose the AI', () => navigate(providersHref(scope))))
      : action('Connect an AI provider', () => void connect.connectAny())
  // This computer's GitHub in a workspace is pasted in place (below), not connected elsewhere.
  const connectGithub = whose === 'computer' && workspaceId !== null ? null : action('Connect GitHub', run.github)
  const detail: Record<TemplateNeed, string> = {
    provider: gap ? AI[gap][projectId === null ? 0 : 1] : '',
    slack: 'The agent talks through your Slack workspace.',
    github: repoPicker ? GITHUB_DETAIL.repos : GITHUB_DETAIL[whose],
    source: 'Connect it in Integrations, then the agent can look things up there.',
    tracker: 'Connect Linear or Jira, where it creates tickets.',
  }
  const remedy: Record<TemplateNeed, ReactNode> = {
    provider: ai, slack: action('Set up Slack', run.slack), github: repoPicker ? null : connectGithub,
    source: action('Connect a source', run.source), tracker: action('Connect a tracker', run.tracker),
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
    {dialog}
  </Box>
}
