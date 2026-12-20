// The answer to a repos question: the AI's suggestions as one-click picks over the agent's own repo
// picker, which lists every connected repo.
import { useState } from 'react'
import { Flex } from '@varic/ui'
import type { AgentScope } from '../../../../services/agentsLocalTypes'
import { OptionRow } from '../../ChatTab/QuestionsBlock'
import type { Question } from '../../ChatTab/helpers'
import type { Choice } from '../../ChatTab/questionChoices'
import { AgentRepos } from '../AgentRepos'
import type { Runs } from '../agentScope'
import { useNeedFix } from '../TemplateGallery/Needs'

interface RepoPickProps {
  question: Question
  choice: Choice
  onChoice: (c: Choice) => void
  scope: AgentScope
  runs: Runs
  /** The connect dialog closed, connected or not. */
  onConnected: () => void
}

export function RepoPick({ question, choice, onChoice, scope, runs, onConnected }: RepoPickProps) {
  const [reads, setReads] = useState(0)
  const again = () => { setReads(n => n + 1); onConnected() }
  const { run, dialog } = useNeedFix({ scope, runs, onRecheck: again, onConnected: again })
  const value = choice.kind === 'repos' ? choice.repos : []
  const set = (repos: string[]) => onChoice(repos.length ? { kind: 'repos', repos } : { kind: 'none' })
  return <Flex direction="column" gap="6px">
    {question.options.map(o => <OptionRow key={o.id} option={o} multi pressed={value.includes(o.label)} dimmed={choice.kind === 'skip'}
      onPress={() => set(value.includes(o.label) ? value.filter(r => r !== o.label) : [...value, o.label])} />)}
    <AgentRepos key={reads} scope={scope} value={value} onChange={set} onConnect={() => run.github()} />
    {dialog}
  </Flex>
}
