// A setup in progress, kept for this window's session: the agent being set up, its Create via AI
// chat and its unsaved name and instructions. A reload, another tab or another agent comes back to
// it; only a save, Cancel or deleting the agent clears it. And whether anyone worked on it.
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentPick } from '../agentModels'
import type { Channels, Made } from './applyDraft'
import type { AiMessage, FormValues } from './useAiCreate'

export interface Saved {
  /** The agent as it was made, the model Varic picked for it included. */
  asMade: LocalAgent
  messages: AiMessage[]
  model: { pick: AgentPick; id: string }
  applied: number | null
  /** The channels picked for draft triggers, by `slackTriggers` key. */
  channels: Channels
  made: Made[]
  /** The triggers Create via AI added, by id: off until Save and start. */
  waiting: number[]
  /** The instructions the last apply wrote: while the form still has them they are not the person's. */
  aiWrote: string
  form: FormValues
  /** A setting was changed by hand, on its way to the server or there. */
  changed: boolean
  /** Written in the chat's box, not sent. */
  typing: string
  open: boolean
}

const SETUP = 'varic.agents.setup'
const key = (agentId: number) => `varic.agents.ai.${agentId}`
// Seen by every window, where the rest is this window's own.
const workKey = (agentId: number) => `varic.agents.work.${agentId}`

// What the storage refused (full or off), until the page goes.
const held = new Map<number, Partial<Saved>>()

export function readSaved(agentId: number): Partial<Saved> {
  const kept = held.get(agentId)
  if (kept) return kept
  try { return JSON.parse(sessionStorage.getItem(key(agentId)) ?? '{}') as Partial<Saved> } catch { return {} }
}

/** Its setup was left open: opening the agent comes back to it. */
export function hasSaved(agentId: number): boolean {
  try { return held.has(agentId) || sessionStorage.getItem(key(agentId)) !== null } catch { return false }
}

export function writeSaved(agentId: number, patch: Partial<Saved>) {
  const next = { ...readSaved(agentId), ...patch }
  if (hasWork(next)) try { localStorage.setItem(workKey(agentId), '1') } catch { /* storage off */ }
  try { sessionStorage.setItem(key(agentId), JSON.stringify(next)); held.delete(agentId) } catch {
    held.set(agentId, next)
    // An old copy without this work would read as an agent nobody touched.
    try { sessionStorage.removeItem(key(agentId)) } catch { /* storage off */ }
  }
}

/** The model Varic picked for a new agent is part of how it was made, not somebody's choice. */
export function prefilled(agentId: number, patch: Partial<LocalAgent>) {
  const { asMade } = readSaved(agentId)
  if (asMade) writeSaved(agentId, { asMade: { ...asMade, ...patch } })
}

export function clearSaved(agentId: number) {
  held.delete(agentId)
  try { sessionStorage.removeItem(key(agentId)); localStorage.removeItem(workKey(agentId)) } catch { /* storage off */ }
}

/** The agent whose setup is open, or null. */
export function readSetup(): number | null {
  try { return Number(sessionStorage.getItem(SETUP)) || null } catch { return null }
}

export function writeSetup(agentId: number | null) {
  try {
    if (agentId === null) sessionStorage.removeItem(SETUP)
    else sessionStorage.setItem(SETUP, String(agentId))
  } catch { /* storage off */ }
}

/** A person's work the server may not have: a setting changed, a chat, a message not sent, or a name
 *  or instructions not saved. */
export const hasWork = ({ asMade, changed, messages, typing, form }: Partial<Saved>): boolean => !!changed || !!messages?.length || !!typing?.trim()
  || (!!asMade && !!form && (form.name !== asMade.name || form.instructions !== asMade.instructions))

/** Somebody worked on it, in this window or another one. One that cannot be told counts as work. */
export function workedOn(agentId: number): boolean {
  if (hasWork(readSaved(agentId))) return true
  try { return localStorage.getItem(workKey(agentId)) !== null } catch { return true }
}
