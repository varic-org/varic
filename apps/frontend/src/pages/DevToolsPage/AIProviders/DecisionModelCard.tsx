// The decision model (devtools/decide.py): the fast model the Slack router and auto-approvals ask.
// The options are the registry's decision models (`decides`), in the order Automatic tries them.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, Input, Select, Text } from '@varic/ui'
import { Split } from '@varic/ui/icons'
import { devtoolsService } from '../../../services'
import { agentsLocalService } from '../../../services/agentsLocalService'
import type { DecisionOption } from '../../../services/devtoolsService/projectTypes'
import { extractError } from '../../../utils/apiError'
import { PROVIDERS, providerLabel, providerVendor } from '../../../providers/registry'
import type { ProviderId } from '../../../providers/types'

const OTHER = 'llm:'
/** The Decisions APIs, in the order Automatic tries them. */
const OPTIONS: DecisionOption[] = PROVIDERS.filter(p => p.decides).sort((a, b) => a.decides!.rank - b.decides!.rank)
  .map(p => ({ id: p.decides!.model, provider: p.id, label: p.decides!.label, model: p.decides!.name }))

export function DecisionModelCard({ projectId, holds, refused }: {
  projectId: number
  holds: (provider: ProviderId) => boolean
  /** This project's own key for the provider was refused at its vendor's last check. */
  refused?: (provider: ProviderId) => boolean
}) {
  const [saved, setSaved] = useState<string | null>(null)
  const [choice, setChoice] = useState('')
  const [model, setModel] = useState('')
  const [error, setError] = useState('')
  const [shared, setShared] = useState<string[] | 'failed' | null>(null)  // the workspace's keys, which a project falls back to
  useEffect(() => {
    devtoolsService.getProject(projectId).then(p => {
      const v = p.decision_model ?? ''
      setSaved(v); setChoice(v.startsWith(OTHER) ? OTHER : v); setModel(v.startsWith(OTHER) ? v.slice(OTHER.length) : '')
    }).catch(() => setSaved(''))
    agentsLocalService.workspaceKeys(projectId).then(w => setShared(w.keys.map(k => k.provider))).catch(() => setShared('failed'))
  }, [projectId])
  if (saved === null || shared === null) return null
  const unread = shared === 'failed'
  const has = (p: string) => holds(p as ProviderId) ? 'this project’s' : !unread && shared.includes(p) ? 'the workspace’s' : ''
  // A key its vendor refused still "has a key": say so, or the line names a model that cannot answer.
  const bad = (p: string) => (holds(p as ProviderId) && refused?.(p as ProviderId) ? `, which ${providerVendor(p)} refused — replace it above` : '')
  const runs = (o: DecisionOption) => `${o.label} (${o.model}) on ${has(o.provider)} ${providerLabel(o.provider)} key${bad(o.provider)}`
  const unknown = saved !== '' && !saved.startsWith(OTHER) && !OPTIONS.some(o => o.id === saved)
  const now = (v: string, needs: string[]) => {
    if (unread && !needs.some(p => holds(p as ProviderId))) return 'Couldn’t read the workspace’s keys, so it isn’t known which model runs.'
    if (unknown) return `Saved: ${v}`
    if (v === '') {
      const first = OPTIONS.find(o => has(o.provider))
      return `Automatic picks the first of ${OPTIONS.map(o => o.label).join(', ')} that has a key. Now: ${first ? runs(first) : 'nothing, add one of those keys'}.`
    }
    if (v.startsWith(OTHER)) {
      const name = v.slice(OTHER.length)
      const provider = name.split('/')[0]
      const owner = has(provider)
      return owner ? `Now: the chat model ${name} on ${owner} ${providerLabel(provider)} key.` : `The saved chat model ${name} can’t run: ${providerLabel(provider)} has no key. Add one, or pick another option.`
    }
    const o = OPTIONS.find(x => x.id === v)!
    return has(o.provider) ? `Now: ${runs(o)}.` : `The saved choice, ${o.label} (${o.model}), can’t run: there is no ${providerLabel(o.provider)} key. Add one, or pick Automatic.`
  }
  const needs = (v: string) => v.startsWith(OTHER) ? [v.slice(OTHER.length).split('/')[0]] : OPTIONS.filter(o => !v || o.id === v).map(o => o.provider)
  const value = choice === OTHER ? `${OTHER}${model.trim()}` : choice
  const save = async () => {
    try { setSaved((await devtoolsService.setDecisionModel(projectId, value)).decision_model ?? value); setError('') }
    catch (e) { setError(extractError(e, 'Couldn’t save the decision model.')) }
  }
  return <Flex direction="column" gap="8px" px="16px" py="12px" borderWidth="1px" borderColor="border.default" borderRadius="14px" bg="bg.canvas">
    <Flex align="center" gap="12px">
      <Flex align="center" justify="center" w="34px" h="34px" borderRadius="9px" bg="bg.hover" borderWidth="1px" borderColor="border.default" color="fg.default"><Split size={16} /></Flex>
      <Box flex="1" minW="0"><Text fontWeight={600} fontSize="15px">Decision model</Text>
        <Text fontSize="12.5px" color="fg.muted">Picks the agent for a Slack message and judges auto-approvals. Fast and cheap: a few cents per thousand decisions.</Text></Box>
      <Select size="sm" w="auto" value={choice} aria-label="Decision model" onChange={e => setChoice(e.target.value)}>
        <option value="">Automatic</option>
        {unknown && <option value={saved}>{saved}</option>}
        {OPTIONS.map(o => <option key={o.id} value={o.id} disabled={!unread && !has(o.provider)}>
          {o.label} · {o.model}{unread || has(o.provider) ? '' : ` — add an ${providerLabel(o.provider)} key`}</option>)}
        <option value={OTHER}>A chat model (slower, costs more)</option>
      </Select>
    </Flex>
    <Flex align="center" gap="8px" pl="46px" wrap="wrap">
      <Text fontSize="12.5px" color="fg.muted">{now(saved, needs(saved))}</Text>
      {choice === OTHER && <Input size="sm" maxW="320px" fontFamily="mono" aria-label="Model" placeholder="openai/gpt-5.4-nano"
        value={model} onChange={e => setModel(e.target.value)} />}
      {value !== saved && <Button size="sm" onClick={() => void save()} disabled={choice === OTHER && !model.trim()}>Save</Button>}
      {error && <Text role="alert" color="danger.solid" fontSize="12.5px">{error}</Text>}
    </Flex>
  </Flex>
}
