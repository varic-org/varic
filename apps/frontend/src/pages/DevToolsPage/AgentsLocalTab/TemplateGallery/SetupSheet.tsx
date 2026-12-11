import { useEffect, useMemo, useState } from 'react'
import { Box, Button, Field, Flex, Input, OptionSelect, Text } from '@varic/ui'
import { ArrowLeft } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import { agentsTriggerService, type SlackScope } from '../../../../services/agentsTriggerService'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import type { AgentScope, AgentTemplate, TemplateCreated, TemplateInput, TemplateInputValue } from '../../../../services/agentsLocalTypes'
import type { SlackConnection } from '../../../../services/agentsTriggerTypes'
import { extractError } from '../../../../utils/apiError'
import { ModelPicker } from '../../../../components/ModelPicker'
import { useAgentModelPicker } from '../agentModels'
import type { AgentPick } from '../agentModels'
import { AgentRepos } from '../AgentRepos'
import { RunsBadge, RunsDetail } from '../runsWhere'
import type { Runs } from '../runsWhere'
import { Needs } from './Needs'

interface SetupSheetProps {
  template: AgentTemplate
  scope: AgentScope
  runs: Runs
  workspace: string
  onBack: () => void
  onRecheck: () => void
  onConnections: () => void
  onCreated: (made: TemplateCreated) => void
}

const tz = () => Intl.DateTimeFormat().resolvedOptions().timeZone

export function SetupSheet({ template, scope, runs, workspace, onBack, onRecheck, onConnections, onCreated }: SetupSheetProps) {
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(template.inputs.map(i => [i.key, i.default])))
  const [slack, setSlack] = useState<SlackConnection | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [slackError, setSlackError] = useState('')
  const [slackTry, setSlackTry] = useState(0)
  const [pick, setPick] = useState<AgentPick>({ provider: '', model: '', effort: '' })
  const [repos, setRepos] = useState<string[]>([])
  // Several AIs and none chosen: the one picked here is the one it runs on.
  const choosing = template.provider_gap === 'choose' && 'workspace_id' in scope
  const picker = useAgentModelPicker({ scope, projectId: null, workspaceId: 'workspace_id' in scope ? scope.workspace_id : null,
    enabled: choosing, disabled: busy, value: pick, onChange: setPick })
  // GitHub connected where it runs: the agent picks its own repos (a project's is the default).
  const github = template.needs.includes('github') && !template.missing.includes('github')
  const missing = [...(choosing && pick.provider ? template.missing.filter(n => n !== 'provider') : template.missing),
    ...(github && !repos.length && !('project_id' in scope) ? ['github' as const] : [])]
  const wantsSlack = template.inputs.some(i => i.kind === 'slack_channel')
  const slackMissing = template.missing.includes('slack')
  const place = 'project_id' in scope ? { project_id: scope.project_id } : { workspace_id: scope.workspace_id }
  const slackScope = useMemo((): SlackScope => 'project_id' in scope ? scope : scope.workspace_id != null ? { workspace_id: scope.workspace_id } : {}, [scope])
  useEffect(() => {
    if (!wantsSlack || slackMissing || !slackScope) return
    setSlackError('')
    agentsTriggerService.slack(slackScope, { channels: true }).then(setSlack).catch(e => setSlackError(extractError(e, 'Could not load Slack channels.')))
  }, [wantsSlack, slackMissing, slackScope, slackTry])

  const bot = slack?.bot_user || pageHandle()
  const set = (key: string, value: string) => setValues(v => ({ ...v, [key]: value }))
  const incomplete = template.inputs.some(i => !values[i.key].trim())
  const create = async () => {
    setBusy(true)
    setError('')
    const inputs: Record<string, TemplateInputValue> = {}
    for (const i of template.inputs) {
      const channel = slack?.channels.find(c => c.id === values[i.key])
      inputs[i.key] = i.kind === 'slack_channel' && channel ? { id: channel.id, name: channel.name } : values[i.key]
    }
    const ai = choosing && pick.provider ? { provider: pick.provider, model: pick.model, effort: pick.effort } : {}
    try { onCreated(await service.createFromTemplate({ ...place, ...ai, ...(repos.length ? { repos } : {}), key: template.key, inputs, tz: tz() })) }
    catch (e) { setError(extractError(e, 'Could not create the agent.')); onRecheck() }
    finally { setBusy(false) }
  }

  const control = (i: TemplateInput) => i.kind === 'slack_channel'
    ? <OptionSelect value={values[i.key]} disabled={busy || slackMissing || !slack} aria-label={i.label} onValueChange={v => set(i.key, v)}
      placeholder={slackMissing ? 'Connect Slack first' : slack?.channels.length === 0 ? `No channels yet · invite @${bot}` : 'Choose a channel'}
      items={slack?.channels.map(c => ({ value: c.id, label: `#${c.name}` })) ?? []} />
    : i.kind === 'time'
      ? <Input type="time" w="140px" aria-label={i.label} disabled={busy} value={values[i.key]} onChange={e => set(i.key, e.target.value)} />
      : <Input aria-label={i.label} disabled={busy} value={values[i.key]} onChange={e => set(i.key, e.target.value)} />

  return <Flex direction="column" minH="100%" bg="bg.canvas">
    <Flex align="center" gap="14px" px="32px" py="14px" bg="bg.subtle" borderBottomWidth="1px" borderColor="border.default">
      <Button variant="ghost" size="sm" aria-label="Back to templates" onClick={onBack}><ArrowLeft size={16} /></Button>
      <Box minW="0">
        <Flex align="center" gap="10px" wrap="wrap"><Text as="h1" fontSize="18px" fontWeight={600}>{template.title}</Text>
          <RunsBadge runs={runs} /></Flex>
        <RunsDetail runs={runs} workspace={workspace} workspaceId={'workspace_id' in scope ? scope.workspace_id : null} />
      </Box>
      <Button ml="auto" disabled={busy || missing.length > 0 || incomplete} onClick={() => void create()}>
        {busy ? 'Creating…' : 'Create agent'}</Button>
    </Flex>
    <Flex direction="column" gap="20px" maxW="640px" w="100%" mx="auto" p="24px 32px 40px">
      <Text fontSize="14px" color="fg.muted" lineHeight="1.6">{template.blurb}</Text>
      {template.inputs.length > 0 && <Flex direction="column" gap="14px" p="16px" borderWidth="1px" borderColor="border.default" borderRadius="14px">
        {template.inputs.map(i => <Field key={i.key} label={i.label}>{control(i)}</Field>)}
        {wantsSlack && !slackMissing && <Text fontSize="12.5px" color="fg.muted">Not listed? Invite @{bot} to the channel in Slack.</Text>}
      </Flex>}
      <Needs needs={template.needs} missing={missing} gap={template.provider_gap} scope={scope} runs={runs} onConnections={onConnections} onRecheck={onRecheck}
        repoPicker={github ? <AgentRepos scope={scope} value={repos} onChange={setRepos} disabled={busy} /> : undefined}
        picker={choosing && <ModelPicker {...picker} />} />
      {slackError && <Flex gap="12px" align="center"><Text role="alert" fontSize="13px" color="danger.solid">{slackError}</Text>
        <Button size="sm" variant="ghost" onClick={() => setSlackTry(n => n + 1)}>Retry</Button></Flex>}
      {error && <Box role="alert"><Text fontSize="13px" color="danger.solid">{error}</Text></Box>}
    </Flex>
  </Flex>
}
