// The panel's composer, the chats' card: the message, then the model picker and Send. Starts on the
// model chat opens on here (the harness's `chat_default_model`), else the first one ready.
import { useEffect, useState } from 'react'
import type { RefObject } from 'react'
import { Button, Flex, Textarea } from '@varic/ui'
import { SendHorizontal } from '@varic/ui/icons'
import { ModelPicker } from '../../../../components/ModelPicker'
import { UNTESTED } from '../../../../components/ModelPicker/catalog'
import { splitTyped, typedModelId } from '../../../../components/ModelPicker/typedId'
import { devtoolsService } from '../../../../services'
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import { useAgentModelPicker } from '../agentModels'
import { agentScope } from '../agentScope'
import type { AiCreateChat } from './useAiCreate'

interface ComposerProps {
  chat: AiCreateChat
  agent: LocalAgent
  placeholder: string
  inputRef: RefObject<HTMLTextAreaElement>
}

export function Composer({ chat, agent, placeholder, inputRef }: ComposerProps) {
  const { typing: text, setTyping: setText } = chat
  const [fallback, setFallback] = useState<string | null>(null)
  const { pick } = chat.model
  const picker = useAgentModelPicker({ scope: agentScope(agent), projectId: agent.project_id, workspaceId: agent.workspace_id ?? null,
    value: pick, disabled: chat.busy, onChange: p => chat.setModel({ pick: p, id: idOf(p.provider, p.model) }) })
  // The id the server knows it by. A gateway's or a typed model has no row: its provider goes with it.
  const idOf = (provider: string, model: string) =>
    picker.models.find(m => m.provider === provider && (m.id === model || m.id === `${provider}/${model}`))?.id
      ?? (provider && model ? typedModelId(provider, model) : model)
  useEffect(() => {
    let live = true
    devtoolsService.listHarnesses(agent.project_id, agent.workspace_id ?? null)
      .then(h => { if (live) setFallback(h.chat_default_model ?? '') }).catch(() => { if (live) setFallback('') })
    return () => { live = false }
  }, [agent.project_id, agent.workspace_id])
  const rows = picker.models
  useEffect(() => {
    if (!rows.length) return
    if (pick.model) {
      const id = idOf(pick.provider, pick.model)
      if (id !== chat.model.id) chat.setModel({ pick, id })
      return
    }
    if (fallback === null) return
    const ready = (p: string) => !picker.connectedProviders || picker.connectedProviders.includes(p)
    const set = rows.find(m => m.id === fallback && ready(m.provider))
    const typed = set ? null : splitTyped(fallback)
    if (typed && ready(typed.provider)) {
      chat.setModel({ pick: { provider: typed.provider, model: typed.id, effort: '' }, id: fallback })
      return
    }
    const row = set ?? rows.find(m => ready(m.provider) && !m.capabilities.includes(UNTESTED))
    if (!row) return
    const own = row.id.startsWith(`${row.provider}/`) ? row.id.slice(row.provider.length + 1) : row.id
    chat.setModel({ pick: { provider: row.provider, model: own, effort: '' }, id: row.id })
  }, [pick.provider, pick.model, chat.model.id, fallback, rows, picker.connectedProviders])
  const send = () => {
    if (chat.busy || !text.trim()) return
    chat.send(text.trim())
    setText('')
  }
  return <Flex direction="column" borderWidth="1px" borderRadius="10px" overflow="hidden" bg="bg.canvas" borderColor="border.default"
    _focusWithin={{ borderColor: 'accent.solid', boxShadow: 'focus' }} transition="border-color 0.15s, box-shadow 0.15s">
    <Textarea ref={inputRef} rows={2} border="none" borderRadius={0} bg="transparent" resize="none" minH="56px" maxH="140px" overflowY="auto"
      p="11px 14px 8px 14px" fontSize="14px" lineHeight="1.55" _focusVisible={{ borderColor: 'transparent', boxShadow: 'none' }}
      value={text} disabled={chat.busy} aria-label="Message" placeholder={placeholder} onChange={e => setText(e.target.value)}
      onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }} />
    <Flex align="center" gap="6px" px="10px" py="6px" minH="46px">
      <ModelPicker {...picker} />
      <Button ml="auto" w="34px" h="34px" minW="34px" p="0" borderRadius="10px" flexShrink={0} disabled={chat.busy || !text.trim()}
        onClick={send} aria-label="Send message" title="Send message"
        _disabled={{ bg: 'bg.subtle', color: 'fg.muted', borderColor: 'border.default', opacity: 1, cursor: 'not-allowed' }}>
        <SendHorizontal size={17} /></Button>
    </Flex>
  </Flex>
}
