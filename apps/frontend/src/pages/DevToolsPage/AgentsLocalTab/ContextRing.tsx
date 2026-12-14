import { Box, Button, Flex, Popover, ProgressRing, Text } from '@varic/ui'
import type { AgentTurn, ContextParts } from '../../../services/agentsLocalTypes'

const k = (n: number) => n >= 1000 ? `${(n / 1000).toFixed(1).replace(/\.0$/, '')}k` : `${n}`

/** What the model held at the chat's last answer, the window its CLI named and what filled it; 0 when unknown. */
export const lastContext = (turns: Pick<AgentTurn, 'usage'>[]) => {
  const usage = [...turns].reverse().find(t => t.usage?.context)?.usage
  return { used: usage?.context ?? 0, window: usage?.window ?? 0, parts: usage?.parts }
}

const rows = (parts: ContextParts) => [
  { label: 'Agent’s job and Varic rules', tokens: parts.instructions, color: 'accent.solid' },
  { label: 'Memory notes', tokens: parts.memory, color: 'info.solid' },
  { label: 'Your message', tokens: parts.message, color: 'warning.solid' },
  { label: 'This turn’s work', hint: 'Tool calls, their results and the answer', tokens: parts.turn, color: 'success.solid' },
  { label: parts.resumed ? 'The CLI’s own prompt and tools, and the chat so far' : 'The CLI’s own prompt and tools', tokens: parts.rest, color: 'fg.muted' },
]

/** A ring that fills as the chat's context nears the model's window; a click shows what fills it.
 *  Hidden while either number is unknown. */
export function ContextRing({ used, window, parts }: { used: number; window: number; parts?: ContextParts }) {
  if (!used || !window) return null
  const pct = Math.min(100, Math.round(used / window * 100))
  const color = pct >= 90 ? 'danger.solid' : pct >= 70 ? 'warning.solid' : 'accent.solid'
  const share = (n: number) => `${(n / window * 100).toFixed(1)}%`
  const list = parts ? rows(parts) : []
  return <Popover positioning={{ placement: 'top-end' }}>
    <Popover.Trigger asChild><Button variant="ghost" size="sm" h="26px" w="26px" minW="26px" p="0" aria-label="Context used">
      <Box role="meter" aria-label="Context used" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}
        title={`Context: ${k(used)} of ${k(window)} tokens (${pct}%)`} display="inline-flex" color={color}>
        <ProgressRing value={pct / 100} size={16} thickness={2.5} radius={6} color="currentColor" track="currentColor" trackOpacity={0.2} />
      </Box></Button></Popover.Trigger>
    <Popover.Content p="14px" width="340px" borderRadius="12px">
      <Text fontSize="13px" fontWeight={600} mb="8px">Context</Text>
      <Flex justify="space-between" fontSize="13px" mb="6px"><Text fontWeight={600}>{pct}% used</Text>
        <Text color="fg.muted">{k(used)} / {k(window)}</Text></Flex>
      <Flex h="6px" borderRadius="3px" overflow="hidden" bg="bg.subtle" mb="10px">
        {list.map(r => <Box key={r.label} bg={r.color} w={share(r.tokens)} />)}
        {!parts && <Box bg={color} w={`${pct}%`} />}
      </Flex>
      {list.map(r => <Flex key={r.label} align="center" gap="8px" fontSize="12.5px" py="3px" title={r.hint}>
        <Box w="9px" h="9px" borderRadius="2px" bg={r.color} flexShrink={0} />
        <Text flex="1">{r.label}</Text><Text w="44px" textAlign="right">{k(r.tokens)}</Text>
        <Text w="44px" textAlign="right" color="fg.muted">{share(r.tokens)}</Text></Flex>)}
      {parts && <Flex align="center" gap="8px" fontSize="12.5px" py="3px" color="fg.muted">
        <Box w="9px" h="9px" borderRadius="2px" borderWidth="1px" borderColor="border.default" flexShrink={0} />
        <Text flex="1">Free</Text><Text w="44px" textAlign="right">{k(Math.max(0, window - used))}</Text>
        <Text w="44px" textAlign="right">{share(Math.max(0, window - used))}</Text></Flex>}
      <Text fontSize="11.5px" color="fg.muted" mt="8px">
        {parts ? 'At the last answer. Text Varic gave is counted at about 4 characters a token.' : 'At the last answer.'}
        {pct >= 70 ? ' Nearly full: start a new chat to give the model room.' : ''}</Text>
    </Popover.Content>
  </Popover>
}
