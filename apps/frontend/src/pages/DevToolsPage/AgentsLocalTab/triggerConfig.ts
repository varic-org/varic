// What a trigger saves, and when it may be saved: one rule for every place that makes one.
import type { TriggerConfig, TriggerInput, TriggerKind } from '../../../services/agentsTriggerTypes'

/** How a schedule says when: days and a time, every N minutes, or a cron. */
export type ScheduleWhen = 'time' | 'repeat' | 'cron'

interface Draft { kind: TriggerKind; agentId: number; config: TriggerConfig; when: ScheduleWhen }

function kindConfig({ kind, config: c, when }: Draft): TriggerConfig {
  if (kind === 'schedule') return { tz: c.tz, prompt: c.prompt, continue: !!c.continue,
    ...(when === 'repeat' ? { every: c.every } : when === 'cron' ? { cron: c.cron?.trim() } : { days: c.days, time: c.time }) }
  if (kind === 'webhook') return { prompt: c.prompt }
  const slack = { channel_id: c.channel_id, channel_name: c.channel_name, skip_others: !!c.skip_others }
  if (kind === 'router') return { ...slack, routes: c.routes, ...(c.model ? { model: c.model } : {}) }
  return { ...slack, ...(kind === 'match' || kind === 'watch' ? { words: c.words?.map(w => w.trim()).filter(Boolean) } : {}),
    ...(kind === 'watch' ? { prompt: c.prompt, only_words: !!c.only_words } : {}) }
}

/** The body to save. A router belongs to its first route's agent. */
export function triggerBody(d: Draft): TriggerInput {
  return { agent_id: d.kind === 'router' ? d.config.routes?.[0]?.agent_id ?? d.agentId : d.agentId, kind: d.kind, enabled: true,
    config: { ...(d.config.approvals ? { approvals: d.config.approvals } : {}), ...kindConfig(d) } }
}

/** Ready to save: an agent runs it, a schedule says what and when, a Slack kind has Slack listening. */
export function triggerValid({ kind, agentId, config: c, when, slackReady }: Draft & { slackReady: boolean }): boolean {
  if (!agentId) return false
  if (kind === 'webhook') return true
  if (kind === 'schedule') return !!(c.tz && c.prompt?.trim() && (when === 'repeat' ? (c.every ?? 0) >= 5
    : when === 'cron' ? c.cron?.trim().split(/\s+/).length === 5 : c.days?.length && c.time))
  if (!slackReady || !c.channel_id) return false
  if (kind === 'router') return !!c.routes?.length && c.routes.every(r => r.name.trim())
  return (kind !== 'match' || !!c.words?.some(w => w.trim())) && (kind !== 'watch' || !!c.prompt?.trim())
}
