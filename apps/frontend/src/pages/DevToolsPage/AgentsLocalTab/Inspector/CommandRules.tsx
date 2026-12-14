// An agent's own command rules, folded under one line: each is allow, ask or block; a new one starts at Ask.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, HelpPopover, Input, SegmentedControl, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, X } from '@varic/ui/icons'
import type { AgentRule } from '../../../../services/agentsLocalTypes'
import { ACTIONS, ASK_HELP } from '../RulesCard'
import { SMALL } from './parts'

interface CommandRulesProps {
  rules: AgentRule[]
  onSave: (rules: AgentRule[]) => Promise<boolean>
}

export function CommandRules({ rules, onSave }: CommandRulesProps) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const add = async () => {
    const pattern = draft?.trim()
    if (pattern && await onSave([...rules, { pattern, action: 'ask' }])) setDraft(null)
  }
  // The draft's input replaces "+ Add rule": focus goes back to it when the draft closes.
  const addRule = useRef<HTMLButtonElement>(null)
  const drafting = useRef(false)
  useEffect(() => {
    if (drafting.current && draft === null) addRule.current?.focus()
    drafting.current = draft !== null
  }, [draft === null])
  const Chevron = open ? ChevronDown : ChevronRight
  return <Box pt="4px">
    <Flex align="center" gap="4px">
      <Button variant="ghost" size="sm" flex="1" minW="0" justifyContent="flex-start" gap="8px" px="8px" aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <Text fontSize="12.5px" fontWeight={600}>Command rules</Text>
        <Text flex="1" minW="0" truncate textAlign="left" fontFamily="mono" fontSize="11.5px" color="fg.muted" fontWeight={400}>
          {rules.length ? rules.map(r => r.pattern).join(', ') : 'None'}</Text>
        <Chevron size={14} /></Button>
      <HelpPopover label="Command rules"><Box fontSize="12.5px" lineHeight="1.5">{ASK_HELP}</Box></HelpPopover>
    </Flex>
    {open && <Flex direction="column" gap="6px" px="8px" pt="4px">
      {rules.map((r, i) => <Flex key={`${i}-${r.pattern}`} align="center" gap="6px">
        <Text flex="1" minW="0" truncate fontFamily="mono" fontSize="12.5px">{r.pattern}</Text>
        <SegmentedControl size="sm" semantics="radio" aria-label={`${r.pattern}: when it matches`} value={r.action} items={ACTIONS}
          onChange={v => void onSave(rules.map((x, j) => j === i ? { ...x, action: v as AgentRule['action'] } : x))} />
        <Button size="sm" variant="ghost" px="1" aria-label={`Remove rule ${r.pattern}`} onClick={() => void onSave(rules.filter((_, j) => j !== i))}><X size={13} /></Button>
      </Flex>)}
      {draft === null
        ? <Button ref={addRule} alignSelf="flex-start" variant="link" size="sm" fontSize="12.5px" onClick={() => setDraft('')}>+ Add rule</Button>
        : <Flex gap="6px">
          <Input size="sm" flex="1" minW="0" fontFamily="mono" aria-label="Command pattern" placeholder="npm publish*" value={draft} autoFocus
            onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') void add(); if (e.key === 'Escape') setDraft(null) }} />
          <Button size="sm" variant="ghost" onClick={() => setDraft(null)}>Cancel</Button>
          <Button size="sm" disabled={!draft.trim()} onClick={() => void add()}>Add</Button>
        </Flex>}
      <Text {...SMALL}>Rules win over “Before risky steps”. They match commands as written, so an agent can get around them; the sandbox is what keeps it in.</Text>
    </Flex>}
  </Box>
}
