// One card makes and edits a trigger, in the inspector's Starts when and on the Triggers page: its
// kind said as a sentence with blanks, saved by one rule (triggerConfig). New: Test it runs a paused
// draft (deleted unless added), Add turns it on and shows a webhook's URL once. Existing: Save, Pause
// or Resume, Test it, Run with… (a webhook whose prompt takes fields), Delete after a confirm.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Input, Modal, ModalBody, ModalFooter, ModalHeader, ModalTitle, OptionSelect, Switch, Text } from '@varic/ui'
import { onBox } from '../../../../services/agentsLocalService'
import type { Approvals, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger, TriggerConfig } from '../../../../services/agentsTriggerTypes'
import { agentsTriggerService as service } from '../../../../services/agentsTriggerService'
import { extractError } from '../../../../utils/apiError'
import { handle } from '../../../../components/SlackConnect/model'
import { CopyButton } from '../CopyButton'
import { APPROVALS, APPROVALS_SAID } from '../RulesCard'
import { SAMPLE, webhookReach } from '../WebhookFields'
import { cardKind, triggerBody, triggerValid, wireKind, type CardKind } from '../triggerConfig'
import { agentScope } from '../agentScope'
import { CLASH_RULE, channelText, clashes, scheduleLabel, triggerLabel, triggerName, owned } from '../triggerPresentation'
import { useTriggerSlack, useTriggerTeams } from '../triggerSlack'
import { isTeamsChannel } from '../../../../components/TeamsConnect/model'
import { KIND_ICON, KINDS, KindMenu } from './triggerKinds'
import { DAYS, FIELD, TriggerFields, oftenOf, whenOf } from './TriggerFields'
import { githubSample } from './GitHubFields'
import { RunWith } from './RunWith'
import { SMALL } from './parts'

interface TriggerCardProps {
  /** The agent a new trigger runs (changeable in the card). */
  agentId: number
  agents: LocalAgent[]
  /** New: the kind picked. */
  kind?: CardKind
  /** Existing: the trigger to edit. */
  trigger?: AgentTrigger
  bot: string
  onClose: () => void
  /** Something saved (added, edited, paused or resumed): the page's lists reload. */
  onChanged: () => void
  /** Turn it on or off, for a page that shares one list of triggers; else the card saves it itself. */
  onFlip?: (id: number, enabled: boolean) => Promise<void>
  onDeleted: (id: number) => void
  onRun: (agentId: number, turnId: number) => void
  onConnections?: () => void
  /** New: Test it saved `id` as a paused draft (true), or Add made it a trigger (false). */
  onDraft?: (id: number, draft: boolean) => void
}

/** A webhook's sample as JSON, else as the text typed. */
function payloadOf(sample: string): unknown {
  try { return JSON.parse(sample) } catch { return sample }
}

export function TriggerCard({ agentId: initialAgent, agents, kind: initialKind, trigger, bot: pageBot, onClose, onChanged, onFlip, onDeleted, onRun, onConnections, onDraft }: TriggerCardProps) {
  const cloud = onBox()
  const [kind, setKind] = useState<CardKind>(trigger ? cardKind(trigger) : initialKind ?? 'schedule')
  const [agentId, setAgentId] = useState(trigger?.agent_id ?? initialAgent)
  const [config, setConfig] = useState<TriggerConfig>({ days: DAYS.slice(0, 5), time: '09:00', tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
    prompt: '', words: [], channel_id: '*', routes: [{ name: '', description: '', agent_id: initialAgent }], ...trigger?.config })
  const [often, setOften] = useState(() => oftenOf(config))
  const [enabled, setEnabled] = useState(trigger?.enabled ?? false)
  const [made, setMade] = useState<AgentTrigger | null>(null)
  const [url, setUrl] = useState('')
  const [sample, setSample] = useState(SAMPLE)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [runWith, setRunWith] = useState(false)
  const [every, setEvery] = useState<AgentTrigger[]>([])
  const workspaceId = agents[0]?.workspace_id
  useEffect(() => { service.list(workspaceId).then(setEvery).catch(() => setEvery([])) }, [workspaceId])
  // Opened from a row or the Add trigger menu, which it replaces: focus its first field.
  const card = useRef<HTMLDivElement>(null)
  const keep = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const first = (q: string) => card.current?.querySelector<HTMLElement>(q)
    const timer = window.setTimeout(() => (first('input:not([type="checkbox"]), textarea, button[role="combobox"]') ?? first('button'))?.focus())
    return () => window.clearTimeout(timer)
  }, [])
  // A new trigger's Test it saves a paused draft per kind; one never added is deleted on close.
  const drafts = useRef(new Map<CardKind, number>())
  const discard = () => {
    const ids = [...drafts.current.values()]
    drafts.current.clear()
    return Promise.all(ids.map(id => service.remove(id).catch(() => {})))
  }
  useEffect(() => () => void discard(), [])
  const selected = agents.find(a => a.id === agentId)
  const slack = useTriggerSlack(selected?.project_id ?? null, selected?.workspace_id ?? null)
  const teams = useTriggerTeams(selected?.project_id ?? null, selected?.workspace_id ?? null)
  // The handle people write: the Teams bot's in a Teams channel, else Slack's.
  const bot = isTeamsChannel(config.channel_id) && teams.connection?.bot_name ? teams.connection.bot_name
    : slack.connection ? handle(slack.connection, cloud ? 'cloud' : 'computer') : pageBot
  // The examples name the apps listening here; with none, the ones this workspace can have.
  const apps = [slack.ready && 'Slack', teams.ready && 'Teams'].filter(Boolean).join(' or ')
    || (teams.connection?.available === false ? 'Slack' : '')
  const set = (patch: Partial<TriggerConfig>) => setConfig(c => ({ ...c, ...patch }))
  const draft = { kind, agentId, config, when: whenOf(often) }
  const onTeams = teams.ready
  // The chat app the picked channel is in must be listening; anywhere needs one that is.
  const chatReady = isTeamsChannel(config.channel_id) ? onTeams : slack.ready || (onTeams && config.channel_id === '*')
  const valid = triggerValid({ ...draft, slackReady: chatReady })
  // Run with… fills the saved prompt, so it waits for a changed card to be saved.
  const saved = useRef(trigger ? JSON.stringify(triggerBody(draft)) : '')
  const unsaved = !!trigger && JSON.stringify(triggerBody(draft)) !== saved.current
  const testBody = (): unknown => payloadOf(kind === 'github' && config.github ? githubSample(config.github.event, config.github.repo, config.github.label) : sample)
  const others = clashes(every, wireKind(kind), config.channel_id, trigger?.id ?? made?.id)
  const title = KINDS.find(k => k.kind === kind)!.name
  const Icon = KIND_ICON[kind]

  const work = async (job: () => Promise<void>, failure: string) => {
    setBusy(true); setError('')
    try { await job() } catch (e) { setError(extractError(e, failure)) } finally { setBusy(false) }
  }
  const save = (test: boolean, on = !test) => work(async () => {
    const id = trigger?.id ?? made?.id ?? drafts.current.get(kind)
    const body = { ...triggerBody(draft), enabled: on || (trigger ? enabled : false) }
    const saved = id ? await service.update(id, body) : await service.create(body)
    if (saved.url) setUrl(saved.url)
    if (!trigger) {
      if (test) drafts.current.set(kind, saved.id); else drafts.current.delete(kind)
      onDraft?.(saved.id, test)
    }
    if (test) {
      const run = await service.test(saved.id, wireKind(kind) === 'webhook' ? testBody() : undefined)
      onRun(saved.agent_id, run.turn_id)
    } else if (trigger) { onChanged(); onClose() }
    else { setMade({ ...saved, url: saved.url ?? url }); onChanged() }
  }, test ? 'Could not test the trigger.' : 'Could not save the trigger.')
  const testMade = () => work(async () => {
    const run = await service.test(made!.id, made!.kind === 'webhook' ? testBody() : undefined)
    onRun(made!.agent_id, run.turn_id)
  }, 'Could not test the trigger.')
  const flip = (on: boolean) => work(async () => { setEnabled(on); try { if (onFlip) await onFlip(trigger!.id, on); else { await service.update(trigger!.id, { enabled: on }); onChanged() } } catch (e) { setEnabled(!on); throw e } },
    'Could not change the trigger.')
  const remove = () => work(async () => { await service.remove(trigger!.id); onDeleted(trigger!.id) }, 'Could not delete the trigger.')
  const newUrl = () => work(async () => setUrl((await service.newUrl(trigger!.id)).url), 'Could not make a new URL.')
  const cancel = async () => { setBusy(true); await discard(); onClose() }
  const starts = kind === 'schedule' ? (whenOf(often) === 'repeat' && !config.every ? 'Every … min' : whenOf(often) === 'cron' && !config.cron?.trim() ? 'Cron …'
    : scheduleLabel(triggerBody(draft).config)) : triggerLabel({ ...triggerBody(draft), id: 0 } as AgentTrigger, bot)
  const lands = kind === 'schedule' ? config.prompt || 'your prompt' : kind === 'match' ? `…${config.words?.[0] || 'prod down'}…`
    : kind === 'watch' ? 'each new message' : `@${bot} can you look at this?`

  return <Flex ref={card} direction="column" gap="10px" mt="6px" p="12px" borderWidth="1px" borderColor="border.default" borderRadius="10px" bg="bg.canvas"
    role="group" aria-label={`${trigger ? 'Edit' : 'New'} ${title} trigger`}>
    <Flex align="center" gap="8px"><Box color="accent.solid"><Icon size={14} /></Box>
      <Text flex="1" fontSize="13px" fontWeight={600}>{title}</Text>
      {!made && <KindMenu bot={bot} apps={apps} check={false} onPick={k => k !== 'check' && setKind(k)}>
        <Button variant="link" size="sm" fontSize="12.5px" color="fg.muted">Change</Button></KindMenu>}
      {trigger && <Flex align="center" gap="6px"><Text fontSize="12px" color="fg.muted">{enabled ? 'On' : 'Paused'}</Text>
        <Switch aria-label={triggerName(trigger, bot)} checked={enabled} disabled={busy} onChange={v => void flip(v)} /></Flex>}</Flex>
    {made ? <>
      <Text fontSize="13px">Added: {triggerLabel(made, bot)}. It is on.</Text>
      {made.url && <Box>
        <Flex gap="6px"><Input {...FIELD} readOnly value={made.url} fontFamily="mono" fontSize="12px" aria-label="Webhook URL" /><CopyButton text={made.url} variant="outline" /></Flex>
        <Text fontSize="12px" color="warning.solid" mt="4px">Shown once — copy it now. Anyone with it can start this agent.</Text>
        <Text {...SMALL} mt="4px">POST a JSON body to it. {webhookReach(cloud)}</Text></Box>}
    </> : <>
      <TriggerFields kind={kind} scope={selected ? agentScope(selected) : null} config={config} set={set} often={often} onOften={setOften} agents={agents} slack={slack} teams={teams} bot={bot} cloud={cloud}
        webhook={{ url, sample, onSample: setSample, onNewUrl: trigger ? () => void newUrl() : undefined }} onConnections={onConnections} />
      {kind !== 'router' && <Flex align="center" gap="6px" fontSize="13.5px" color="fg.muted">Runs<Box flex="1"><OptionSelect size="sm" aria-label="Agent"
        placeholder="Choose agent" value={agentId ? String(agentId) : ''} items={agents.map(a => ({ value: String(a.id), label: a.name }))}
        onValueChange={v => setAgentId(Number(v))} /></Box></Flex>}
      {wireKind(kind) !== 'webhook' && <Text {...SMALL}>Lands in {owned(selected?.name ?? 'the agent')} chat as “{lands}”. If it’s still running, the new task queues.</Text>}
      <Flex align="center" gap="6px" fontSize="13.5px" color="fg.muted">Before risky steps<Box flex="1"><OptionSelect size="sm" aria-label="Permissions for these runs"
        value={config.approvals ?? 'agent'} items={[{ value: 'agent', label: 'Agent’s setting' }, ...APPROVALS]}
        onValueChange={v => set({ approvals: v === 'agent' ? undefined : v as Approvals })} /></Box></Flex>
      <Text {...SMALL}>{config.approvals ? APPROVALS_SAID[config.approvals] : `${owned(selected?.name ?? 'The agent')} own setting: ${APPROVALS_SAID[selected?.approvals ?? 'ask']}`}
        {' '}Nobody may be watching a triggered run, so Ask me pauses it until someone answers.</Text>
      {others.length > 0 && <Box role="note" p="8px 10px" borderRadius="8px" bg="warning.subtle" borderWidth="1px" borderColor="warning.solid/30" fontSize="12.5px">
        <Text fontWeight={600} color="warning.solid">{others.length === 1 ? 'Another trigger catches' : `${others.length} other triggers catch`} the same messages</Text>
        <Text>{others.map(o => `${o.agent_name} (${o.kind === 'router' ? 'router, ' : ''}${channelText(o.config)})`).join(', ')}.</Text>
        <Text color="fg.muted">{CLASH_RULE}</Text></Box>}
    </>}
    {unsaved && !!trigger?.fields?.length && <Text {...SMALL}>Save your changes to use Run with…: it fills the saved prompt.</Text>}
    {(error || slack.error) && <Text role="alert" fontSize="12.5px" color="danger.solid">{error || slack.error}</Text>}
    <Flex align="center" gap="8px" wrap="wrap" pt="10px" borderTopWidth="1px" borderColor="border.subtle">
      {made ? <><Box flex="1" /><Button size="sm" variant="outline" disabled={busy} onClick={() => void testMade()}>Test it</Button>
        <Button size="sm" onClick={onClose}>Done</Button></>
        : <>{trigger ? <Button size="sm" variant="ghost" color="danger.solid" disabled={busy} onClick={() => setConfirmDelete(true)}>Delete trigger</Button>
          : <Text {...SMALL} truncate>Starts: {starts}</Text>}<Box flex="1" />
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void cancel()}>Cancel</Button>
          {!!trigger?.fields?.length && <Button size="sm" variant="outline" disabled={busy || unsaved} onClick={() => setRunWith(true)}>Run with…</Button>}
          <Button size="sm" variant="outline" disabled={busy || !valid} onClick={() => void save(true)}>Test it</Button>
          {trigger && !enabled && <Button size="sm" variant="outline" disabled={busy || !valid} onClick={() => void save(false, true)}>Save and turn on</Button>}
          <Button size="sm" disabled={busy || !valid} onClick={() => void save(false, !trigger)}>{trigger ? 'Save' : 'Add'}</Button></>}
    </Flex>
    {trigger && runWith && <RunWith trigger={trigger} onClose={() => setRunWith(false)} onRun={onRun} />}
    {trigger && <Modal open={confirmDelete} onOpenChange={o => { if (!o) setConfirmDelete(false) }} size="sm" initialFocusEl={() => keep.current}>
      <ModalHeader><ModalTitle>Delete this trigger?</ModalTitle></ModalHeader>
      <ModalBody><Text fontSize="13.5px" color="fg.muted">{triggerLabel(trigger, bot)} stops starting {trigger.agent_name}. Its past runs stay.</Text></ModalBody>
      <ModalFooter>
        <Button ref={keep} variant="ghost" onClick={() => setConfirmDelete(false)}>Keep it</Button>
        <Button variant="danger" disabled={busy} onClick={() => { setConfirmDelete(false); void remove() }}>Delete</Button>
      </ModalFooter>
    </Modal>}
  </Flex>
}
