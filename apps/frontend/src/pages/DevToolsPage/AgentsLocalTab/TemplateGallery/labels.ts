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

/** A ready-made agent's job in two short lines, for its tile on Home; its set-up page has the full blurb. */
const TILE_LINE: Record<string, string> = {
  'slack-helper': 'Answers questions about your code in a Slack channel.',
  'teams-helper': 'Answers questions about your code in Microsoft Teams.',
  'release-notes': 'Writes release notes every Monday from merged PRs.',
  'pr-reviewer': 'Reviews each pull request. Posts once you allow it.',
}
export const tileLine = (t: { key: string; blurb: string }) => TILE_LINE[t.key] ?? t.blurb
