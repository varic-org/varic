// A GitHub trigger's blanks: "GitHub reports [event] in [repo]", from the repos the agent's GitHub
// reaches. It is a webhook that runs only for that event in that repo: GitHub calls its URL once
// the repo's Settings → Webhooks has it.
import { useEffect, useState } from 'react'
import { Box, Flex, Input, OptionSelect, Text, Textarea } from '@varic/ui'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentGithubRepos, AgentScope } from '../../../../services/agentsLocalTypes'
import type { GitHubEvent, TriggerConfig } from '../../../../services/agentsTriggerTypes'
import { extractError } from '../../../../utils/apiError'
import { NO_GITHUB_HERE } from '../AgentRepos'
import { webhookReach } from '../WebhookFields'
import { scopeKey } from '../agentScope'
import { GITHUB_EVENTS } from '../triggerPresentation'
import { SMALL } from './parts'

const LINE = { align: 'center', wrap: 'wrap', gap: '6px', fontSize: '13.5px', color: 'fg.muted' } as const
const GITHUB_NAME: Record<GitHubEvent, string> = { pull_request: 'Pull requests', labeled: 'Pull requests', review_requested: 'Pull requests', issues: 'Issues', push: 'Pushes' }

/** What Test it sends, shaped like GitHub's body for `event`. */
export function githubSample(event: GitHubEvent, repo: string, label = ''): string {
  const repository = { full_name: repo || 'acme/web' }
  const pull = { number: 42, title: 'Fix the login redirect', html_url: `https://github.com/${repository.full_name}/pull/42` }
  const body = event === 'push' ? { ref: 'refs/heads/main', pusher: { name: 'maya' }, compare: `https://github.com/${repository.full_name}/compare/a...b`, repository }
    : event === 'issues' ? { action: 'opened', issue: { number: 12, title: 'Saving a todo fails', html_url: `https://github.com/${repository.full_name}/issues/12` }, repository }
      : event === 'labeled' ? { action: 'labeled', number: 42, label: { name: label || 'ai-review' }, pull_request: pull, repository }
        : { action: event === 'review_requested' ? 'review_requested' : 'opened', number: 42, pull_request: pull, repository }
  return JSON.stringify(body, null, 2)
}

interface GitHubFieldsProps {
  scope: AgentScope | null
  config: TriggerConfig
  set: (patch: Partial<TriggerConfig>) => void
  cloud: boolean
}

export function GitHubFields({ scope, config, set, cloud }: GitHubFieldsProps) {
  const [found, setFound] = useState<AgentGithubRepos | null>(null)
  const [error, setError] = useState('')
  const github = config.github ?? { event: 'pull_request' as GitHubEvent, repo: '' }
  const where = scope ? scopeKey(scope) : ''
  useEffect(() => {
    if (!scope) return
    setError('')
    service.githubRepos(scope).then(setFound).catch(e => setError(extractError(e, 'Could not list your GitHub repos.')))
  }, [where])
  const repos = found?.repos.map(r => r.full_name) ?? []
  useEffect(() => { if (!config.github || (!config.github.repo && repos[0])) set({ github: { ...github, repo: github.repo || repos[0] || '' } }) }, [found])
  const items = [...new Set([...repos, ...(github.repo ? [github.repo] : [])])].map(r => ({ value: r, label: r }))
  return <>
    <Flex {...LINE}>GitHub reports
      <Box w="190px"><OptionSelect size="sm" aria-label="Event" value={github.event} items={GITHUB_EVENTS.map(e => ({ value: e.value, label: e.label }))}
        onValueChange={v => set({ github: { event: v as GitHubEvent, repo: github.repo, ...(v === 'labeled' ? { label: github.label ?? '' } : {}) } })} /></Box>in
      <Box minW="170px" flex="1"><OptionSelect size="sm" aria-label="Repository" placeholder={found ? 'Choose a repo' : 'Loading repos…'} value={github.repo}
        items={items} onValueChange={repo => set({ github: { ...github, repo } })} /></Box></Flex>
    {github.event === 'labeled' && <Flex {...LINE}>The label is
      <Box minW="170px" flex="1"><Input size="sm" aria-label="Label" placeholder="e.g. ai-review" maxLength={50} value={github.label ?? ''}
        onChange={e => set({ github: { ...github, label: e.target.value } })} /></Box></Flex>}
    {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
    {found && !found.connected && <Text {...SMALL}>{NO_GITHUB_HERE}</Text>}
    <Textarea aria-label="Prompt template" rows={2} resize="vertical" fontSize="13px" bg="bg.canvas" value={config.prompt ?? ''}
      placeholder="Empty: it is told what happened, with a link. Or write your own, e.g. Review {{pull_request.html_url}}"
      onChange={e => set({ prompt: e.target.value })} />
    <Text {...SMALL}>After Add, put its URL in {github.repo || 'the repo'}’s Settings → Webhooks (content type application/json,
      events: {GITHUB_NAME[github.event]}). Other events and repos are skipped.{github.event === 'review_requested' && ' So is a request to anyone but the GitHub account this workspace acts as.'}{github.event === 'labeled' && ' So is any other label. Remove the label and add it again to run again.'} {webhookReach(cloud)}</Text>
  </>
}
