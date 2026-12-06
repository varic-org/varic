// A project's AI providers (Settings › AI): which AI accounts this project may bill and how each
// one is connected — the one connect list (`components/ConnectProvider`) for this project.
import { useCallback, useEffect, useState } from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { Lock, TriangleAlert } from '@varic/ui/icons'
import { ProviderList, useSavedTarget } from '../../../components/ConnectProvider'
import { projectHolder } from '../../../components/ConnectProvider/holders'
import { isHeld } from '../../../components/ConnectProvider/target'
import { devtoolsService } from '../../../services'
import { agentsLocalService, onBox } from '../../../services/agentsLocalService'
import type { LocalAgent } from '../../../services/agentsLocalTypes'
import { PROVIDERS } from '../../../providers/registry'
import { DecisionModelCard } from './DecisionModelCard'
import { harnessProviders } from '../Harness/harnessDefs'

interface AIProvidersProps {
  projectId: number
  /** The card opened on its models (`?open=endpoint`: My model). */
  open?: string
}

export default function AIProviders({ projectId, open }: AIProvidersProps) {
  const local = !onBox()
  const target = useSavedTarget({ projectId })
  const [agents, setAgents] = useState<LocalAgent[]>([])
  // What spends each provider besides agents: the project's harness and AI Chat's default.
  const [spenders, setSpenders] = useState<{ harness: string; harnessUses: string[]; chat: string } | null>(null)
  useEffect(() => {
    Promise.all([devtoolsService.getProject(projectId), devtoolsService.listHarnesses(projectId)]).then(([p, list]) => {
      const id = p.harness_id ?? ({ low: 'fast', medium: 'balanced', high: 'quality' } as Record<string, string>)[p.intelligence_level]
      const h = list.harnesses.find(x => x.id === id)
      const chat = list.models.find(m => m.id === list.chat_default_model)?.provider ?? ''
      setSpenders({ harness: h ? `${h.name} harness` : '', harnessUses: h ? harnessProviders(list.models, h) : [], chat })
    }).catch(() => setSpenders(null))
    if (local) agentsLocalService.listAgents().then(rows => setAgents(rows.filter(a => a.project_id === projectId))).catch(() => {})
  }, [local, projectId])

  const usedBy = useCallback((key: string) => {
    const n = agents.filter(a => a.provider === key).length
    return [spenders?.harnessUses.includes(key) && spenders.harness, n && `${n} agent${n === 1 ? '' : 's'}`,
      spenders?.chat === key && 'AI Chat'].filter(Boolean).join(' · ')
  }, [agents, spenders])
  const none = target?.ready && !target.error && !PROVIDERS.some(p => isHeld(target.held(p.id)))

  return <Flex direction="column" gap="12px" maxW="1000px">
    <Flex align="flex-end" gap="16px" mb="6px">
      <Box flex="1"><Text fontSize="13.5px" color="fg.muted">This project’s own keys — only this project uses them.</Text></Box>
      <Flex align="center" gap="6px" px="10px" py="5px" fontSize="12.5px" color="fg.muted" bg="bg.subtle" borderWidth="1px" borderColor="border.default" borderRadius="8px">
        <Lock size={14} />{local ? 'Keys stay on this computer' : 'Keys are encrypted on varic’s servers'}</Flex>
    </Flex>
    {none && <Flex role="status" align="center" gap="10px" px="14px" py="10px" borderRadius="10px" borderWidth="1px" borderColor="warning.solid/30"
      bg="warning.subtle" color="warning.solid" fontSize="13px"><TriangleAlert size={14} />
      Nothing connected yet — agents and AI Chat in this project can’t run until you connect at least one account.</Flex>}
    {/* The same card as Settings › AI providers, its one line this project's own (R623). */}
    {target && <ProviderList scope={{ projectId }} usedBy={usedBy} open={open} holders={{ workspace: '', list: [projectHolder(projectId, target, local)] }} />}
    {target?.ready && <DecisionModelCard projectId={projectId} holds={p => target.held(p).key} refused={p => target.held(p).check?.ok === false} />}
  </Flex>
}
