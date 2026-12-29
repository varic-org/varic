// The agent options shared by the inspector and the Triggers page: the Scheduled check, approvals
// and command-rule wording.
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Flex, HelpPopover, Input, OptionSelect, Text } from '@varic/ui'
import type { Approvals } from '../../../services/agentsLocalTypes'
import { PROACTIVE_MODES, browserTz, dailyCron, normalizeCron, proactiveMode } from './proactiveSchedule'
import type { ProactiveMode } from './proactiveSchedule'
import { cronRuns } from './triggerPresentation'

export const ACTIONS = [{ value: 'allow', label: 'Allow' }, { value: 'ask', label: 'Ask' }, { value: 'block', label: 'Block' }]
const WEEKDAYS_AT_NINE = '0 9 * * 1-5'
const showRun = (d: Date) => d.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
const SMALL = { fontSize: '12.5px', color: 'fg.muted' } as const
export const APPROVALS = [{ value: 'ask', label: 'Ask me' }, { value: 'auto', label: 'Auto' }, { value: 'all', label: 'Allow all' }]
export const APPROVALS_SAID: Record<Approvals, string> = {
  ask: 'Anything a rule would ask about waits for your OK.',
  auto: 'The decision model lets routine work run; anything it is unsure of still asks you.',
  all: 'Nothing asks: every action runs, and only your Block rules stop one.',
}
export const AUTO_HELP = <><b>Ask me:</b> a run pauses on a card until you answer it.<br /><b>Auto:</b> the project's decision
  model (Settings → AI providers) judges the action first; only what it is sure is routine work in the agent's folder
  runs, and force-pushes, secrets files and the like always ask you.<br /><b>Allow all:</b> nothing waits for you, so a
  run nobody is watching (a schedule, a webhook, Slack) never stalls. Keep the sandbox on.</>
const PROACTIVE_HELP = <>On this schedule, at most once an hour, the agent runs on its own and is told it was its scheduled check. It does
  what its job says to do each run, or looks for something worth raising. It can only read: never edit, run changes or
  send anything. What it says lands in a new chat marked Suggestion; if there is nothing worth raising, no chat is left
  behind.<br /><b>A set task at a set time</b> with full tools (post a report at 9, say): add a Schedule trigger instead.</>
export const ASK_HELP = <Box as="span" display="block">
  <b>Always asks:</b> force-push, deleting .git, touching secrets or key files.<br />
  <b>Asks by default:</b> git push, rm -rf, publishing packages, the GitHub CLI.<br />
  <b>Your rules come first</b> and can allow, ask or block:<br />
  · a command, with * as a wildcard: <code>npm test*</code><br />
  · looking on a server over ssh, never changing it: <code>server:my-server</code> (Allow only)<br />
  · a file: <code>file:*.sql</code><br />
  · a kind of tool: <code>read</code>, <code>edit</code>, <code>shell</code>
</Box>

function Heading({ help, children }: { help: ReactNode; children: string }) {
  return <Flex align="center" gap="6px">
    <Text fontSize="14px" fontWeight={500}>{children}</Text>
    <HelpPopover label={children}><Box fontSize="12.5px" lineHeight="1.5">{help}</Box></HelpPopover>
  </Flex>
}

type Schedule = { proactive?: string; proactive_tz?: string }

/** The Scheduled check: off, a preset, a daily time or a cron, in the browser's zone. */
export function ScheduledCheck({ proactive, tz, disabled, onChange }: { proactive: string; tz: string; disabled: boolean; onChange: (patch: Schedule) => void }) {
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
  return <>
    <Flex align="center" wrap="wrap" gap="8px 12px" px="16px" py="10px">
      <Box flex="1 1 220px" minW="0"><Heading help={PROACTIVE_HELP}>Scheduled check</Heading>
        <Text {...SMALL}>Runs on its own, read-only, and suggests what it finds. For a set task, add a Schedule trigger.</Text></Box>
      <Box w="132px" flexShrink={0}><OptionSelect size="sm" aria-label="How often" value={mode} items={PROACTIVE_MODES} disabled={disabled} onValueChange={pick} /></Box>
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
  </>
}
