import { useState } from 'react'
import { Box, Button, Flex, Input, OptionSelect, Text } from '@varic/ui'
import { Plus, X } from '@varic/ui/icons'
import type { LocalAgent } from '../../../services/agentsLocalTypes'
import type { RouterRoute, RouterVia, TriggerConfig } from '../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'

const VIA: Record<RouterVia, string> = {
  'openrouter-decisions': 'OpenRouter decisions', 'openai-decisions': 'OpenAI decisions',
  'chat-model': 'a chat model', 'router-model': 'the router’s own model', fallback: 'the agent’s fast model',
}

const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const

interface RouterFieldsProps {
  config: TriggerConfig
  agents: LocalAgent[]
  onChange: (patch: Partial<TriggerConfig>) => void
}

export function RouterFields({ config, agents, onChange }: RouterFieldsProps) {
  const routes = config.routes ?? []
  const [message, setMessage] = useState('')
  const [result, setResult] = useState('')
  const [busy, setBusy] = useState(false)
  const edit = (i: number, patch: Partial<RouterRoute>) => onChange({ routes: routes.map((r, j) => j === i ? { ...r, ...patch } : r) })
  const tryIt = async () => {
    setBusy(true)
    setResult('')
    try {
      const pick = await service.tryRouter(routes[0].agent_id, config, message)
      const route = pick.route === null ? null : routes[pick.route]
      setResult(route ? `→ ${route.name} (${agents.find(a => a.id === route.agent_id)?.name ?? 'agent'}) · ${Math.round(pick.confidence * 100)}% sure · ${pick.model} · via ${VIA[pick.via]}`
        : `Not sure (${Math.round(pick.confidence * 100)}%) — it would ask in the thread · ${pick.model} · via ${VIA[pick.via]}`)
    } catch (e) { setResult(extractError(e, 'Could not classify the message.')) }
    finally { setBusy(false) }
  }
  return <Flex direction="column" gap="14px">
    <Box>
      <Text {...LABEL}>Routes</Text>
      <Text fontSize="12.5px" color="fg.muted">Describe each kind of ask in plain words. The project’s decision model (Settings → AI providers) sorts each message; when no route fits well, it asks in the thread.</Text>
      <Flex direction="column" gap="8px" mt="8px">
        {routes.length > 0 && <Flex gap="8px" fontSize="11.5px" fontWeight={600} color="fg.subtle" aria-hidden>
          <Text w="150px">Name</Text><Text flex="1 1 220px">When to send it here</Text><Text w="180px">Agent</Text><Box w="32px" /></Flex>}
        {routes.map((r, i) => <Flex key={i} gap="8px" align="center" wrap="wrap">
          <Input size="sm" w="150px" aria-label="Route name" placeholder="Debugging" value={r.name} onChange={e => edit(i, { name: e.target.value })} />
          <Input size="sm" flex="1 1 220px" aria-label="What it covers" placeholder="Bugs, errors, failing tests" value={r.description ?? ''}
            onChange={e => edit(i, { description: e.target.value })} />
          <Box w="180px"><OptionSelect size="sm" aria-label="Agent" value={String(r.agent_id)} onValueChange={v => edit(i, { agent_id: Number(v) })}
            items={agents.map(a => ({ value: String(a.id), label: a.name }))} /></Box>
          <Button size="sm" variant="ghost" aria-label="Remove route" onClick={() => onChange({ routes: routes.filter((_, j) => j !== i) })}><X size={13} /></Button>
        </Flex>)}
        <Button alignSelf="flex-start" size="sm" variant="ghost" disabled={!agents.length}
          onClick={() => onChange({ routes: [...routes, { name: '', description: '', agent_id: agents[0].id }] })}><Plus size={13} />Add route</Button>
      </Flex>
    </Box>
    <Box>
      <Text {...LABEL}>Try a message</Text>
      <Flex gap="8px" mt="4px">
        <Input size="sm" aria-label="Sample message" placeholder="the release notes for today, please" value={message} onChange={e => setMessage(e.target.value)} />
        <Button size="sm" variant="outline" disabled={busy || !routes.length || !message.trim()} onClick={() => void tryIt()}>{busy ? 'Sorting…' : 'Try'}</Button>
      </Flex>
      {result && <Text mt="6px" fontSize="13px">{result}</Text>}
    </Box>
  </Flex>
}
