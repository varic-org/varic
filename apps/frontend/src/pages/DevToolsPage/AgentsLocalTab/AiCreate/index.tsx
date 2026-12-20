// Create via AI: a chat beside a new agent's setup that asks what the agent should do, checks what
// is connected and fills in the form. A column of its own, so the form and the inspector stay in view.
import { useEffect, useRef } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { X } from '@varic/ui/icons'
import type { LocalAgent } from '../../../../services/agentsLocalTypes'
import { agentScope } from '../agentScope'
import type { Runs } from '../agentScope'
import { Composer } from './Composer'
import { Intro } from './Intro'
import { Messages } from './Messages'
import type { AiCreateChat } from './useAiCreate'

export const AI_PANEL_ID = 'agent-ai-create'

interface AiCreateProps {
  chat: AiCreateChat
  agent: LocalAgent
  runs: Runs
  typed: () => boolean
  onClose: () => void
}

export function AiCreate({ chat, agent, runs, typed, onClose }: AiCreateProps) {
  const input = useRef<HTMLTextAreaElement>(null)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { input.current?.focus() }, [])
  useEffect(() => { end.current?.scrollIntoView?.({ block: 'end' }) }, [chat.messages.length, chat.busy, chat.applied])
  const last = chat.messages[chat.messages.length - 1]
  const asking = last?.role === 'assistant' && !!last.reply.questions?.length
  return <Flex as="aside" id={AI_PANEL_ID} aria-label="Create via AI" direction="column" w="400px" maxW="100%" flexShrink={0} minH="0"
    borderLeftWidth="1px" borderColor="border.default" bg="bg.canvas" onKeyDown={e => {
      // A popover or dialog opened from the panel (the model picker, Connect) is portaled out of
      // it: its Escape closes only itself.
      const popup = e.currentTarget.querySelector('[aria-expanded="true"]')
      if (e.key !== 'Escape' || e.defaultPrevented || popup || !e.currentTarget.contains(e.target as Node)) return
      e.stopPropagation(); onClose()
    }}>
    <Flex align="center" gap="8px" h="52px" px="16px" flexShrink={0} borderBottomWidth="1px" borderColor="border.subtle">
      <Text as="h2" flex="1" fontSize="14px" fontWeight={600}>Create via AI</Text>
      <Button size="sm" variant="ghost" w="30px" h="30px" minW="30px" p="0" aria-label="Close" onClick={onClose}><X size={16} /></Button>
    </Flex>
    <Box role="log" aria-live="polite" aria-label="Conversation" position="relative" flex="1" minH="0" overflowY="auto" px="16px" py="16px">
      {chat.messages.length ? <Messages chat={chat} scope={agentScope(agent)} agent={agent} runs={runs} typed={typed} />
        : <Intro disabled={chat.busy} onPick={t => chat.send(t)} />}
      {chat.applied !== null && <Text position="absolute" w="1px" h="1px" overflow="hidden" css={{ clip: 'rect(0 0 0 0)' }}>Applied to the form</Text>}
      <div ref={end} />
    </Box>
    <Box px="12px" pb="12px" pt="4px" flexShrink={0}>
      <Composer chat={chat} agent={agent} inputRef={input} placeholder={asking ? 'Or type your own answer' : 'What should it do?'} />
    </Box>
  </Flex>
}
