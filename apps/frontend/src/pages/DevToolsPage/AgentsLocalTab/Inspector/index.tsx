// The right pane of an agent's page: everything it is set to, changed in place. Each change saves
// at once (a partial PATCH) and shows while it saves; a refused one goes back and says why. Saves go
// out one after another, so the server ends on the last click, and a setting shows its newest value
// until its newest save settles.
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Box, Button, Flex, Text } from '@varic/ui'
import { Brain, ChevronRight } from '@varic/ui/icons'
import { agentsLocalService as service, onBox } from '../../../../services/agentsLocalService'
import type { AgentInput, AgentProvider, AgentsHealth, LocalAgent } from '../../../../services/agentsLocalTypes'
import type { AgentTrigger } from '../../../../services/agentsTriggerTypes'
import { extractError } from '../../../../utils/apiError'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { modelIdLabel } from '../../../../components/ModelPicker/gateway'
import { hasSaved, prefilled, writeSaved } from '../AiCreate/saved'
import type { Setup } from '../AgentSetup'
import { AgentSources } from '../AgentSources'
import { builderLine, sourcesHref } from '../sourceAccess'
import { agentScope } from '../agentScope'
import { CanTouch } from './CanTouch'
import { ModelSection } from './ModelSection'
import { PostsTo } from './PostsTo'
import { RunsOn } from './RunsOn'
import { isExtensionBuilder } from '../extensionBuilder'
import { StartsWhen } from './StartsWhen'
import { LABEL, ROW, SMALL, Section } from './parts'
import { canLine, plainText, sourcesLine, startsLine } from './summary'

const NAMES: Partial<Record<keyof AgentInput, string>> = { network: 'Internet access', sandbox: 'Run in a sandbox', worktree: 'Own worktree per chat',
  tools: 'what it can touch', approvals: 'Before risky steps', rules: 'the command rules', repos: 'its repos', workdir: 'its folder', sources: 'its sources', posts_to: 'where it posts',
  model: 'its model', provider: 'its model', box_id: 'its worker', proactive: 'the Scheduled check' }
/** The setting a save changed, for its error. */
export const settingName = (patch: Partial<AgentInput>) =>
  Object.keys(patch).map(k => NAMES[k as keyof AgentInput]).find(Boolean) ?? 'that change'

interface InspectorProps {
  agent: LocalAgent
  triggers: AgentTrigger[] | null
  /** Every agent of the page, for a router's routes. */
  agents: LocalAgent[]
  failed: Set<number>
  providers: AgentProvider[] | null
  health: AgentsHealth | null
  setup: Setup | null
  checked: string
  onCheck: () => void
  onSaved: (agent: LocalAgent) => void
  onInstructions: () => void
  onTriggers: () => void
  onTriggersChanged: () => Promise<void> | void
  onFlipTrigger: (id: number, enabled: boolean) => Promise<void>
  onRun: (agentId: number, turnId: number) => void
  onMemory: () => void
  onDelete: () => void
  /** In its setup: the center edits its instructions, and its model starts on the first one ready here. */
  isNew?: boolean
  /** Create via AI filled these sections in; `n` changes each time. */
  filled?: { sections: string[]; n: number } | null
}

/** A filled section's brief mark: a background that fades back, at once where motion is reduced. */
const flashing = (sections: string[]) => ({
  '& > section': { transition: 'background-color 1.2s ease-out', '@media (prefers-reduced-motion: reduce)': { transition: 'none' } },
  ...Object.fromEntries(sections.map(t => [`& > section[aria-label="${t}"]`, { bg: 'accent.subtle', transition: 'none' }])),
})

export function Inspector({ agent: saved, triggers, agents, failed, onTriggersChanged, onFlipTrigger, onRun, providers, health, setup, checked, onCheck, onSaved, onInstructions, onTriggers, onMemory, onDelete, isNew, filled }: InspectorProps) {
  const navigate = useNavigate()
  const [pending, setPending] = useState<Partial<AgentInput>>({})
  const [error, setError] = useState('')
  const agent = { ...saved, ...pending } as LocalAgent
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const newest = useRef<Record<string, number>>({})
  const count = useRef(0)
  const save = (patch: Partial<AgentInput>, byHand = true): Promise<boolean> => {
    if (byHand && hasSaved(saved.id)) writeSaved(saved.id, { changed: true })
    const n = ++count.current, keys = Object.keys(patch)
    keys.forEach(k => { newest.current[k] = n })
    setError('')
    setPending(p => ({ ...p, ...patch }))
    const settle = () => setPending(p => Object.fromEntries(Object.entries(p).filter(([k]) => !keys.includes(k) || newest.current[k] !== n)))
    const run = async () => {
      try { onSaved(await service.updateAgent(saved.id, patch)); return true }
      catch (e) { setError(`Could not save ${settingName(patch)}. ${extractError(e, 'Try again.')}`); return false }
      finally { settle() }
    }
    const done = queue.current.then(run)
    queue.current = done
    return done
  }
  // Moved to another place (Works on): its model starts over on the first one ready there.
  const [moved, setMoved] = useState(false)
  const saveWhere = (patch: Partial<AgentInput>) => { if ('project_id' in patch) setMoved(true); return save(patch) }
  const bot = pageHandle()
  const mine = triggers ?? []
  const general = agent.name === 'General'
  const model = agent.model ? modelIdLabel(agent.model, agent.provider) : ''
  const ready = onBox() || (health ? !!(health.sandbox?.image && health.sandbox.ready) : null)
  const [flash, setFlash] = useState<string[]>([])
  useEffect(() => {
    if (!filled) return
    setFlash(filled.sections)
    const t = window.setTimeout(() => setFlash([]), 1600)
    return () => window.clearTimeout(t)
  }, [filled?.n])
  return <Box as="aside" aria-label="Capabilities" px="20px" pb="24px" css={flashing(flash)}>
    <Box py="14px">
      <Flex align="center" gap="8px" mb="4px"><Text {...LABEL}>What it does</Text>
        {filled && <Badge tone="accent" ml="auto">Filled by AI</Badge>}</Flex>
      <Text fontSize="15px" lineHeight="1.5">{startsLine(agent, mine, bot)} {canLine(agent)} {model ? `Uses ${model}.` : 'No model chosen yet.'}</Text>
    </Box>
    {error && <Text role="alert" fontSize="12.5px" color="danger.solid" pb="10px">{error}</Text>}
    {!isNew && <Section title="Instructions" aside={<Button variant="link" size="sm" fontSize="12.5px" onClick={onInstructions}>Edit</Button>}>
      <Text fontSize="13.5px" lineHeight="1.5" lineClamp={3} color={agent.instructions ? 'fg.default' : 'fg.muted'}>
        {general ? 'Answers anything about this project.' : plainText(agent.instructions) || 'No instructions yet.'}</Text>
    </Section>}
    <StartsWhen agent={agent} agents={agents} triggers={mine} failed={failed} bot={bot} onTriggers={onTriggers} onSave={save}
      onChanged={onTriggersChanged} onFlip={onFlipTrigger} onRun={onRun} />
    <CanTouch agent={agent} ready={ready} onSave={saveWhere} onCheck={onCheck}
      untouched={triggers !== null && !mine.length && !agent.last_turn && !agent.working} />
    <Section title="Sources" aside={sourcesLine(agent.sources)}>
      <Text px="8px" {...SMALL}>What it can ask while it works. Read only unless you say so.</Text>
      {!isNew && <Text px="8px" {...SMALL}>{builderLine(agent.built_by)}</Text>}
      <Box mx="-16px"><AgentSources scope={agentScope(agent)} agentId={agent.id} value={agent.sources} disabled={false} onChange={sources => void save({ sources })} /></Box>
      <Button alignSelf="flex-start" variant="link" size="sm" fontSize="12.5px" ml="8px" onClick={() => navigate(sourcesHref())}>Manage sources ›</Button>
    </Section>
    <PostsTo agent={agent} onSave={posts_to => save({ posts_to })} />
    <ModelSection prefill={isNew || moved} onPrefill={p => { prefilled(saved.id, p); void save(p, false) }} agent={agent} providers={providers} health={health} setup={setup} checked={checked} onCheck={onCheck} onSave={save} />
    <RunsOn agent={agent} onSave={save} />
    <Section title="Memory">
      <Button {...ROW} onClick={onMemory}><Brain size={14} /><Text flex="1" fontSize="13.5px">Notes, people and skills it keeps</Text><ChevronRight size={14} /></Button>
    </Section>
    {!general && <Box pt="16px" borderTopWidth="2px" borderColor="fg.muted/40">
      {isExtensionBuilder(agent)
        ? <Text px="8px" {...SMALL}>The Chrome extension builds with this agent, so it cannot be deleted. You can change its instructions, model and skills.</Text>
        : <Button size="sm" variant="ghost" color="danger.solid" disabled={agent.working > 0} onClick={onDelete}>Delete agent</Button>}</Box>}
  </Box>
}
