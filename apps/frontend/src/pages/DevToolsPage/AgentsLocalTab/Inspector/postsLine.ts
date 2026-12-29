// Where an agent posts without asking, in words.
import type { Approvals, PostChannel } from '../../../../services/agentsLocalTypes'

/** "#alerts" in Slack, "Ops › Alerts" in Teams. */
export const postsLine = (p: PostChannel) => p.app === 'slack' ? `#${p.name || p.id}` : p.name || p.id

/** What happens in the listed channels, and in every other one. */
export function postsSaid(channels: number, approvals: Approvals = 'ask'): string {
  if (approvals === 'all') return 'It posts in any channel without asking, because Before risky steps is set to Allow all.'
  const other = approvals === 'auto' ? 'Anywhere else, the decision model lets routine posts through and asks you about the rest.' : 'Anywhere else, it asks you first.'
  return `${channels ? 'It posts here without asking.' : 'Pick Slack or Teams channels it can post in without asking.'} ${other}`
}
