import { onBox } from '../../../services/agentsLocalService'
import { useState } from 'react'
import { Box, Button, Checkbox, Flex, Popover, SegmentedControl, Text, Tooltip } from '@varic/ui'
import { ChevronDown, Shield, TriangleAlert } from '@varic/ui/icons'
import type { AgentInput, Approvals, LocalAgent } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { APPROVALS, APPROVALS_SAID } from './RulesCard'
import { TOOL_GROUPS, permissionLabel, toggleTools, toolHint, unsandboxed } from './agentOptions'

const PILL = { h: '28px', pl: '9px', pr: '7px', gap: '5px', borderRadius: '6px', borderWidth: '1px', borderColor: 'border.default',
  fontSize: '12.5px', fontWeight: 500, color: 'fg.muted', bg: 'transparent', _hover: { bg: 'bg.hover', color: 'fg.default' } } as const
const WARN = { bg: 'warning.subtle', color: 'warning.solid', borderColor: 'warning.solid/30', _hover: { bg: 'warning.subtle' } } as const

interface PermissionsChipProps {
  agent: LocalAgent
  sandboxed: boolean | null
  disabled: boolean
  onChange: (patch: Partial<AgentInput>) => Promise<void>
}

export function PermissionsChip({ agent, sandboxed, disabled, onChange }: PermissionsChipProps) {
  const [open, setOpen] = useState(false)
  const [error, setError] = useState('')
  const risky = unsandboxed(agent, sandboxed)
  const cloud = onBox()
  const change = (tools: string[]) => onChange({ tools }).then(() => setError(''))
    .catch(e => setError(extractError(e, 'Could not change permissions.')))
  return <Flex align="center" gap="6px">
    <Popover open={open} onOpenChange={e => setOpen(e.open)} positioning={{ placement: 'top-start' }}>
      <Popover.Trigger asChild><Button variant="ghost" {...PILL} {...(open ? { bg: 'bg.hover' } : {})} {...(risky ? WARN : {})}
        disabled={disabled} aria-label="Permissions"><Shield size={13} />{permissionLabel(agent.tools)}<ChevronDown size={13} /></Button></Popover.Trigger>
      <Popover.Content p="0" width="340px" borderRadius="12px" overflow="hidden"><Box py="8px">
        <Text px="12px" pb="6px" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">This chat may</Text>
        {TOOL_GROUPS.map(g => <Box key={g.label} px="12px" py="7px" _hover={{ bg: 'bg.subtle' }}>
          <Checkbox checked={g.tools.every(t => agent.tools.includes(t))} onChange={on => void change(toggleTools(agent.tools, g.tools, on))}>
            <Box lineHeight="1.35"><Text fontWeight={600} fontSize="14px">{g.label}</Text><Text fontSize="12.5px" color="fg.muted">{toolHint(g, cloud, agent.sandbox === false ? false : sandboxed)}</Text></Box>
          </Checkbox>
        </Box>)}
        {risky && <Flex m="6px 8px 0" p="8px 10px" gap="8px" borderRadius="8px" bg="warning.subtle" color="warning.solid" fontSize="12.5px">
          <Box pt="2px"><TriangleAlert size={13} /></Box>Edits and commands aren’t sandboxed yet — they land straight in your folder.</Flex>}
      </Box></Popover.Content>
    </Popover>
    {error && <Text role="alert" color="danger.solid" fontSize="12px">{error}</Text>}
  </Flex>
}

interface ApprovalsChipProps {
  value: Approvals
  disabled: boolean
  /** Who else the choice reaches, said under it. */
  scope: string
  /** Saves the choice; a rejection is shown and the value stays. */
  onChange: (value: Approvals) => Promise<void>
}

/** What happens before a risky step, picked beside the chat's permissions. */
export function ApprovalsChip({ value, disabled, scope, onChange }: ApprovalsChipProps) {
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const label = APPROVALS.find(a => a.value === value)?.label ?? ''
  const all = value === 'all'
  const change = (next: string) => {
    setSaving(true)
    onChange(next as Approvals).then(() => setError('')).catch(e => setError(extractError(e, 'Could not change this setting.')))
      .finally(() => setSaving(false))
  }
  return <Popover open={open} onOpenChange={e => setOpen(e.open)} positioning={{ placement: 'top-start' }}>
    <Tooltip label="Before risky steps" placement="top"><Box flexShrink={0}><Popover.Trigger asChild>
      <Button variant="ghost" {...PILL} {...(open ? { bg: 'bg.hover' } : {})} {...(all ? WARN : {})} disabled={disabled}
        aria-label={`Before risky steps: ${label}`}>{label}<ChevronDown size={13} /></Button></Popover.Trigger></Box></Tooltip>
    <Popover.Content p="12px" width="340px" borderRadius="12px"><Flex direction="column" gap="8px">
      <Text fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Before risky steps</Text>
      <SegmentedControl size="sm" semantics="radio" aria-label="Before risky steps" items={APPROVALS} value={value} disabled={saving} onChange={change} />
      <Text aria-live="polite" fontSize="12.5px" color={all ? 'warning.solid' : 'fg.muted'}>{APPROVALS_SAID[value]}</Text>
      <Text fontSize="12px" color="fg.subtle">{scope}</Text>
      {error && <Text role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
    </Flex></Popover.Content>
  </Popover>
}
