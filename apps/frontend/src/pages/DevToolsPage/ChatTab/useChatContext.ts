import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { devtoolsService } from '../../../services'
import type { ChatContext, ChatScope, ContextAction } from '../../../services/devtoolsService'
import type { CatalogModel } from '../../../components/modelCatalog'
import { shortModelName, withShortNames } from '../../../components/ModelPicker/shortName'
import { compressRefusal, preSendNote } from './contextMeter'

export const ESTIMATE_DELAY_MS = 300

interface Args {
  conversationId: string | null
  scope: ChatScope
  /** The conversation's own measure (transcript load, done frame). */
  context: ChatContext | null | undefined
  /** The model the next send runs on: the pick, else the resolved default. */
  picked: string
  streaming: boolean
  catalog: CatalogModel[]
  /** The transcript of the chat that was compressed reloads so the divider shows. */
  onCompressed: (conversationId: string) => void
}

/** A reading kept with the conversation it was taken for: a switch never shows it on another. */
interface Held<T> { conv: string; value: T }

/** The context the ring shows, re-measured against the picked model when it is not the
 *  conversation's own, plus Compress now. */
export function useChatContext({ conversationId, scope, context, picked, streaming, catalog, onCompressed }: Args) {
  const [estimate, setEstimate] = useState<Held<{ context: ChatContext; action: ContextAction }> | null>(null)
  const [compressed, setCompressed] = useState<Held<ChatContext> | null>(null)
  const [compressing, setCompressing] = useState(false)
  const [compressError, setCompressError] = useState<string | null>(null)
  const asked = useRef(0)
  const current = useRef(conversationId)
  current.current = conversationId

  // A newer measure replaces what Compress now said; the reload's interim null does not.
  useEffect(() => { if (context) setCompressed(null) }, [context])
  useEffect(() => { setEstimate(null); setCompressed(null); setCompressError(null); setCompressing(false) }, [conversationId])

  const mine = <T,>(held: Held<T> | null) => (held && held.conv === conversationId ? held.value : null)
  const own = mine(compressed) ?? context ?? null
  const differs = !!conversationId && !!own?.used && !!picked && picked !== own.model
  useEffect(() => {
    if (streaming) return
    const ask = ++asked.current
    if (!differs) { setEstimate(null); return }
    const t = setTimeout(() => {
      const conv = conversationId!
      devtoolsService.conversationContext(conv, picked, scope)
        .then(r => { if (ask === asked.current) setEstimate(r.context ? { conv, value: { context: r.context, action: r.action } } : null) })
        .catch(() => { if (ask === asked.current) setEstimate(null) })
    }, ESTIMATE_DELAY_MS)
    return () => clearTimeout(t)
  }, [differs, conversationId, picked, scope, streaming])

  const compress = useCallback((): Promise<boolean> => {
    if (!conversationId) return Promise.resolve(false)
    const conv = conversationId
    const here = () => current.current === conv  // moved to another chat meanwhile: not ours to show
    setCompressing(true)
    setCompressError(null)
    return devtoolsService.compressConversation(conv, scope)
      .then(r => {
        if (!here()) return false
        if ('refused' in r) { setCompressError(compressRefusal(r.refused)); return false }
        setCompressed({ conv, value: r.context }); onCompressed(conv); return true
      })
      .catch(() => { if (here()) setCompressError(compressRefusal(null)); return false })
      .finally(() => { if (here()) setCompressing(false) })
  }, [conversationId, scope, onCompressed])

  const guess = mine(estimate)
  const shown = guess && own && guess.context.model === picked ? guess : null
  const rows = useMemo(() => withShortNames(catalog), [catalog])
  // The name the picker shows for the model; never its raw id.
  const nameOf = (c: ChatContext) => c.model_label || rows.find(m => m.id === c.model)?.name || shortModelName(c.model)
  const named = (c: ChatContext) => ({ name: nameOf(c), window: c.window ?? rows.find(m => m.id === c.model)?.context_window ?? null })
  const note = shown && own && !streaming ? preSendNote(shown.action, named(own), named(shown.context)) : null
  const view = shown?.context ?? own

  return {
    context: view,
    modelName: view ? nameOf(view) : '',
    real: own,
    action: shown?.action ?? 'none' as ContextAction,
    note,
    compress,
    compressing,
    compressError,
  }
}
