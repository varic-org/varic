import type { ReactNode } from 'react'
import { Box, Button, Flex, HelpPopover, Input, SegmentedControl, Text } from '@varic/ui'
import { Plus, X } from '@varic/ui/icons'
import type { AgentRule, Approvals } from '../../../services/agentsLocalTypes'

const ACTIONS = [{ value: 'allow', label: 'Allow' }, { value: 'ask', label: 'Ask' }, { value: 'block', label: 'Block' }]
const PROACTIVE = [{ value: '0', label: 'Off' }, { value: '1', label: 'Hourly' }, { value: '4', label: 'Every 4h' }, { value: '24', label: 'Daily' }]
const SMALL = { fontSize: '12.5px', color: 'fg.muted' } as const
export const APPROVALS = [{ value: 'ask', label: 'Ask me' }, { value: 'auto', label: 'Auto' }, { value: 'all', label: 'Allow all' }]
export const APPROVALS_SAID: Record<Approvals, string> = {
  ask: 'Anything a rule would ask about waits for your OK.',
  auto: 'The decision model lets routine work run; anything it is unsure of still asks you.',
  all: 'Nothing asks: every action runs, and only your Block rules stop one.',
}
const AUTO_HELP = <><b>Ask me:</b> a run pauses on a card until you answer it.<br /><b>Auto:</b> the project's decision
  model (Settings → AI providers) judges the action first; only what it is sure is routine work in the agent's folder
  runs, and force-pushes, secrets files and the like always ask you.<br /><b>Allow all:</b> nothing waits for you, so a
  run nobody is watching (a schedule, a webhook, Slack) never stalls. Keep the sandbox on.</>
const PROACTIVE_HELP = <>While nobody is talking to it, the agent looks over its job at this interval. It can only
  read — never edit, run changes or send anything — and proposes what it found in a new chat marked Suggestion. If
  there is nothing worth raising, no chat is left behind.</>
const ASK_HELP = <Box as="span" display="block">
  <b>Always asks:</b> force-push, deleting .git, touching secrets or key files.<br />
  <b>Asks by default:</b> git push, rm -rf, publishing packages, the GitHub CLI.<br />
  <b>Your rules come first</b> and can allow, ask or block:<br />
  · a command, with * as a wildcard: <code>npm test*</code><br />
  · a file: <code>file:*.sql</code><br />
  · a kind of tool: <code>read</code>, <code>edit</code>, <code>shell</code>
</Box>

function Heading({ help, children }: { help: ReactNode; children: string }) {
  return <Flex align="center" gap="6px">
    <Text fontSize="14px" fontWeight={500}>{children}</Text>
    <HelpPopover label={children}><Box fontSize="12.5px" lineHeight="1.5">{help}</Box></HelpPopover>
  </Flex>
}

interface RulesCardProps {
  rules: AgentRule[]
  proactive: number
  approvals: Approvals
  disabled: boolean
  onChange: (patch: { rules?: AgentRule[]; proactive?: number; approvals?: Approvals }) => void
}

export function RulesCard({ rules, proactive, approvals, disabled, onChange }: RulesCardProps) {
  const edit = (i: number, patch: Partial<AgentRule>) => onChange({ rules: rules.map((r, j) => j === i ? { ...r, ...patch } : r) })
  return <Box borderWidth="1px" borderColor="border.default" borderRadius="12px" bg="bg.canvas">
    <Text px="16px" pt="12px" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Rules</Text>
    <Flex align="center" wrap="wrap" gap="8px 12px" px="16px" py="10px">
      <Box flex="1 1 220px" minW="0"><Heading help={PROACTIVE_HELP}>Look for work on its own</Heading>
        <Text {...SMALL}>Checks in now and then, and suggests what it finds.</Text></Box>
      <SegmentedControl size="sm" value={String(proactive)} items={PROACTIVE} onChange={v => onChange({ proactive: Number(v) })} />
    </Flex>
    <Box px="16px" py="10px" borderTopWidth="1px" borderColor="border.subtle">
      <Heading help={ASK_HELP}>When it asks you first</Heading>
      <Text {...SMALL}>Risky actions wait for your OK. Add your own rules to allow, ask or block.</Text>
      <Text {...SMALL} mt="4px">Rules match commands as written, so an agent can get around them (a variable, a
        script, another shell). The sandbox is what keeps an agent in.</Text>
      <Flex align="center" wrap="wrap" gap="8px 12px" mt="10px">
        <Box flex="1 1 220px" minW="0"><Heading help={AUTO_HELP}>When a rule would ask</Heading>
          <Text {...SMALL}>{APPROVALS_SAID[approvals]}</Text></Box>
        <SegmentedControl size="sm" value={approvals} items={APPROVALS} onChange={v => onChange({ approvals: v as Approvals })} />
      </Flex>
      <Flex direction="column" gap="6px" mt="8px">
        {rules.map((r, i) => <Flex key={i} gap="8px" align="center">
          <Input size="sm" flex="1" fontFamily="mono" aria-label="Rule pattern" value={r.pattern} disabled={disabled}
            onChange={e => edit(i, { pattern: e.target.value })} placeholder="git push*" />
          <SegmentedControl size="sm" value={r.action} items={ACTIONS} onChange={v => edit(i, { action: v as AgentRule['action'] })} />
          <Button size="sm" variant="ghost" aria-label="Remove rule" disabled={disabled}
            onClick={() => onChange({ rules: rules.filter((_, j) => j !== i) })}><X size={13} /></Button>
        </Flex>)}
        <Button alignSelf="flex-start" size="sm" variant="ghost" disabled={disabled}
          onClick={() => onChange({ rules: [...rules, { pattern: '', action: 'ask' }] })}><Plus size={13} />Add rule</Button>
      </Flex>
    </Box>
  </Box>
}
