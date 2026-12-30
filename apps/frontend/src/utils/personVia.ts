const VIA: Record<string, string> = { slack: 'Slack', teams: 'Teams', github: 'GitHub', webhook: 'Webhook' }

/** The channel an outside person asked from, as a label: Slack, Teams, GitHub, Webhook. */
export function viaLabel(via: string): string {
  return VIA[via] ?? (via ? via[0].toUpperCase() + via.slice(1) : '')
}
