import { useEffect, useMemo, useState } from 'react'
import { Box, Button, Field, Flex, Input, OptionSelect, Text } from '@varic/ui'
import { ArrowLeft } from '@varic/ui/icons'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import { agentsTriggerService, type SlackScope } from '../../../../services/agentsTriggerService'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import type { AgentScope, AgentTemplate, TemplateCreated, TemplateInput, TemplateInputValue } from '../../../../services/agentsLocalTypes'
import type { SlackConnection, TeamsConnection } from '../../../../services/agentsTriggerTypes'
import { teamsChannels } from '../../../../components/TeamsConnect/model'
import { extractError } from '../../../../utils/apiError'
import { ModelPicker } from '../../../../components/ModelPicker'
import { useAgentModelPicker } from '../agentModels'
import type { AgentPick } from '../agentModels'
import { AgentRepos } from '../AgentRepos'
import { NoWorker } from '../NoWorker'
import { Needs } from './Needs'

interface SetupSheetProps {
  template: AgentTemplate
  scope: AgentScope
  onBack: () => void
  onRecheck: () => void
  onCreated: (made: TemplateCreated) => void
}

const tz = () => Intl.DateTimeFormat().resolvedOptions().timeZone
/** A channel input's value for every channel and chat the bot is in. */
const ANYWHERE = '*'
const isChannel = (kind: TemplateInput['kind']) => kind === 'slack_channel' || kind === 'teams_channel'

export function SetupSheet({ template, scope, onBack, onRecheck, onCreated }: SetupSheetProps) {
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(template.inputs.map(i => [i.key, i.default])))
  const [slack, setSlack] = useState<SlackConnection | null>(null)
  const [teams, setTeams] = useState<TeamsConnection | null>(null)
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
  // A channel input names its app: the Slack helper lists Slack channels, the Teams helper Teams'.
  const channelKind = template.inputs.find(i => isChannel(i.kind))?.kind
  const wantsSlack = channelKind === 'slack_channel'
  const wantsTeams = channelKind === 'teams_channel'
  const chatMissing = template.missing.some(n => n === 'chat' || n === 'slack' || n === 'teams')
  const place = 'project_id' in scope ? { project_id: scope.project_id } : { workspace_id: scope.workspace_id }
  const slackScope = useMemo((): SlackScope => 'project_id' in scope ? scope : scope.workspace_id != null ? { workspace_id: scope.workspace_id } : {}, [scope])
  useEffect(() => {
    if (!channelKind || chatMissing || !slackScope) return
    setSlackError('')
    if (wantsSlack) agentsTriggerService.slack(slackScope, { channels: true }).then(setSlack).catch(e => setSlackError(extractError(e, 'Could not load Slack channels.')))
    if (wantsTeams) agentsTriggerService.teams(slackScope, { channels: true }).then(setTeams).catch(e => setSlackError(extractError(e, 'Could not load Teams channels.')))
  }, [channelKind, wantsSlack, wantsTeams, chatMissing, slackScope, slackTry])
  const bot = slack?.bot_user || pageHandle()
  const channels = wantsSlack ? (slack?.listening ? slack.channels.map(c => ({ id: c.id, name: c.name, label: `#${c.name}` })) : [])
    : [{ id: ANYWHERE, name: '', label: `Anywhere @${bot} is` },
      ...(teams?.listening ? teamsChannels(teams).map(c => ({ id: c.id, name: c.label, label: c.label })) : [])]

  const set = (key: string, value: string) => setValues(v => ({ ...v, [key]: value }))
  const incomplete = template.inputs.some(i => !values[i.key].trim())
  const create = async () => {
    setBusy(true)
    setError('')
    const inputs: Record<string, TemplateInputValue> = {}
    for (const i of template.inputs) {
      const channel = channels.find(c => c.id === values[i.key])
      inputs[i.key] = isChannel(i.kind) && channel ? { id: channel.id, name: channel.name } : values[i.key]
    }
    const ai = choosing && pick.provider ? { provider: pick.provider, model: pick.model, effort: pick.effort } : {}
    try { onCreated(await service.createFromTemplate({ ...place, ...ai, ...(repos.length ? { repos } : {}), key: template.key, inputs, tz: tz() })) }
    catch (e) { setError(extractError(e, 'Could not create the agent.')); onRecheck() }
    finally { setBusy(false) }
  }

  const control = (i: TemplateInput) => isChannel(i.kind)
    ? <OptionSelect value={values[i.key]} disabled={busy || chatMissing || !channels.length} aria-label={i.label} onValueChange={v => set(i.key, v)}
      placeholder={chatMissing ? `Connect ${wantsTeams ? 'Teams' : 'Slack'} first` : !channels.length ? (slack?.listening ? `No channels yet · invite @${bot}` : 'No channels yet') : 'Choose a channel'}
      items={channels.map(c => ({ value: c.id, label: c.label }))} />
    : i.kind === 'time'
      ? <Input type="time" w="140px" aria-label={i.label} disabled={busy} value={values[i.key]} onChange={e => set(i.key, e.target.value)} />
      : <Input aria-label={i.label} disabled={busy} value={values[i.key]} onChange={e => set(i.key, e.target.value)} />

  return <Flex direction="column" minH="100%" bg="bg.canvas">
    <Flex align="center" gap="14px" px="32px" py="14px" bg="bg.subtle" borderBottomWidth="1px" borderColor="border.default">
      <Button variant="ghost" size="sm" aria-label="Back to templates" onClick={onBack}><ArrowLeft size={16} /></Button>
      <Box minW="0">
        <Text as="h1" fontSize="18px" fontWeight={600}>{template.title}</Text>
        <NoWorker workspaceId={'workspace_id' in scope ? scope.workspace_id : null} />
      </Box>
      <Button ml="auto" disabled={busy || missing.length > 0 || incomplete} onClick={() => void create()}>
        {busy ? 'Creating…' : 'Create agent'}</Button>
    </Flex>
    <Flex direction="column" gap="20px" maxW="640px" w="100%" mx="auto" p="24px 32px 40px">
      <Text fontSize="14px" color="fg.muted" lineHeight="1.6">{template.blurb}</Text>
      {template.inputs.length > 0 && <Flex direction="column" gap="14px" p="16px" borderWidth="1px" borderColor="border.default" borderRadius="14px">
        {template.inputs.map(i => <Field key={i.key} label={i.label}>{control(i)}</Field>)}
        {channelKind && !chatMissing && <Text fontSize="12.5px" color="fg.muted">
          {wantsTeams ? 'Anywhere: every channel and chat Varic is in. Not listed? Add Varic to that team in Teams.'
            : slack?.listening ? `Not listed? Invite @${bot} to the channel in Slack.` : ''}</Text>}
      </Flex>}
      <Needs needs={template.needs} missing={missing} gap={template.provider_gap} scope={scope} onRecheck={onRecheck}
        repoPicker={github ? <AgentRepos scope={scope} value={repos} onChange={setRepos} disabled={busy} /> : undefined}
        picker={choosing && <ModelPicker {...picker} />} />
      {slackError && <Flex gap="12px" align="center"><Text role="alert" fontSize="13px" color="danger.solid">{slackError}</Text>
        <Button size="sm" variant="ghost" onClick={() => setSlackTry(n => n + 1)}>Retry</Button></Flex>}
      {error && <Box role="alert"><Text fontSize="13px" color="danger.solid">{error}</Text></Box>}
    </Flex>
  </Flex>
}
