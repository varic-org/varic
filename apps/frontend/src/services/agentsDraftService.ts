// Create via AI: one chat turn that asks, checks what is connected and proposes an agent's setup.
import api from './axios'
import type { AgentRule, AgentSources, Approvals, PostChannel, TemplateNeed } from './agentsLocalTypes'
import type { TriggerConfig, TriggerKind } from './agentsTriggerTypes'

export interface DraftMessage { role: 'user' | 'assistant'; text: string }
export interface DraftTrigger { kind: TriggerKind; config: TriggerConfig }

/** A setting the AI left out is absent. */
export type AgentDraft = Partial<FullDraft>

interface FullDraft {
  name: string
  summary: string
  instructions: string
  tools: string[]
  repos: string[]
  sources: AgentSources
  posts_to: PostChannel[]
  network: boolean
  sandbox: boolean
  worktree: boolean
  approvals: Approvals
  effort: string
  model: string
  /** Whose model it is, when the server names it. */
  provider?: string
  rules: AgentRule[]
  /** The patterns of the person's Block rules they asked in the chat to remove: `rules` is without them. */
  unblock?: string[]
  triggers: DraftTrigger[]
}

export interface DraftQuestion {
  id: string
  text: string
  multi: boolean
  /** Answered in a picker: any of the connected repos (`options` only suggest), or one Slack channel. */
  kind?: 'repos' | 'channel'
  options: { id?: string; label: string; recommended: boolean; evidence: string }[]
}

export interface DraftNeed { kind: TemplateNeed; label: string; why: string }

export interface DraftTurn {
  text: string
  /** The reply as the model wrote it: sent back as the assistant's message on later turns. */
  raw: string
  questions: DraftQuestion[] | null
  draft: AgentDraft | null
  /** Only what is missing. */
  needs: DraftNeed[]
  /** An id for everything connected when it was answered. */
  connected: string[]
  problems: string[]
  model: string
}

interface DraftBody {
  project_id?: number
  workspace_id?: number
  agent_id: number
  model?: string
  /** The setup as it stands, typed name and instructions included. */
  form: Record<string, unknown> & { triggers: DraftTrigger[] }
}
export interface DraftTurnBody extends DraftBody { messages: DraftMessage[] }

// A slow model on the person's own server can take minutes: the server's own clock for one call
// there runs to 15 minutes (llm_core/budget.py TIMEOUT_MAX_S), so the client waits as long.
const TURN_TIMEOUT_MS = 900_000

export const agentsDraftService = {
  turn: (body: DraftTurnBody): Promise<DraftTurn> =>
    api.post('/api/agents/draft/turn/', body, { timeout: TURN_TIMEOUT_MS }).then(r => r.data),
  /** Which of these needs are still missing. No model is asked. */
  needs: (body: DraftBody & { needs: DraftNeed[] }): Promise<Pick<DraftTurn, 'needs' | 'connected'>> =>
    api.post('/api/agents/draft/needs/', body).then(r => r.data),
}
