import type { TemplateCategory, TemplateNeed } from '../../../../services/agentsLocalTypes'
import type { TriggerKind } from '../../../../services/agentsTriggerTypes'

export const CATEGORIES: { key: TemplateCategory; title: string; blurb: string }[] = [
  { key: 'slack', title: 'In Slack', blurb: 'Answer where your team already talks.' },
  { key: 'teams', title: 'In Teams', blurb: 'Answer in the channels and chats your team uses.' },
  { key: 'schedule', title: 'On a schedule', blurb: 'Do a job at the same time every week.' },
  { key: 'github', title: 'On GitHub', blurb: 'React to what happens in your repos.' },
]

export const NEED_LABEL: Record<TemplateNeed, string> = {
  provider: 'AI provider', chat: 'Slack or Teams', slack: 'Slack', teams: 'Teams', github: 'GitHub', source: 'A source', tracker: 'An issue tracker',
}

export const TRIGGER_LABEL: Record<TriggerKind, string> = {
  mention: 'Mention', match: 'Message match', router: 'Router', schedule: 'Schedule', webhook: 'Webhook', watch: 'Watch',
}
