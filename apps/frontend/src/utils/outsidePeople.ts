import type { OutsideAccess, OutsideLinkedFilter, OutsidePerson, WorkspaceMember } from '../services/devtoolsService/projectTypes'
import { viaLabel } from './personVia'

/** What a row calls the person: their name, else their email, else as the server's label does ("Slack user"). */
export const personName = (p: Pick<OutsidePerson, 'name' | 'email' | 'via'>) =>
  p.name || p.email || `${viaLabel(p.via)} user`

/** Who a person can be linked to: active members, the one whose email matches first, then by name. */
export function linkCandidates(members: WorkspaceMember[], email: string): WorkspaceMember[] {
  const match = (m: WorkspaceMember) => !!email && m.email.toLowerCase() === email.toLowerCase()
  return members
    .filter(m => m.status === 'active')
    .sort((a, b) => Number(match(b)) - Number(match(a)) || a.username.localeCompare(b.username))
}

/** The empty list's words, by what was asked for. */
export function emptyCopy(q: string, linked: OutsideLinkedFilter): { title: string; description: string } {
  if (q) return { title: `No one matches “${q}”.`, description: 'Try another name or email.' }
  if (linked === 'no') return {
    title: 'Everyone here has a Varic account.',
    description: "People who asked an agent and aren't linked to a member show up here.",
  }
  if (linked === 'yes') return {
    title: 'Nobody is linked yet.',
    description: 'Link someone to a member so their runs count under that member.',
  }
  return {
    title: 'Nobody outside Varic has asked an agent yet.',
    description: 'When someone starts an agent from Slack, Teams, GitHub or a webhook, they show up here.',
  }
}

const GAP: Record<string, string> = {
  slack: "Slack can't share emails yet — reinstall the Slack app, or members can't be recognised.",
  teams: "Teams can't share emails yet — add the Varic app to Teams again, or members can't be recognised.",
}

/** Why members may not be recognised, one line per chat app; only when members only is chosen. */
export const emailGapLines = (access: OutsideAccess, gaps: string[]): string[] =>
  access === 'members' ? gaps.filter(g => GAP[g]).map(g => GAP[g]) : []
