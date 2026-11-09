import { useCallback, useEffect, useState } from 'react'
import { Box, Button, Flex, Grid, Text } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentScope, AgentTemplate, LocalAgent, TemplateCreated } from '../../../../services/agentsLocalTypes'
import { extractError } from '../../../../utils/apiError'
import { RunsBadge, RunsDetail } from '../runsWhere'
import type { Runs } from '../runsWhere'
import { BlankCard, TemplateCard } from './Card'
import { CreatedNotice } from './Created'
import { CATEGORIES } from './labels'
import { SetupSheet } from './SetupSheet'

interface TemplateGalleryProps {
  /** Where the agent will run: a project, else the workspace (as New agent places one). */
  scope: AgentScope
  runs: Runs
  /** The workspace's name, for where it runs. */
  workspace: string
  onClose?: () => void
  onBlank: () => void
  onConnections: () => void
  onMade: (agent: LocalAgent) => void
  onOpen: (agent: LocalAgent, tryPrompt: string) => void
}

export function TemplateGallery({ scope, runs, workspace, onClose, onBlank, onConnections, onMade, onOpen }: TemplateGalleryProps) {
  const [templates, setTemplates] = useState<AgentTemplate[] | null>(null)
  const [error, setError] = useState('')
  const [picked, setPicked] = useState<string | null>(null)
  const [made, setMade] = useState<TemplateCreated | null>(null)
  const workspaceId = 'workspace_id' in scope ? scope.workspace_id : null
  const load = useCallback(() => service.templates(scope)
    .then(rows => { setTemplates(rows); setError('') })
    .catch(e => setError(extractError(e, 'Could not load the templates.'))), [scope])
  useEffect(() => { void load() }, [load])

  const template = templates?.find(t => t.key === picked)
  const tryPrompt = template?.try_prompt ?? ''
  if (made) return <CreatedNotice made={made} setup={template?.setup ?? ''} onOpen={() => onOpen(made.agent, tryPrompt)} />
  if (template) return <SetupSheet key={template.key} template={template} scope={scope} runs={runs} workspace={workspace}
    onBack={() => setPicked(null)}
    onRecheck={() => void load()} onConnections={onConnections}
    onCreated={result => {
      onMade(result.agent)
      if (result.triggers.some(t => t.url)) setMade(result)
      else onOpen(result.agent, tryPrompt)
    }} />

  return <Flex direction="column" gap="28px" maxW="960px" w="100%" mx="auto" p="28px 32px 40px">
    <Flex align="flex-start" gap="12px">
      <Box flex="1"><Flex align="center" gap="12px" wrap="wrap"><Text as="h1" fontSize="24px" fontWeight={600} letterSpacing="-0.01em">New agent</Text>
        <RunsBadge runs={runs} /></Flex>
        <RunsDetail runs={runs} workspace={workspace} workspaceId={workspaceId} />
        <Text fontSize="14px" color="fg.muted" lineHeight="1.55" mt="6px">Start from a ready-made agent, or write your own.</Text></Box>
      {onClose && <Button variant="ghost" aria-label="Close" onClick={onClose}><X size={16} /></Button>}
    </Flex>
    {error && <Flex gap="12px" align="center"><Text role="alert" color="danger.solid">{error}</Text>
      <Button variant="ghost" onClick={() => void load()}>Retry</Button></Flex>}
    {!templates && !error && <Text color="fg.muted">Loading templates…</Text>}
    <Grid templateColumns="repeat(auto-fit, minmax(260px, 1fr))" gap="28px 14px" alignItems="start">{CATEGORIES.map(c => {
      const rows = templates?.filter(t => t.category === c.key) ?? []
      return rows.length > 0 && <Box key={c.key} as="section">
        <Text fontSize="11px" fontWeight={600} letterSpacing="0.07em" textTransform="uppercase" color="fg.subtle">{c.title}</Text>
        <Text fontSize="13px" color="fg.muted" mb="10px">{c.blurb}</Text>
        <Flex direction="column" gap="14px">
          {rows.map(t => <TemplateCard key={t.key} template={t} onPick={() => setPicked(t.key)} />)}
        </Flex>
      </Box>
    })}</Grid>
    <Box as="section"><Grid templateColumns="repeat(auto-fill, minmax(260px, 1fr))" gap="14px"><BlankCard onPick={onBlank} /></Grid></Box>
  </Flex>
}
