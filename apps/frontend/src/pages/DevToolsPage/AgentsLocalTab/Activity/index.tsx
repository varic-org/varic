// An agent's Activity tab: how its last 7 days went, what it is doing now, and every run.
import { EXTENSION_NO_RUNS, isExtensionBuilder } from '../extensionBuilder'
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, SegmentedControl, Text } from '@varic/ui'
import { TriangleAlert, Zap } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentTurn, LocalAgent, SentMessage } from '../../../../services/agentsLocalTypes'
import { agentsTriggerService } from '../../../../services/agentsTriggerService'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { extractError } from '../../../../utils/apiError'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { useAgentActivity } from '../useAgentActivity'
import { RUN_NOW, filterRuns, runCounts, runRows } from '../runRows'
import type { RunFilter } from '../runRows'
import { isActive } from '../turnPolling'
import { triggerLabel } from '../triggerPresentation'
import { HealthStrip } from './HealthStrip'
import { NowCard } from './NowCard'
import { RunDetail } from './RunDetail'
import { OlderRuns, RunsTable } from './RunsTable'

interface ActivityViewProps {
  agent: LocalAgent
  triggers: AgentTrigger[]
  blocked: string
  /** The run open in detail; null shows the list. */
  runId: number | null
  onRun: (id: number | null) => void
  onChat: (session: number) => void
  onTrigger: (id: number) => void
  onRefresh: () => void
}

export function ActivityView({ agent, triggers, blocked, runId, onRun, onChat, onTrigger, onRefresh }: ActivityViewProps) {
  const { turns, more, usage, error, reload, loadOlder } = useAgentActivity(agent)
  const [filter, setFilter] = useState<RunFilter>('all')
  const [failure, setFailure] = useState('')
  // The open run, kept when newer runs push it off the page the poll reads.
  const listed = runId !== null ? turns?.find(t => t.id === runId) : undefined
  const [kept, setKept] = useState<AgentTurn | null>(null)
  const loaded = turns !== null, inList = !!listed
  useEffect(() => {
    if (runId === null || inList || !loaded) return
    let live = true
    service.getTurn(runId).then(t => { if (live) setKept(t) }).catch(e => { if (live) setFailure(extractError(e, 'Could not open that run.')) })
    return () => { live = false }
  }, [runId, inList, loaded])
  const open = listed ?? (kept?.id === runId ? kept : undefined)
  const rows = runRows(open && !listed ? [...turns ?? [], open] : turns ?? [], triggers, usage?.recent ?? [], pageHandle())
  const act = async <T,>(fn: () => Promise<T>, said: string): Promise<T | undefined> => {
    try { setFailure(''); const out = await fn(); await reload(); onRefresh(); return out } catch (e) { setFailure(extractError(e, said)) }
  }
  // A retry opens its new run; one that waits behind its chat's run is not a run yet: back to the list.
  const retried = async (sent: () => Promise<SentMessage>) => {
    const s = await act(sent, 'Could not retry the task.')
    if (s) onRun(s.turn_id)
  }
  const actions = {
    onSettled: () => { void reload(); onRefresh() },
    onCancel: (id: number) => act(() => service.cancelTurn(id), 'Could not stop it.'),
    onRetry: (id: number) => retried(() => service.retryTurn(id)),
    onRetryWith: (t: AgentTurn, model: string) => retried(() => service.startTurn(agent.id, t.prompt, t.session, { ...t.settings, model,
      effort: t.settings?.effort ?? agent.effort, tools: t.settings?.tools ?? agent.tools })),
    onTrigger,
  }
  const schedule = triggers.find(t => t.enabled && t.kind === 'schedule')
  const [starting, setStarting] = useState(false)
  const runNow = async () => {
    setStarting(true)
    await act(async () => {
      const turn = schedule ? (await agentsTriggerService.test(schedule.id)).turn_id
        : (await service.startTurn(agent.id, RUN_NOW)).turn_id
      if (turn) onRun(turn)
    }, 'Could not start a run.')
    setStarting(false)
  }

  const openRow = open && rows.find(r => r.id === open.id)
  // Back from a run, focus returns to its row.
  const list = useRef<HTMLDivElement>(null)
  const back = useRef<number | null>(null)
  const shownDetail = !!(open && openRow)
  useEffect(() => {
    if (shownDetail || back.current === null) return
    list.current?.querySelector<HTMLElement>(`[data-run="${back.current}"]`)?.focus()
    back.current = null
  }, [shownDetail])
  // Older runs land below: focus goes to the first one shown, else stays on the button.
  const [landed, setLanded] = useState<number[] | null>(null)
  useEffect(() => {
    if (!landed) return
    const at = landed.map(id => list.current?.querySelector<HTMLElement>(`[data-run="${id}"]`)).find(Boolean)
    ;(at ?? list.current?.querySelector<HTMLElement>('[data-older]'))?.focus()
    setLanded(null)
  }, [landed])
  // A run that ends is said once: finished or failed.
  const [ended, setEnded] = useState('')
  const active = useRef(new Set<number>())
  const activeKey = rows.filter(r => isActive(r.status)).map(r => r.id).join(',')
  useEffect(() => {
    const done = rows.find(r => active.current.has(r.id) && !isActive(r.status))
    if (done) setEnded(done.status === 'failed' ? 'Run failed' : done.status === 'cancelled' ? 'Run stopped' : 'Run finished')
    active.current = new Set(activeKey ? activeKey.split(',').map(Number) : [])
  }, [activeKey])
  const failed = failure && <Text role="alert" fontSize="13px" color="danger.solid">{failure}</Text>
  if (open && openRow) return <Box px="32px" py="18px">{failed}
    <RunDetail agent={agent} turn={open} row={openRow} onBack={() => { back.current = open.id; onRun(null) }} onChat={onChat} {...actions} /></Box>

  const now = rows.filter(r => isActive(r.status))
  const counts = runCounts(rows)
  const shown = filterRuns(rows, filter)
  // Counts cover the runs loaded so far; older ones load on demand.
  const of = more ? ` in ${rows.length} loaded` : ''
  return <Flex ref={list} direction="column" gap="16px" px="32px" py="18px" maxW="1120px">
    <Text srOnly role="status">{ended}</Text>
    <HealthStrip agent={agent} usage={usage} triggers={triggers} />
    {error && <Flex role="alert" align="center" gap="10px" p="12px 14px" borderWidth="1px" borderColor="danger.solid/30" bg="danger.subtle"
      borderRadius="10px" fontSize="13px"><Box color="danger.solid"><TriangleAlert size={16} /></Box><Text flex="1" color="fg.default">{error}</Text>
      <Button size="sm" variant="outline" onClick={() => void reload()}>Try again</Button></Flex>}
    {failed}
    {now.map(r => <NowCard key={r.id} run={r} onOpen={() => onRun(r.id)} onStop={() => actions.onCancel(r.id)} onSettled={actions.onSettled} />)}
    <Flex align="center" gap="12px" wrap="wrap">
      <Text as="h2" fontSize="15px" fontWeight={600}>Runs</Text>
      {rows.length > 0 && <SegmentedControl size="sm" semantics="radio" aria-label="Show runs" value={filter} onChange={v => setFilter(v as RunFilter)}
        items={[{ value: 'all', label: `All · ${counts.all}${more ? '+' : ''}` }, { value: 'failed', label: `Failed · ${counts.failed}${of}` },
          { value: 'trigger', label: `By trigger · ${counts.trigger}${of}` }]} />}
      {turns !== null && <Flex align="center" gap="10px" wrap="wrap" ml="auto">
        {blocked && <Text id="run-now-blocked" fontSize="12.5px" color="fg.muted">{blocked}</Text>}
        <Button size="sm" disabled={!!blocked || starting} aria-describedby={blocked ? 'run-now-blocked' : undefined} onClick={() => void runNow()}><Zap size={13} />Run it now</Button>
      </Flex>}
    </Flex>
    {turns === null && !error && <Text color="fg.muted">Loading runs…</Text>}
    {shown.length > 0 && <RunsTable rows={shown} onOpen={id => onRun(id)} />}
    {rows.length > 0 && !shown.length && <Text fontSize="13px" color="fg.muted">No {more ? 'loaded ' : ''}runs match this filter.</Text>}
    {more && <OlderRuns onMore={async () => setLanded(await loadOlder())} />}
    {turns !== null && !rows.length && <Flex direction="column" gap="8px" align="flex-start" p="20px" borderWidth="1px" borderStyle="dashed"
      borderColor="border.default" borderRadius="12px">
      <Text fontSize="15px" fontWeight={600}>No runs yet</Text>
      <Text fontSize="13.5px" color="fg.muted">{schedule ? `It runs ${triggerLabel(schedule, pageHandle()).toLowerCase()}, or run it now to check your instructions.`
        : triggers.length ? 'Its triggers start it, or run it now to check your instructions.'
          : isExtensionBuilder(agent) ? EXTENSION_NO_RUNS
          : 'Nothing starts it yet. Run it now to check your instructions, or add a trigger on the right.'}</Text>
    </Flex>}
  </Flex>
}
