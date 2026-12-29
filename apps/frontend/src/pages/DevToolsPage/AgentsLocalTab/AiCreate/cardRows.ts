// What the proposed setup's card says: the agent as it will be once applied, from the same plan Apply
// sends, and in each row what that adds, removes or opens up. Pure, so the node tests run it.
import type { AgentDraft } from '../../../../services/agentsDraftService'
import type { AgentRule, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { modelIdLabel } from '../../../../components/ModelPicker/gateway'
import { EFFORTS } from '../agentOptions'
import { canLine, sourcesLine, startsLine } from '../Inspector/summary'
import { postsLine } from '../Inspector/postsLine'
import { ACTIONS, APPROVALS, APPROVALS_SAID } from '../RulesCard'
import { slackManner } from '../triggerPresentation'
import { applyDraft, sameRule } from './applyDraft'
import type { Made } from './applyDraft'

export interface CardRow {
  label: string
  value: string
  /** What applying changes in it. */
  changes?: string[]
  /** The changes that let the agent do more on its own. */
  opens?: string[]
}

const ruleLine = (r: AgentRule) => `${ACTIONS.find(a => a.value === r.action)?.label} ${r.pattern}`
const without = (a: AgentRule[], b: AgentRule[]) => a.filter(r => !b.some(x => sameRule(x, r)))

export function cardRows(draft: AgentDraft, agent: LocalAgent, triggers: AgentTrigger[], made: Made[]): CardRow[] {
  const { patch, starts } = applyDraft(draft, agent, triggers, false, made)
  const after = { ...agent, ...patch }
  const had = agent.rules ?? [], rules = after.rules ?? [], repos = after.repos ?? []
  const added = without(rules, had), removed = without(had, rules)
  const gone = (agent.repos ?? []).filter(r => !repos.includes(r))
  const manners = [...new Set(starts.map(slackManner).filter(Boolean))]
  const posts = after.posts_to ?? [], wasIn = agent.posts_to ?? []
  const approvals = after.approvals ?? 'ask'
  const worktree = !!after.worktree !== !!agent.worktree, effort = (after.effort ?? '') !== (agent.effort ?? '')
  return [
    ...(draft.summary ? [{ label: 'What it does', value: draft.summary }] : []),
    { label: 'Starts when', value: startsLine(after, starts.map(t => ({ enabled: true, ...t }) as AgentTrigger)) },
    ...(manners.length ? [{ label: 'In Slack', value: manners.join('. ') }] : []),
    { label: 'Can touch', value: canLine(after), opens: agent.sandbox && !after.sandbox ? ['Turns the sandbox off'] : [] },
    ...(worktree ? [{ label: 'Own worktree per chat', value: after.worktree ? 'On' : 'Off' }] : []),
    { label: 'Before risky steps', value: `${APPROVALS.find(a => a.value === approvals)?.label}. ${APPROVALS_SAID[approvals]}`,
      opens: approvals === 'all' && agent.approvals !== 'all' ? ['Turns on Allow all'] : [] },
    { label: 'Command rules', value: rules.map(ruleLine).join(', ') || 'None',
      changes: [...added.filter(r => r.action !== 'allow').map(r => `Adds ${ruleLine(r)}`), ...removed.filter(r => r.action !== 'block').map(r => `Removes ${ruleLine(r)}`)],
      opens: [...removed.filter(r => r.action === 'block').map(r => `Removes ${ruleLine(r)}`), ...added.filter(r => r.action === 'allow').map(r => `Adds ${ruleLine(r)}`)] },
    { label: 'GitHub repos', value: repos.join(', ') || (agent.project_id === null ? 'None' : 'The project’s own'), changes: gone.map(r => `Removes ${r}`) },
    { label: 'Sources', value: sourcesLine(after.sources) },
    ...(posts.length || wasIn.length ? [{ label: 'Posts to', value: posts.map(postsLine).join(', ') || 'Asks each time',
      changes: wasIn.filter(p => !posts.some(x => x.id === p.id)).map(p => `Removes ${postsLine(p)}`),
      opens: posts.filter(p => !wasIn.some(x => x.id === p.id)).map(p => `Adds ${postsLine(p)}`) }] : []),
    { label: 'Model', value: after.model ? modelIdLabel(after.model, after.provider) : 'Not set' },
    ...(effort ? [{ label: 'Effort', value: EFFORTS.find(e => e.value === (after.effort ?? ''))?.label ?? after.effort }] : []),
  ]
}
