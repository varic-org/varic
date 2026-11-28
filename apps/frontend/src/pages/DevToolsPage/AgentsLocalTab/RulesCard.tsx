import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Flex, HelpPopover, Input, SegmentedControl, Text } from '@varic/ui'
import { Plus, X } from '@varic/ui/icons'
import type { AgentRule, Approvals } from '../../../services/agentsLocalTypes'
import { PROACTIVE_MODES, browserTz, dailyCron, normalizeCron, proactiveMode } from './proactiveSchedule'
import type { ProactiveMode } from './proactiveSchedule'
import { cronRuns } from './triggerPresentation'

const ACTIONS = [{ value: 'allow', label: 'Allow' }, { value: 'ask', label: 'Ask' }, { value: 'block', label: 'Block' }]
const WEEKDAYS_AT_NINE = '0 9 * * 1-5'
const showRun = (d: Date) => d.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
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
const PROACTIVE_HELP = <>On this schedule, at most once an hour, the agent runs on its own and is told it was its scheduled check. It does
  what its job says to do each run, or looks for something worth raising. It can only read: never edit, run changes or
  send anything. What it says lands in a new chat marked Suggestion; if there is nothing worth raising, no chat is left
  behind.<br /><b>A set task at a set time</b> with full tools (post a report at 9, say): add a Schedule trigger instead.</>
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
  proactive: string
  tz: string
  approvals: Approvals
  disabled: boolean
  onChange: (patch: { rules?: AgentRule[]; proactive?: string; proactive_tz?: string; approvals?: Approvals }) => void
}

export function RulesCard({ rules, proactive, tz, approvals, disabled, onChange }: RulesCardProps) {
  const edit = (i: number, patch: Partial<AgentRule>) => onChange({ rules: rules.map((r, j) => j === i ? { ...r, ...patch } : r) })
  const [mode, setMode] = useState<ProactiveMode>(() => proactiveMode(proactive).mode)
  const schedule = (cron: string) => onChange({ proactive: cron, proactive_tz: browserTz() })
  const pick = (value: string) => {
    const next = PROACTIVE_MODES.find(m => m.value === value)!
    setMode(next.value)
    if (next.cron !== undefined) schedule(next.cron)
    else if (next.value === 'daily') schedule(dailyCron(proactiveMode(proactive).time ?? '09:00'))
    else if (!proactive) schedule(WEEKDAYS_AT_NINE)
  }
  const zone = tz || 'UTC'
  const runs = zone === browserTz() ? cronRuns(proactive).map(showRun).join(' · ') : ''
  return <Box borderWidth="1px" borderColor="border.default" borderRadius="12px" bg="bg.canvas">
    <Text px="16px" pt="12px" fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">Rules</Text>
    <Flex align="center" wrap="wrap" gap="8px 12px" px="16px" py="10px">
      <Box flex="1 1 220px" minW="0"><Heading help={PROACTIVE_HELP}>Scheduled check</Heading>
        <Text {...SMALL}>Runs on its own, read-only, and suggests what it finds. For a set task, add a Schedule trigger.</Text></Box>
      <SegmentedControl size="sm" value={mode} items={PROACTIVE_MODES} onChange={pick} />
    </Flex>
    {mode === 'daily' && <Flex align="center" gap="8px" px="16px" pb="10px">
      <Text {...SMALL}>Every day at</Text>
      <Input type="time" size="sm" w="110px" aria-label="Time of day" disabled={disabled} value={proactiveMode(proactive).time ?? ''}
        onChange={e => e.target.value && schedule(dailyCron(e.target.value))} />
      <Text {...SMALL}>{zone}</Text>
    </Flex>}
    {mode === 'custom' && <Box px="16px" pb="10px">
      <Flex align="center" gap="8px">
        <Input size="sm" w="200px" fontFamily="mono" aria-label="Cron schedule" placeholder={WEEKDAYS_AT_NINE} disabled={disabled} value={proactive}
          onChange={e => schedule(e.target.value)} onBlur={() => schedule(normalizeCron(proactive))} />
        <Text {...SMALL}>{zone}</Text>
      </Flex>
      <Text {...SMALL} mt="4px">Five fields: minute hour day month weekday, in {zone}. At most once an hour, so the
        minute is one number. Next checks: {runs || '—'}.</Text>
    </Box>}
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
