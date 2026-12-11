import { onBox } from '../../../services/agentsLocalService'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Box, Button, Checkbox, ChoiceCards, Flex, Input, MultiSelect, OptionSelect, SearchSelect, SegmentedControl, Text, Textarea } from '@varic/ui'
import { AtSign, Check, ChevronRight, CircleAlert, Plus, RefreshCw, X, Zap } from '@varic/ui/icons'
import type { Approvals, LocalAgent } from '../../../services/agentsLocalTypes'
import type { AgentTrigger, SlackConnection, TriggerConfig, TriggerInput, TriggerKind } from '../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../services/agentsTriggerService'
import { extractError } from '../../../utils/apiError'
import { CopyButton } from './CopyButton'
import { RouterFields } from './RouterFields'
import { SAMPLE, WebhookFields } from './WebhookFields'
import { CLASH_RULE, clashes, cronRuns, scheduleLabel } from './triggerPresentation'
import { SourceChip } from './threadParts'
import { APPROVALS, APPROVALS_SAID } from './RulesCard'
import { TriggerSlackUse } from '../../../components/SlackConnect/TriggerSlackUse'
import { handle } from '../../../components/SlackConnect/model'

interface TriggerFormProps {
  initialAgentId?: number
  trigger?: AgentTrigger
  agents: LocalAgent[]
  projectId: number
  onClose: () => void
  onSaved: () => void
  onDeleted: (id: number) => void
  onRun: (agentId: number, turnId: number) => void
  onConnections: () => void
}
type FormKind = TriggerKind
const PLACEHOLDER: FormKind[] = []
const KINDS: { kind: FormKind; name: string; hint: string }[] = [
  { kind: 'schedule', name: 'Schedule', hint: 'At a time, or on repeat' },
  { kind: 'mention', name: 'Mention', hint: '@varic in a channel' },
  { kind: 'match', name: 'Message match', hint: 'Words in a channel' },
  { kind: 'watch', name: 'Watch a channel', hint: 'Every new message' },
  { kind: 'router', name: 'Router', hint: 'Picks the right agent' },
  { kind: 'webhook', name: 'Webhook', hint: 'Another app calls a URL' },
]
const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const
const DAY_ITEMS = DAYS.map(d => ({ value: d, label: d[0].toUpperCase() + d.slice(1) }))
/** A blank in the sentence, filled with a design-system select. */
const Blank = ({ w, children }: { w: string; children: ReactNode }) => <Box display="inline-block" w={w} mx="4px">{children}</Box>
const Line = ({ children }: { children: ReactNode }) => <Flex align="center" wrap="wrap" rowGap="8px" fontSize="17px" color="fg.muted">{children}</Flex>
const Word = ({ children }: { children: ReactNode }) => <Flex as="span" align="center" h="32px" px="12px" mx="4px" borderWidth="1px" borderColor="border.default"
  borderRadius="8px" bg="bg.canvas" fontSize="14.5px" fontWeight={600} color="fg.default">{children}</Flex>

function nextRuns(days: string[], time: string, count = 3) {
  const [h, m] = time.split(':').map(Number), out: Date[] = []
  for (let i = 0, d = new Date(); out.length < count && i < 15; i++, d = new Date(Date.now() + i * 86400000)) {
    const at = new Date(d); at.setHours(h, m, 0, 0)
    if (days.includes(DAYS[(at.getDay() + 6) % 7]) && at.getTime() > Date.now()) out.push(at)
  }
  return out.map(d => d.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })).join(' · ')
}

export function TriggerForm({ trigger, initialAgentId, agents, projectId, onClose, onSaved, onDeleted, onRun, onConnections }: TriggerFormProps) {
  const [kind, setKind] = useState<FormKind>(trigger?.kind || 'schedule')
  const [agentId, setAgentId] = useState(trigger?.agent_id ?? initialAgentId ?? agents[0]?.id ?? 0)
  const cloudAgent = onBox()
  const [config, setConfig] = useState<TriggerConfig>(trigger?.config ?? { days: DAYS.slice(0, 5), time: '09:00', tz: Intl.DateTimeFormat().resolvedOptions().timeZone, prompt: '', words: [], channel_id: '*' })
  const [word, setWord] = useState('')
  const [connection, setConnection] = useState<SlackConnection | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [url, setUrl] = useState('')
  const [sample, setSample] = useState(SAMPLE)
  const selected = agents.find(a => a.id === agentId)
  // Whose Slack: the agent's project's (its own, else its workspace's), else its workspace's.
  const project = selected?.project_id ?? (projectId || null)
  const workspace = selected?.workspace_id ?? null
  const set = (patch: Partial<TriggerConfig>) => setConfig(c => ({ ...c, ...patch }))
  const [when, setWhen] = useState<'time' | 'repeat' | 'cron'>(config.every ? 'repeat' : config.cron ? 'cron' : 'time')
  const [unit, setUnit] = useState<'min' | 'h'>(config.every && config.every % 60 === 0 ? 'h' : 'min')
  const repeatValue = config.every ? (unit === 'h' ? config.every / 60 : config.every) : ''
  const [all, setAll] = useState<AgentTrigger[]>([])
  useEffect(() => { service.list().then(setAll).catch(() => setAll([])) }, [])
  const others = clashes(all, kind, config.channel_id, trigger?.id)
  const loadSlack = useCallback(async (fresh = false) => {
    if (!project && !workspace) return
    try { setConnection(await service.slack(project ? { project_id: project } : { workspace_id: workspace! }, { channels: true, fresh })) }
    catch (e) { setError(extractError(e, 'Could not check Slack.')) }
  }, [project, workspace])
  useEffect(() => { void loadSlack() }, [loadSlack])
  const body = (): TriggerInput => ({ agent_id: kind === 'router' ? config.routes?.[0]?.agent_id ?? agentId : agentId, kind, enabled: true, config: { ...(config.approvals ? { approvals: config.approvals } : {}), ...(kind === 'schedule'
    ? { tz: config.tz, prompt: config.prompt, continue: !!config.continue, ...(when === 'repeat' ? { every: config.every } : when === 'cron' ? { cron: config.cron?.trim() }
      : { days: config.days, time: config.time }) }
    : kind === 'webhook' ? { prompt: config.prompt }
    : kind === 'router' ? { channel_id: config.channel_id, channel_name: config.channel_name, skip_others: !!config.skip_others, routes: config.routes, ...(config.model ? { model: config.model } : {}) }
    : { channel_id: config.channel_id, channel_name: config.channel_name, skip_others: !!config.skip_others, ...(kind === 'match' || kind === 'watch' ? { words: config.words?.map(w => w.trim()).filter(Boolean) } : {}), ...(kind === 'watch' ? { prompt: config.prompt, only_words: !!config.only_words } : {}) }) } })
  const unsaved = useRef(new Map<FormKind, number>())
  const [made, setMade] = useState(false)
  const discard = () => {
    const ids = [...unsaved.current.values()]
    unsaved.current.clear()
    return Promise.all(ids.map(id => service.remove(id).catch(() => {})))
  }
  useEffect(() => () => void discard(), [])
  const cancel = async () => { setBusy(true); await discard(); onClose() }
  const save = async (test: boolean, on = !test) => {
    setBusy(true); setError('')
    try {
      const id = trigger?.id ?? unsaved.current.get(kind)
      const enabled = on || (trigger?.enabled ?? false)
      const saved = id ? await service.update(id, { ...body(), enabled }) : await service.create({ ...body(), enabled })
      if (saved.url) setUrl(saved.url)
      if (!trigger) { if (test) unsaved.current.set(kind, saved.id); else unsaved.current.delete(kind) }
      if (!trigger && !test && kind === 'webhook') setMade(true)
      else if (test) {
        let payload: unknown = sample
        try { payload = JSON.parse(sample) } catch { }
        const run = await service.test(saved.id, kind === 'webhook' ? payload : undefined)
        onRun(saved.agent_id, run.turn_id)
      } else onSaved()
    } catch (e) { setError(extractError(e, 'Could not save the trigger.')) }
    finally { setBusy(false) }
  }
  const remove = async () => {
    if (!trigger) return
    setBusy(true)
    try { await service.remove(trigger.id); onDeleted(trigger.id) }
    catch (e) { setError(extractError(e, 'Could not delete the trigger.')) }
    finally { setBusy(false) }
  }
  const addWord = () => { if (word.trim()) set({ words: [...(config.words ?? []), word.trim()] }); setWord('') }
  // Ready means Slack's events reach this backend now, not merely that a row exists.
  const slackReady = !!connection?.connected && connection.listening
  // This app's own page makes This computer agents; a server's page, Cloud ones.
  const uses = <TriggerSlackUse kind={cloudAgent ? 'cloud' : 'computer'} status={connection} />
  const bot = handle(connection, cloudAgent ? 'cloud' : 'computer')
  const newUrl = () => trigger && service.newUrl(trigger.id).then(r => setUrl(r.url)).catch(e => setError(extractError(e, 'Could not make a new URL.')))
  const routesOk = !!config.routes?.length && config.routes.every(r => r.name.trim())
  const valid = agentId && (kind === 'router' ? slackReady && config.channel_id && routesOk : kind === 'webhook' || kind === 'schedule' ? kind === 'webhook' || (config.tz && config.prompt?.trim() && (when === 'repeat' ? (config.every ?? 0) >= 5
      : when === 'cron' ? config.cron?.trim().split(/\s+/).length === 5 : config.days?.length && config.time))
    : slackReady && config.channel_id && (kind !== 'match' || config.words?.some(w => w.trim())) && (kind !== 'watch' || !!config.prompt?.trim()))

  const agentSlot = <Blank w="200px"><OptionSelect size="sm" aria-label="Agent" placeholder="Choose agent" value={agentId ? String(agentId) : ''}
    items={agents.map(a => ({ value: String(a.id), label: a.name }))}
    onValueChange={v => { if (agents.find(a => a.id === Number(v))?.project_id !== selected?.project_id) setConnection(null); setAgentId(Number(v)) }} /></Blank>
  const channels = connection?.channels ?? []
  const kept = config.channel_id && config.channel_id !== '*' && !channels.some(c => c.id === config.channel_id)
  const channelSlot = <Blank w="240px"><SearchSelect size="sm" aria-label="Channel" placeholder={slackReady ? 'Find a channel' : 'Connect Slack first'}
    disabled={!slackReady} value={config.channel_id || ''} emptyText="No joined channels match."
    items={[{ value: '*', label: `Any channel @${bot} is in` },
      ...(kept ? [{ value: config.channel_id!, label: `#${config.channel_name || config.channel_id}`, group: `@${bot} is in` }] : []),
      ...channels.map(c => ({ value: c.id, label: `#${c.name}`, group: `@${bot} is in` }))]}
    onValueChange={id => set({ channel_id: id, channel_name: id === '*' ? '' : channels.find(c => c.id === id)?.name ?? config.channel_name })} /></Blank>
  const channelHelp = slackReady && <Flex align="center" gap="8px" fontSize="12.5px" color="fg.muted" wrap="wrap">
    <Text>Not listed? Invite @{bot} to the channel, then refresh.</Text>
    <CopyButton text={`/invite @${bot}`} label="Copy /invite" />
    <Button size="sm" variant="ghost" onClick={() => void loadSlack(true)}><RefreshCw size={13} />Refresh</Button></Flex>
  const slackWord = <Word>Slack{connection?.team ? ` · ${connection.team}` : ''}</Word>
  const hint = (text: ReactNode) => <Text fontSize="12.5px" color="fg.muted">{text}</Text>

  const preview = kind === 'schedule'
    ? { src: 'Trigger', who: when === 'repeat' && !config.every ? `Every … ${unit}`
      : when === 'cron' && !config.cron?.trim() ? 'Cron …' : scheduleLabel(when === 'repeat' ? { every: config.every } : when === 'cron' ? { cron: config.cron } : { days: config.days, time: config.time }), text: config.prompt || 'Your prompt' }
    : { src: config.channel_id === '*' ? 'Slack · any channel' : `Slack · #${config.channel_name || 'channel'}`, who: 'someone', text: kind === 'match' ? `…${config.words?.[0] || 'prod down'}…` : kind === 'watch' ? 'TypeError: cart is undefined (checkout)' : `@${bot} can you look at this?` }

  return <Flex direction="column" minH="100%">
    <Flex align="center" gap="8px" px="32px" py="14px" borderBottomWidth="1px" borderColor="border.default">
      <Button variant="ghost" size="sm" px="0" color="fg.muted" fontWeight={500} onClick={() => void cancel()}>Triggers</Button>
      <ChevronRight size={14} /><Text fontSize="14px" fontWeight={600} flex="1">{trigger ? 'Edit trigger' : 'New trigger'}</Text>
      {made ? <Button onClick={onSaved}>Done</Button> : <>
        <Button variant="ghost" disabled={busy} onClick={() => void cancel()}>Cancel</Button>
        {!PLACEHOLDER.includes(kind) && <Button variant="outline" disabled={busy || !valid} onClick={() => void save(true)}>Test it</Button>}
        {trigger && !trigger.enabled && <Button variant="outline" disabled={busy || !valid} onClick={() => void save(false)}>Save and turn on</Button>}
        <Button disabled={busy || !valid || PLACEHOLDER.includes(kind)} onClick={() => void save(false, !trigger)}>{trigger ? 'Save' : 'Turn on'}</Button></>}
    </Flex>
    <Flex direction="column" gap="18px" px="32px" py="20px">
      <ChoiceCards maxW="1160px" aria-label="What starts it" value={kind} onChange={k => setKind(k as FormKind)}
        items={KINDS.map(k => ({ value: k.kind, title: k.name, description: k.hint.replace('@varic', `@${bot}`) }))} />
      {kind === 'webhook' && <Flex direction="column" gap="12px" maxW="820px" p="20px" bg="bg.subtle" borderWidth="1px" borderColor="border.default" borderRadius="14px">
        <Line>When a webhook is called, run {agentSlot}</Line>
        <WebhookFields prompt={config.prompt ?? ''} onPrompt={prompt => set({ prompt })} sample={sample} onSample={setSample}
          url={url} onNewUrl={trigger ? () => void newUrl() : undefined} cloud={cloudAgent} />
        {!trigger && !made && hint('Test it runs it once with the body above; the URL is kept only if you turn it on.')}
      </Flex>}
      {kind === 'router' && <Flex direction="column" gap="12px" maxW="820px" p="20px" bg="bg.subtle" borderWidth="1px" borderColor="border.default" borderRadius="14px">
        <Line>When {slackWord} mentions <Word>@{bot}</Word> in {channelSlot}, send it to the route that fits</Line>
        {uses}
        {channelHelp}
        <RouterFields config={config} agents={agents} onChange={set} />
      </Flex>}
      {kind === 'webhook' || kind === 'router' ? null : <Flex gap="20px" align="flex-start" wrap="wrap">
        <Flex direction="column" gap="12px" flex="1" minW="420px" maxW="820px" p="20px" bg="bg.subtle" borderWidth="1px" borderColor="border.default" borderRadius="14px">
          {kind === 'schedule' && <>
            <SegmentedControl size="sm" value={when} onChange={v => setWhen(v as typeof when)}
              items={[{ value: 'time', label: 'At a time' }, { value: 'repeat', label: 'Repeat every' }, { value: 'cron', label: 'Cron' }]} />
            {when === 'repeat' && <Line>Every<Input type="number" aria-label="How often" min={unit === 'h' ? 1 : 5} w="80px" h="32px" mx="4px" fontSize="14.5px" fontWeight={600} bg="bg.canvas"
              value={repeatValue} onChange={e => set({ every: e.target.value ? Number(e.target.value) * (unit === 'h' ? 60 : 1) : undefined })} />
              <SegmentedControl size="sm" value={unit} items={[{ value: 'min', label: 'minutes' }, { value: 'h', label: 'hours' }]}
                onChange={v => { const u = v as 'min' | 'h'; set({ every: repeatValue ? Number(repeatValue) * (u === 'h' ? 60 : 1) : undefined }); setUnit(u) }} /></Line>}
            {when === 'cron' && <Line><Input aria-label="Cron schedule" w="200px" h="32px" mr="8px" fontFamily="mono" fontSize="14.5px" bg="bg.canvas" placeholder="*/10 * * * *"
              value={config.cron || ''} onChange={e => set({ cron: e.target.value })} /><Text fontSize="13px">{config.tz}</Text></Line>}
            {when === 'time' && <Line>Every<Blank w="280px"><MultiSelect size="sm" aria-label="Days" placeholder="Pick days" maxChips={3} minListWidth="180px"
              items={DAY_ITEMS} value={config.days ?? []} onValueChange={days => set({ days: DAYS.filter(d => days.includes(d)) })} /></Blank>at<Input type="time" aria-label="Time" w="110px" h="32px" mx="4px" fontSize="14.5px" fontWeight={600} bg="bg.canvas" value={config.time || ''} onChange={e => set({ time: e.target.value })} />
              <Text fontSize="13px">{config.tz}</Text></Line>}
            <Line>run{agentSlot}with</Line>
            <Textarea aria-label="Prompt" minH="76px" resize="vertical" fontSize="14.5px" lineHeight="1.55" bg="bg.canvas" placeholder="Daily check-in: list today’s todos, overdue first."
              value={config.prompt || ''} onChange={e => set({ prompt: e.target.value })} />
            {hint(<>{when === 'repeat' ? `Every ${repeatValue || 'N'} ${unit === 'h' ? 'hours' : 'minutes'}, starting from when you turn it on (5 minutes at the least).`
              : when === 'cron' ? <>Five fields — minute hour day month weekday — in {config.tz}. <code>*/10 * * * *</code> is every 10 minutes; <code>0 9 * * 1-5</code> is 9:00 on weekdays.
                Next runs: {cronRuns(config.cron ?? '').map(d => d.toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })).join(' · ') || '—'}.</>
                : `Next runs: ${nextRuns(config.days ?? [], config.time || '09:00') || '—'}.`}</>)}
            <Checkbox checked={!!config.continue} onChange={on => set({ continue: on })}>
              <Text fontSize="13.5px">Continue the same chat each time <Text as="span" color="fg.muted">— each run sees what the last one did</Text></Text></Checkbox>
          </>}
          {kind === 'mention' && <>
            <Line>When someone writes<Word>@{bot}</Word>in{slackWord}</Line>
            <Line>in{channelSlot}, run{agentSlot}</Line>
            <Line>with the message and thread, and reply in the thread when done.</Line>
            {hint('Anyone in the channel can start it. Each thread becomes its own chat.')}
          </>}
          {kind === 'match' && <>
            <Line>When a message in{slackWord}{channelSlot}</Line>
            <Line>contains{(config.words ?? []).map((w, i) => <Flex key={`${w}-${i}`} align="center">{i > 0 && 'or'}<Word>{w}
              <Button variant="ghost" size="sm" h="20px" minW="20px" p="0" ml="4px" aria-label={`Remove ${w}`} onClick={() => set({ words: config.words?.filter((_, j) => j !== i) })}><X size={12} /></Button></Word></Flex>)}
              <Input aria-label="Add a word" w="130px" h="32px" mx="4px" bg="bg.canvas" placeholder="+ word" value={word} onChange={e => setWord(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addWord() } }} onBlur={addWord} /></Line>
            <Line>run{agentSlot}— no @ needed.</Line>
            {hint('Match: any word · Ignores messages from bots · At most one run per thread.')}
          </>}
          {kind === 'watch' && <>
            <Line>Watch{slackWord}{channelSlot}with{agentSlot}for</Line>
            <Textarea aria-label="What to watch for" minH="64px" resize="vertical" fontSize="14.5px" lineHeight="1.55" bg="bg.canvas"
              placeholder="Errors in checkout and failed deploys: say what broke and what to check first." value={config.prompt || ''} onChange={e => set({ prompt: e.target.value })} />
            <Checkbox checked={!!config.only_words} onChange={on => set({ only_words: on })}>
              <Text fontSize="13.5px">Only send messages with these words <Text as="span" color="fg.muted">— off: every message goes to the agent, and it decides</Text></Text></Checkbox>
            {config.only_words && <Line>Words:{(config.words ?? []).map((w, i) => <Flex key={`${w}-${i}`} align="center">{i > 0 && 'or'}<Word>{w}
              <Button variant="ghost" size="sm" h="20px" minW="20px" p="0" ml="4px" aria-label={`Remove ${w}`} onClick={() => set({ words: config.words?.filter((_, j) => j !== i) })}><X size={12} /></Button></Word></Flex>)}
              <Input aria-label="Add a word" w="130px" h="32px" mx="4px" bg="bg.canvas" placeholder="+ word" value={word} onChange={e => setWord(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addWord() } }} onBlur={addWord} /></Line>}
            {hint('Every new message goes to the agent, all in one chat, so it remembers the earlier ones. It replies in a thread only when a message needs attention. With a decision model set, messages that plainly need nothing are skipped first, for a fraction of a cent.')}
          </>}
          <Checkbox checked={!!config.skip_others} onChange={on => set({ skip_others: on })}>
            <Text fontSize="13.5px">Skip thread replies addressed to someone else <Text as="span" color="fg.muted">— off: the agent reads them and stays quiet unless asked</Text></Text></Checkbox>
          {kind !== 'schedule' && uses}
          {kind !== 'schedule' && channelHelp}
        </Flex>
        <Flex direction="column" gap="14px" w="320px">
          <Flex direction="column" align="flex-end" gap="8px" p="14px" borderWidth="1px" borderColor="border.default" borderRadius="12px">
            <Text {...LABEL} alignSelf="flex-start">How it lands in the agent’s thread</Text>
            <Flex align="center" gap="6px" fontSize="11.5px" color="fg.muted">
              <SourceChip icon={kind === 'schedule' ? <Zap size={11} /> : <AtSign size={11} />}>{preview.src}</SourceChip>{preview.who}</Flex>
            <Box bg="accent.subtle" px="14px" py="9px" borderRadius="12px" fontSize="14px">{preview.text}</Box>
            <Text alignSelf="flex-start" fontSize="12px" color="fg.muted">Runs {selected?.name ?? 'the agent'}. If it’s still running, the new task queues.</Text>
          </Flex>
          {kind !== 'schedule' && <Flex direction="column" gap="6px" p="10px 12px" borderWidth="1px" borderColor="border.default" borderRadius="12px" fontSize="13px">
            <Text {...LABEL}>Connections</Text>
            <Flex align="center" gap="8px" minH="26px"><Box color={slackReady ? 'accent.solid' : 'fg.subtle'}>{slackReady ? <Check size={14} /> : <CircleAlert size={14} />}</Box>
              <Text flex="1">Slack</Text>
              {slackReady ? <Text fontSize="12px" color="fg.muted">listening</Text>
                : <Button size="sm" variant="outline" h="26px" onClick={onConnections}>Set up</Button>}</Flex>
            <Flex align="center" gap="8px" minH="26px" color="fg.muted"><Plus size={14} /><Text flex="1">Add a source</Text>
              <Button size="sm" variant="outline" h="26px" disabled title="Coming soon">Connect</Button></Flex>
          </Flex>}
        </Flex>
      </Flex>}
      {others.length > 0 && <Box maxW="820px" px="20px" py="12px" borderRadius="14px" bg="warning.subtle" borderWidth="1px" borderColor="warning.solid/30" fontSize="13px">
        <Text fontWeight={600} color="warning.solid">{others.length === 1 ? 'Another trigger catches' : `${others.length} other triggers catch`} the same messages</Text>
        <Text mt="2px">{others.map(o => `${o.agent_name} (${o.kind === 'router' ? 'router, ' : ''}${o.config.channel_id === '*' ? 'any channel' : `#${o.config.channel_name || o.config.channel_id}`})`).join(', ')}.</Text>
        <Text mt="4px" color="fg.muted">{CLASH_RULE}</Text>
      </Box>}
      {!PLACEHOLDER.includes(kind) && <Flex align="center" wrap="wrap" gap="8px 12px" maxW="820px" p="14px 20px" borderWidth="1px" borderColor="border.default" borderRadius="14px">
        <Box flex="1 1 260px" minW="0"><Text fontSize="14px" fontWeight={600}>Permissions for these runs</Text>
          <Text fontSize="12.5px" color="fg.muted">{config.approvals ? APPROVALS_SAID[config.approvals]
            : `${selected?.name ?? 'The agent'}’s own setting: ${APPROVALS_SAID[selected?.approvals ?? 'ask']}`} Nobody may be watching a triggered run, so Ask me pauses it until someone answers.</Text></Box>
        <SegmentedControl size="sm" value={config.approvals ?? 'agent'} items={[{ value: 'agent', label: 'Agent’s setting' }, ...APPROVALS]}
          onChange={v => set({ approvals: v === 'agent' ? undefined : v as Approvals })} />
      </Flex>}
      {error && <Text role="alert" color="danger.solid">{error}</Text>}
      {trigger && !PLACEHOLDER.includes(kind) && <Flex gap="8px" align="center">
        {confirmDelete ? <Flex gap="8px" align="center" role="alertdialog" aria-label="Delete this trigger?"><Text fontSize="13.5px">Delete this trigger?</Text><Button size="sm" variant="danger" disabled={busy} onClick={() => void remove()}>Delete</Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirmDelete(false)}>Keep it</Button></Flex>
          : <Button size="sm" variant="ghost" color="danger.solid" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete trigger</Button>}
      </Flex>}
    </Flex>
  </Flex>
}
