// The inspector's "Starts when": you, its triggers (each switched on or off here, and opened in
// place in the same card that makes one), its Scheduled check, and Add trigger.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Switch, Text } from '@varic/ui'
import { ChevronDown, ChevronRight, MessageSquare, Puzzle, Plus } from '@varic/ui/icons'
import type { AgentInput, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { cardKind, type CardKind } from '../triggerConfig'
import { agentsTriggerService as service } from '../../../../services/agentsTriggerService'
import { extractError } from '../../../../utils/apiError'
import { ScheduledCheck } from '../RulesCard'
import { browserTz, proactiveLabel } from '../proactiveSchedule'
import { stamp, triggerLabel, triggerName } from '../triggerPresentation'
import { SCHEDULED_CHECK } from '../threadParts'
import { ROW, Section } from './parts'
import { EXTENSION_STARTS_ROW, isExtensionBuilder } from '../extensionBuilder'
import { KIND_ICON, KindMenu } from './triggerKinds'
import type { Choice } from './triggerKinds'
import { TriggerCard } from './TriggerCard'

const NEW_CHECK = '0 9 * * *'
const ICON = { w: '28px', h: '28px', borderRadius: '6px', borderWidth: '1px', borderColor: 'border.subtle', bg: 'bg.subtle',
  display: 'grid', placeItems: 'center', color: 'fg.muted', flexShrink: 0 } as const

interface StartsWhenProps {
  agent: LocalAgent
  agents: LocalAgent[]
  triggers: AgentTrigger[]
  /** Triggers whose latest fire failed. */
  failed: Set<number>
  bot: string
  /** The Triggers page, showing this agent's. */
  onTriggers: () => void
  onSave: (patch: Partial<AgentInput>) => Promise<boolean>
  onChanged: () => Promise<void> | void
  onRun: (agentId: number, turnId: number) => void
}

function meta(t: AgentTrigger, failed: boolean) {
  if (failed) return `Last run failed${t.last_fired_at ? ` · ${stamp(t.last_fired_at)}` : ''}`
  if (!t.enabled) return 'Paused'
  return t.next_fire_at ? `Next: ${stamp(t.next_fire_at)}` : t.last_fired_at ? `Last: ${stamp(t.last_fired_at)}` : 'Not run yet'
}

export function StartsWhen({ agent, agents, triggers, failed, bot, onTriggers, onSave, onChanged, onRun }: StartsWhenProps) {
  const [check, setCheck] = useState<{ proactive: string; proactive_tz: string } | null>(null)
  const [adding, setAdding] = useState<CardKind | null>(null)
  const [editing, setEditing] = useState<number | null>(null)
  const [flipped, setFlipped] = useState<Record<number, boolean>>({})
  // A new trigger's Test it drafts: paused, and deleted unless added, so never a row of their own.
  const [drafts, setDrafts] = useState<number[]>([])
  const listed = triggers.filter(t => !drafts.includes(t.id))
  const [error, setError] = useState('')
  const on = listed.filter(t => flipped[t.id] ?? t.enabled).length + (agent.proactive ? 1 : 0)
  const changed = check && (check.proactive !== agent.proactive || check.proactive_tz !== agent.proactive_tz)
  const save = async () => { if (check && await onSave(check)) setCheck(null) }
  const pick = (k: Choice) => {
    if (k === 'check') { setAdding(null); setCheck({ proactive: NEW_CHECK, proactive_tz: browserTz() }) }
    else { setCheck(null); setEditing(null); setAdding(k) }
  }
  const flip = async (t: AgentTrigger, enabled: boolean) => {
    setError('')
    setFlipped(f => ({ ...f, [t.id]: enabled }))
    try { await service.update(t.id, { enabled }); await onChanged() }
    catch (e) { setError(extractError(e, 'Could not change the trigger.')) }
    finally { setFlipped(f => Object.fromEntries(Object.entries(f).filter(([id]) => Number(id) !== t.id))) }
  }
  // A card replaces the button or row that opened it: focus goes into the card, and back after.
  const addButton = useRef<HTMLButtonElement>(null)
  const rows = useRef(new Map<number, HTMLButtonElement>())
  // The row is gone while its card is open: remember which one, and focus it once it is back.
  const opener = useRef<number | 'add' | null>(null)
  useEffect(() => {
    if (adding || editing !== null || opener.current === null) return
    const back = opener.current === 'add' ? addButton.current : rows.current.get(opener.current)
    back?.focus()
    opener.current = null
  }, [adding, editing])
  const edit = (id: number) => { setAdding(null); setCheck(null); setEditing(id) }
  const close = () => { opener.current = editing ?? 'add'; setAdding(null); setEditing(null) }
  const card = { agentId: agent.id, agents, bot, onClose: close, onChanged: () => void onChanged(), onRun,
    onDeleted: () => { opener.current = 'add'; setEditing(null); void onChanged() },
    onDraft: (id: number, draft: boolean) => setDrafts(ds => draft ? [...ds, id] : ds.filter(d => d !== id)) }
  const CheckIcon = KIND_ICON.check
  const builds = isExtensionBuilder(agent)
  return <Section title="Starts when" aside={on ? `${on} automatic` : builds ? 'On Build, or when you ask' : 'Only when you ask'}>
    {builds && <Flex align="center" gap="10px" px="8px" py="4px"><Box {...ICON}><Puzzle size={14} /></Box>
      <Text flex="1" fontSize="13.5px" fontWeight={500}>{EXTENSION_STARTS_ROW}</Text><Text fontSize="12px" color="fg.muted">Always</Text></Flex>}
    <Flex align="center" gap="10px" px="8px" py="4px"><Box {...ICON}><MessageSquare size={14} /></Box>
      <Text flex="1" fontSize="13.5px" fontWeight={500}>You message it</Text><Text fontSize="12px" color="fg.muted">Always</Text></Flex>
    {!!agent.proactive && <Button {...ROW} aria-expanded={!!check}
      onClick={() => setCheck(c => c ? null : { proactive: agent.proactive, proactive_tz: agent.proactive_tz })}>
      <Box {...ICON}><CheckIcon size={14} /></Box><Box flex="1" minW="0"><Text fontSize="13.5px">{SCHEDULED_CHECK}</Text>
        <Text fontSize="12px" color="fg.muted">{proactiveLabel(agent.proactive, agent.proactive_tz)}</Text></Box>
      <ChevronRight size={14} /></Button>}
    {check && <Box mx="-8px" borderWidth="1px" borderColor="border.default" borderRadius="10px" bg="bg.canvas">
      <ScheduledCheck proactive={check.proactive} tz={check.proactive_tz} disabled={false}
        onChange={p => setCheck(c => c && { proactive: p.proactive ?? c.proactive, proactive_tz: p.proactive_tz ?? c.proactive_tz })} />
      <Flex gap="6px" justify="flex-end" px="12px" pb="10px">
        <Button size="sm" variant="ghost" onClick={() => setCheck(null)}>Cancel</Button>
        <Button size="sm" disabled={!changed} onClick={() => void save()}>{agent.proactive ? 'Save' : 'Add'}</Button>
      </Flex>
    </Box>}
    {listed.map(t => {
      const Icon = KIND_ICON[cardKind(t)], enabled = flipped[t.id] ?? t.enabled, bad = failed.has(t.id), said = meta({ ...t, enabled }, bad)
      // Named in full (two alike stay apart) with how it stands, failed included; the switch is
      // named by the trigger, and on or off is its state. Opened, the card takes the row's place.
      if (editing === t.id) return <TriggerCard key={t.id} {...card} trigger={t} />
      return <Flex key={t.id} align="center" gap="4px">
        <Button {...ROW} ref={(b: HTMLButtonElement | null) => { if (b) rows.current.set(t.id, b); else rows.current.delete(t.id) }}
          flex="1" minW="0" aria-label={`${triggerName(t, bot)}, ${said}`} onClick={() => edit(t.id)}>
          <Box {...ICON}><Icon size={14} /></Box><Box flex="1" minW="0"><Text fontSize="13.5px" truncate>{triggerLabel(t, bot)}</Text>
            <Text fontSize="12px" color={bad ? 'danger.solid' : 'fg.muted'}>{said}</Text></Box></Button>
        <Box flexShrink={0} pr="8px"><Switch checked={enabled} aria-label={triggerName(t, bot)} onChange={v => void flip(t, v)} /></Box>
      </Flex>
    })}
    {error && <Text role="alert" px="8px" fontSize="12.5px" color="danger.solid">{error}</Text>}
    {adding ? <TriggerCard key={adding} {...card} kind={adding} />
      : <Flex px="8px" pt="2px" align="center"><KindMenu bot={bot} check={!agent.proactive && !check} onPick={pick}>
        <Button ref={addButton} size="sm" variant="outline"><Plus size={13} />Add trigger<ChevronDown size={12} /></Button></KindMenu>
        {listed.length > 0 && <Button variant="link" size="sm" ml="auto" fontSize="12.5px" onClick={onTriggers}>On the Triggers page ›</Button>}</Flex>}
  </Section>
}
