// The Create via AI chat of one agent's setup: kept here, above the panel, so closing the panel
// keeps the conversation. Sends each turn with the setup as it stands, and applies a draft.
import { useCallback, useEffect, useRef, useState } from 'react'
import { agentsDraftService as draftService } from '../../../../services/agentsDraftService'
import type { DraftTrigger, DraftTurn } from '../../../../services/agentsDraftService'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import { agentsTriggerService as triggerService } from '../../../../services/agentsTriggerService'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { extractError } from '../../../../utils/apiError'
import { triggerLabel } from '../triggerPresentation'
import type { AgentPick } from '../agentModels'
import { applyDraft, changedSections, formOf, inChannel, placed, same } from './applyDraft'
import type { Channels, Made } from './applyDraft'
import { recent } from './recent'
import { readSaved, writeSaved } from './saved'

export type AiMessage =
  | { role: 'user'; text: string; shown: string; hidden?: boolean }
  | { role: 'assistant'; text: string; reply: DraftTurn }

export interface FormValues { name: string; instructions: string }

interface Args {
  agent: LocalAgent
  triggers: AgentTrigger[] | null
  /** What the setup's center holds now, typed but unsaved included. */
  form: () => FormValues
  onSaved: (agent: LocalAgent) => void
  onTriggersChanged: () => Promise<void> | void
  /** Puts the applied name and instructions into the center. */
  onFill: (values: Partial<FormValues>) => void
  /** The inspector sections an apply changed. */
  onFilled: (sections: string[]) => void
  /** Kept for the session (`saved.ts`): only an agent being set up. */
  kept: boolean
}

export const NO_REPLY = 'Couldn’t get a reply. Your message is kept.'
export const TIMED_OUT = 'The AI took too long to answer and the request timed out. Your message is kept: try again, or pick a faster model.'
export const CHECK_AGAIN = 'I connected what you asked for. Check again what is connected.'
export const NOTHING_NEW = 'Nothing new is connected yet.'
export const LOST = 'You left before the AI answered. Your message is kept.'

const timedOut = (e: unknown) => {
  const err = e as { code?: string; response?: { status?: number } }
  return err.code === 'ECONNABORTED' || err.code === 'ETIMEDOUT' || err.response?.status === 504
}

export function useAiCreate({ agent, triggers, form, onSaved, onTriggersChanged, onFill, onFilled, kept }: Args) {
  const [saved] = useState(() => kept ? readSaved(agent.id) : {})
  const [messages, setMessages] = useState<AiMessage[]>(saved.messages ?? [])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(saved.messages?.[saved.messages.length - 1]?.role === 'user' ? LOST : '')
  const [model, setModel] = useState<{ pick: AgentPick; id: string }>(saved.model ?? { pick: { provider: '', model: '', effort: '' }, id: '' })
  const [applied, setApplied] = useState<number | null>(saved.applied ?? null)
  const [applying, setApplying] = useState(false)
  // What applying draft `index` came to: why it failed, and the new webhooks' URLs, shown once and
  // so never kept. The next turn clears it.
  const [outcome, setOutcome] = useState<{ index: number; error: string; hooks: string[] } | null>(null)
  const [checking, setChecking] = useState(false)
  const [checkNote, setCheckNote] = useState('')
  const [channels, setChannels] = useState<Channels>(saved.channels ?? {})
  // The triggers applies made, which the next apply replaces.
  const [made, setMade] = useState<Made[]>(saved.made ?? [])
  // Every trigger it added, one changed by hand since too: off until Save and start.
  const [waiting, setWaiting] = useState<number[]>(saved.waiting ?? [])
  // New webhooks' URLs by trigger, until the next turn: an Apply tried again still shows them.
  const urls = useRef(new Map<number, string>())
  // Written in the box, not sent.
  const [typing, setTyping] = useState(saved.typing ?? '')
  const live = useRef<AiMessage[]>(messages)
  useEffect(() => { if (kept) writeSaved(agent.id, { messages, model, applied, channels, made, waiting, typing }) }, [agent.id, kept, messages, model, applied, channels, made, waiting, typing])

  /** Its triggers as the server has them now: one just changed by hand is never taken for the AI's. */
  const triggersNow = async () => (await triggerService.list(agent.workspace_id)).filter(t => t.agent_id === agent.id || t.config.routes?.some(r => r.agent_id === agent.id))

  const current = () => (triggers ?? []).map(t => ({ id: t.id, kind: t.kind, config: t.config }))

  /** Where the agent would run and its setup as it stands, as every draft call sends them. */
  const body = () => ({
    ...(agent.project_id ? { project_id: agent.project_id } : agent.workspace_id ? { workspace_id: agent.workspace_id } : {}),
    agent_id: agent.id, ...(model.id ? { model: model.id } : {}), form: { ...formOf(agent), ...form(), triggers: current().map(({ kind, config }) => ({ kind, config })) },
  })

  const ask = useCallback(async (list: AiMessage[]) => {
    setBusy(true)
    setError('')
    setOutcome(null)
    urls.current.clear()
    setCheckNote('')
    try {
      const reply = await draftService.turn({
        ...body(),
        messages: recent(list),
      })
      const next: AiMessage[] = [...list, { role: 'assistant', text: reply.raw || reply.text, reply }]
      live.current = next
      setMessages(next)
    } catch (e) { setError(timedOut(e) ? TIMED_OUT : extractError(e, NO_REPLY)) }
    finally { setBusy(false) }
  }, [agent, triggers, model.id, form])

  /** `shown`: how it reads in the chat (an answer's labels); `hidden`: not drawn at all. The last
   *  message sent again before it got a reply is asked again, not added twice. */
  const send = useCallback((text: string, shown = text, hidden = false) => {
    if (busy || !text.trim()) return
    const last = live.current[live.current.length - 1]
    const list: AiMessage[] = last?.role === 'user' && last.text === text ? live.current
      : [...live.current, { role: 'user', text, shown, hidden }]
    live.current = list
    setMessages(list)
    void ask(list)
  }, [busy, ask])

  /** Asks again for the last message's reply; an unreadable reply is dropped first. */
  const retry = useCallback(() => {
    if (busy) return
    const list = live.current[live.current.length - 1]?.role === 'assistant' ? live.current.slice(0, -1) : live.current
    live.current = list
    setMessages(list)
    void ask(list)
  }, [busy, ask])

  /** Reads again what is connected, without a model. Only when something changed is the AI asked to go
   *  on with it, and never over questions still waiting for an answer or a setup already applied. */
  const recheck = useCallback(async () => {
    const at = live.current.length - 1, m = live.current[at]
    if (busy || checking || m?.role !== 'assistant') return
    setChecking(true)
    setCheckNote('')
    try {
      const got = await draftService.needs({ ...body(), needs: m.reply.needs })
      if (live.current[at] !== m || live.current.length !== at + 1) return
      if (JSON.stringify([got.needs, got.connected]) === JSON.stringify([m.reply.needs, m.reply.connected])) { setCheckNote(NOTHING_NEW); return }
      const list: AiMessage[] = [...live.current.slice(0, -1), { ...m, reply: { ...m.reply, ...got } }]
      live.current = list
      setMessages(list)
      if (!m.reply.questions?.length && applied !== at) send(CHECK_AGAIN, CHECK_AGAIN, true)
    } catch (e) { setCheckNote(extractError(e, 'Couldn’t check. Try again.')) }
    finally { setChecking(false) }
  }, [busy, checking, applied, agent, triggers, model.id, form, send])

  const apply = useCallback(async (index: number, keepInstructions: boolean) => {
    const m = live.current[index]
    if (m?.role !== 'assistant' || !m.reply.draft || !triggers) return
    const draft = placed(m.reply.draft, channels)
    const { patch } = applyDraft(draft, agent, triggers, keepInstructions, made)
    setApplying(true)
    setOutcome(null)
    const end = (error = '') => setOutcome({ index, error, hooks: [...urls.current.values()] })
    try {
      try { onSaved(await service.updateAgent(agent.id, patch)) }
      catch (e) { end(`Couldn’t save the setup: ${extractError(e, 'try again.')}`); return }
      // Filled in before the triggers, which may fail: a save of the form must hold what was applied.
      onFill({ ...(patch.name ? { name: patch.name } : {}), ...(patch.instructions ? { instructions: patch.instructions } : {}) })
      onFilled(changedSections(agent, patch, 0))
      let mine = made
      let step = 'read its triggers'
      let touched = 0
      try {
        const plan = applyDraft(draft, agent, await triggersNow(), keepInstructions, made)
        const add = plan.triggers
        mine = [...plan.keep, ...plan.remove]
        touched = add.length + plan.remove.length
        step = 'take back the trigger it added before'
        for (const old of plan.remove) {
          await triggerService.remove(old.id)
          mine = mine.filter(x => x !== old)
          setWaiting(w => w.filter(id => id !== old.id))
          urls.current.delete(old.id)
        }
        for (const t of add) {
          step = `add its ${triggerLabel({ ...t, id: 0 } as AgentTrigger)} trigger`
          const got = await triggerService.create(t)
          mine = [...mine, { id: got.id, kind: got.kind, config: got.config, asked: t.config }]
          setMade(mine)
          setWaiting(w => [...w, got.id])
          if (got.url) urls.current.set(got.id, got.url)
        }
      } catch (e) { end(`Settings saved, but couldn’t ${step}: ${extractError(e, 'try again.')}`); return }
      finally {
        setMade(mine)
        if (touched) { await onTriggersChanged(); onFilled(changedSections(agent, patch, touched)) }
      }
      setApplied(index)
      end()
    } finally { setApplying(false) }
  }, [agent, triggers, made, channels, onSaved, onTriggersChanged, onFill, onFilled])

  /** The channel for draft `index`'s Slack trigger `key`. On a draft already applied it adds the
   *  trigger at once, as one of the AI's. */
  const adding = useRef(false)
  const pickChannel = useCallback(async (index: number, key: string, trigger: DraftTrigger, channel: { id: string; name: string }) => {
    if (!channel.id || adding.current || (applied === index && !triggers)) return
    const keep = () => setChannels(c => ({ ...c, [key]: channel }))
    if (applied !== index) { keep(); return }
    const { kind, config } = inChannel(trigger, channel)
    adding.current = true
    setApplying(true)
    setOutcome(o => o && { ...o, error: '' })
    try {
      if ((await triggersNow()).some(t => t.kind === kind && same(t.config, config))) { keep(); return }
      const got = await triggerService.create({ agent_id: agent.id, kind, config, enabled: false })
      setMade(m => [...m, { id: got.id, kind: got.kind, config: got.config, asked: config }])
      setWaiting(w => [...w, got.id])
      keep()
      await onTriggersChanged()
      onFilled(['Starts when'])
    } catch (e) { setOutcome(o => ({ index, hooks: o?.hooks ?? [], error: `Couldn’t add its Slack trigger: ${extractError(e, 'try again.')}` })) }
    finally { adding.current = false; setApplying(false) }
  }, [agent, triggers, applied, onTriggersChanged, onFilled])

  return { triggers, made, typing, setTyping, messages, busy, error, send, retry, model, setModel, apply, applied, applying, outcome, channels, pickChannel, recheck, checking, checkNote }
}

export type AiCreateChat = ReturnType<typeof useAiCreate>
