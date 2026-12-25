export type TriggerKind = 'schedule' | 'mention' | 'match' | 'router' | 'webhook' | 'watch'
/** What a GitHub trigger listens to: a pull request or issue opened, a label added, its own review asked for, or a push to main. */
export type GitHubEvent = 'pull_request' | 'labeled' | 'review_requested' | 'issues' | 'push'
/** Which path answered a router Try: a Decisions API, a chat model as the project's decision model, the trigger's own model, or the agent's fast model. */
export type RouterVia = 'openrouter-decisions' | 'openai-decisions' | 'chat-model' | 'router-model' | 'fallback'
export interface RouterRoute { name: string; description?: string; agent_id: number }
export interface TriggerConfig {
  /** Approvals for the runs this trigger starts; absent = the agent's own setting. */
  approvals?: 'ask' | 'auto' | 'all'
  /** A watch: only messages with `words` reach the agent (off: every message does). */
  only_words?: boolean
  /** A watch: each new message starts a chat of its own (off: the channel is one chat). */
  own_chats?: boolean
  /** A match or a watch: it posts nothing in the thread, unless someone there @mentions it. */
  quiet?: boolean
  /** Slack: a thread reply that opens by @mentioning someone else never reaches the agent. */
  skip_others?: boolean
  /** Anywhere (`channel_id` '*'): only this chat app hears it, e.g. 'teams'; absent = every app. */
  app?: string
  /** A schedule's runs go on in one chat, each seeing the last. */
  continue?: boolean
  routes?: RouterRoute[]
  /** The router's classifier model; empty = the first route's agent's fastest. */
  model?: string
  days?: string[]
  /** Once, at this ISO time (a job an agent set with schedule_run). */
  at?: string
  /** A job's check: it runs only when what this reads changes. */
  check?: { github?: string; url?: string }
  /** Repeat every N minutes (5 or more) instead of days + time. */
  every?: number
  /** A five-field cron (minute hour day month weekday) instead of days + time. */
  cron?: string
  time?: string
  tz?: string
  prompt?: string
  channel_id?: string
  channel_name?: string
  words?: string[]
  /** A webhook that runs only for this GitHub event in this repo (owner/name). */
  github?: { event: GitHubEvent; repo: string; label?: string }
}
export interface TriggerInput {
  agent_id: number
  kind: TriggerKind
  config: TriggerConfig
  enabled: boolean
}
export interface AgentTrigger extends TriggerInput {
  id: number
  /** A new webhook's URL — only in the create response (it is shown once). */
  url?: string
  /** A webhook: the fields its prompt takes, which Run with… asks for. */
  fields?: string[]
  agent_name: string
  last_fired_at: string | null
  next_fire_at: string | null
  created_at: string
}
export interface TriggerFire {
  turn_id: number
  /** null once its trigger is deleted. */
  trigger_id: number | null
  agent_id: number
  agent_name: string
  kind: TriggerKind | null
  origin: string
  status: string
  started_at: string
  ended_at: string | null
}
/** Which Slack connection: the server's (`cloud`, always on, Cloud agents) or the desktop app's
 *  own (`computer`, while the app is open, This computer agents). The backend you ask decides. */
export type SlackKind = 'cloud' | 'computer'
export interface SlackConnection {
  kind: SlackKind
  /** "Add to Slack" is set up on this server (Cloud only). */
  oauth_available: boolean
  /** A row exists (its grant may have ended: then `listening` is false and `reason` says so). */
  connected: boolean
  /** Slack's events really reach the agents now. */
  listening: boolean
  /** Why not, in words; '' when listening. */
  reason: string
  team: string
  /** Saved and not yet heard from: its listener is still opening -- not a fault. */
  connecting?: boolean
  bot_user: string
  /** `own`: your own app (both tokens, Socket Mode); `varic`: Add to Slack; `bot_only`: a bot
   *  token alone, which nothing hears for. */
  via: '' | 'own' | 'varic' | 'bot_only'
  approvers: string[]
  channels: { id: string; name: string }[]
  /** Channels a trigger names that the bot is not in. */
  missing_read_scopes?: string[]
  /** Recent Slack permission failures, one line each: `method: error (what to do)`. */
  read_errors?: string[]
  missing_channels?: { id: string; name: string }[]
  /** Set when this project uses the Slack another project in its workspace connected. */
  shared_from?: string
  /** The Slack app it is (one app, one listener). */
  app_id?: string
  /** When Slack last reached it (ISO), '' before it has. */
  heard_at?: string
}
/** A save Slack refused: which part to fix, and Slack's own word. */
export interface SlackRefusal {
  detail: string
  code: 'bot_token' | 'app_token' | 'scopes' | 'taken' | 'app_taken' | 'other_team'
  slack: string
  missing: string[]
}
/** The workspace's own Microsoft Teams bot (Team workspaces only). Waiting until Teams has really
 *  reached this server, then Listening, or Not listening with `reason`. */
export interface TeamsConnection {
  /** The messaging endpoint to paste into the Azure Bot. */
  endpoint: string
  /** This server can have Teams; false on a personal workspace (`unavailable_reason` says why). */
  available: boolean
  unavailable_reason: string
  connected: boolean
  listening: boolean
  /** Saved, and Teams has not reached this server yet -- not a fault. */
  waiting: boolean
  /** Why not listening, in words; '' when listening. */
  reason: string
  /** The reason's stable name: `channel_access_blocked` (the tenant blocks channel read; the fix
   *  is the Teams admin's), `waiting`, `reconnect`, or '' when listening. */
  code: '' | 'waiting' | 'channel_access_blocked' | 'reconnect'
  app_id: string
  tenant_id: string
  bot_name: string
  /** The teams the bot was added to. A team's id is also its General channel's. Asked with
   *  `channels`, each lists its channels. */
  teams: { id: string; name: string; channels?: { id: string; name: string }[] }[]
  heard_at: string
}
/** A save Microsoft (or its shape) refused: which part to fix, and Microsoft's own word. */
export interface TeamsRefusal {
  detail: string
  code: 'app_id' | 'tenant_id' | 'secret' | 'taken' | 'other_tenant' | 'workspace'
  microsoft: string
}
