// What the inspector says about an agent, in words, from its settings alone.
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import { EXTENSION_STARTS, isExtensionBuilder } from '../extensionBuilder'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { ISSUE_TOOLS, TOOL_GROUPS } from '../agentOptions'
import { triggerLabel } from '../triggerPresentation'
import { proactiveLabel } from '../proactiveSchedule'

type Agent = Pick<LocalAgent, 'tools' | 'network' | 'sandbox' | 'worktree' | 'project_id' | 'proactive' | 'proactive_tz' | 'sources'>
  & Partial<Pick<LocalAgent, 'repos'>>

const VERB: Record<string, string> = { 'Read files': 'read', Search: 'search' }
const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1)
const list = (xs: string[]) => xs.length > 1 ? `${xs.slice(0, -1).join(', ')} and ${xs[xs.length - 1]}` : xs[0] ?? ''

/** "Starts every weekday at 09:00 and on @varic in #eng." — the triggers that are on. */
export function startsLine(agent: Agent, triggers: AgentTrigger[], bot = 'varic'): string {
  const on = triggers.filter(t => t.enabled).map(t => t.kind === 'schedule' ? lower(triggerLabel(t, bot)) : `on ${triggerLabel(t, bot)}`)
  if (agent.proactive) on.push(`on its scheduled check (${proactiveLabel(agent.proactive, agent.proactive_tz)})`)
  if (isExtensionBuilder(agent)) return `Starts when ${list([EXTENSION_STARTS, ...on, 'when you message it'])}.`
  return on.length ? `Starts ${list(on)}.` : 'Starts only when you message it.'
}

/** "Can read, search and edit files, with internet, in a sandbox." Everything that writes or acts
 *  is named, by any one of its tools; web, which only reads, is said beside the internet. */
export function canLine(agent: Agent): string {
  const has = (...tools: string[]) => tools.some(t => agent.tools.includes(t))
  const can = TOOL_GROUPS.filter(g => g.risky ? has(...g.tools) : g.tools.every(t => agent.tools.includes(t))).map(g => VERB[g.label] ?? lower(g.label))
  if (has('powershell') && !has('bash')) can.push('run commands')
  if (has('browser') && agent.sandbox) can.push('use a web browser')
  if (has(...ISSUE_TOOLS.tools)) can.push('create tickets', 'open pull requests')
  if (agent.repos?.length) can.push('change its GitHub repos')
  if (!can.length) return 'Can not touch any files.'
  const net = !agent.network ? ', no internet' : agent.tools.includes('web') ? ', with internet and web search' : ', with internet'
  return `Can ${list(can)}${net}${agent.sandbox ? ', in a sandbox.' : ', not sandboxed.'}`
}

export function sourcesLine(s: LocalAgent['sources']): string {
  if (s.ids === null) return `Every source, and those connected later${s.change.length ? ' · some read and write' : ''}`
  if (!s.ids.length) return 'None'
  return `${s.ids.length} ticked${s.change.length ? ' · some read and write' : ' · read only'}`
}

const END = /[.:!?;]$/
/** Markdown read as one plain paragraph, for a clamped preview: headings end in ":", list items
 *  in ".", emphasis, code ticks and link targets dropped, fences skipped. */
export function plainText(md: string): string {
  let fenced = false
  const out: string[] = []
  for (const raw of md.split('\n')) {
    const line = raw.trim()
    if (line.startsWith('```')) { fenced = !fenced; continue }
    if (fenced || !line) continue
    const heading = /^#{1,6}\s+(.*)$/.exec(line)
    const item = /^(?:[-*+]|\d+[.)])\s+/.test(line)
    const text = (heading ? heading[1] : line).replace(/^>\s?/, '').replace(/^[-*+]\s+/, '')
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/\*\*|__|~~|`/g, '')
      .replace(/(^|[\s(])[*_](\S(?:.*?\S)?)[*_](?=[\s).,:;!?]|$)/g, '$1$2').trim()
    if (text) out.push(heading && !END.test(text) ? `${text}:` : item && !END.test(text) ? `${text}.` : text)
  }
  return out.join(' ')
}
