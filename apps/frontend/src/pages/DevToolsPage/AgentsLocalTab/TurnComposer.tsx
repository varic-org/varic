import { onBox } from '../../../services/agentsLocalService'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Button, Checkbox, Flex, Text, Textarea } from '@varic/ui'
import { Check, Clock, SendHorizontal, TriangleAlert } from '@varic/ui/icons'
import type { AgentInput, LocalAgent } from '../../../services/agentsLocalTypes'
import { PermissionsChip } from './ComposerSettings'
import { ContextRing } from './ContextRing'
import type { lastContext } from './ContextRing'
import { RunsWhere } from '../../../components/WorkspaceKind'
import { ModelPicker } from '../../../components/ModelPicker'
import { useAgentModelPicker } from './agentModels'
import { StopButton } from './threadParts'
import { agentScope } from './agentScope'
import { riskText, unsandboxed } from './agentOptions'
import { setUpSandbox as prepareSandbox } from './sandboxSetup'
import { extractError } from '../../../utils/apiError'
import { agentsLocalService as service } from '../../../services/agentsLocalService'

const RISKY = ['write', 'edit', 'bash', 'powershell']

interface TurnComposerProps {
  agent: LocalAgent
  onUpdate: (patch: Partial<AgentInput>) => Promise<void>
  blocked: string
  disabled: boolean
  working: boolean
  startsChat?: boolean
  hero?: boolean
  hint?: string
  initialMessage?: string
  /** What the model held at this chat's last answer (`lastContext`). */
  context?: ReturnType<typeof lastContext>
  onSend: (message: string) => Promise<string | void>
  /** A control of this chat's own, shown after its permissions (it gets whether the composer is busy). */
  extra?: (busy: boolean) => ReactNode
  /** Stops the reply that is running: with it, Stop sits beside Send while one runs. */
  onStop?: () => Promise<unknown> | void
  /** The server says a stop is on its way. */
  stopping?: boolean
}

export function TurnComposer({ agent, onUpdate, blocked, disabled, working, startsChat, hero, hint, initialMessage, context, onSend, extra, onStop, stopping }: TurnComposerProps) {
  const [message, setMessage] = useState(initialMessage ?? '')
  const cloud = onBox()
  const [sandboxed, setSandboxed] = useState<boolean | null>(cloud || null)
  const [settingUp, setSettingUp] = useState(false)
  useEffect(() => {
    if (!cloud) service.sandbox().then(s => setSandboxed(Boolean(s.image && s.ready))).catch(() => setSandboxed(false))
  }, [cloud])
  const setUpSandbox = async () => {
    setSettingUp(true)
    setError('')
    try {
      const s = await prepareSandbox()
      if (s.error) setError(s.error)
      setSandboxed(Boolean(s.image && s.ready))
    } catch (e) { setError(extractError(e, 'Could not set up the sandbox.')) }
    finally { setSettingUp(false) }
  }
  const [busy, setBusy] = useState(false)
  // A workstream's builder is made without a model: it opens on the project's, and on no other. A
  // message goes only once the picker names one, so no reply runs on a model the person cannot see.
  const built = agent.template === 'workstream'
  const picker = useAgentModelPicker({ scope: agentScope(agent), projectId: agent.project_id, workspaceId: agent.workspace_id ?? null, lockProvider: !built,
    prefill: built ? (_, scopes) => scopes : undefined, enabled: !blocked || built, disabled: busy, value: { provider: agent.provider, model: agent.model, effort: agent.effort ?? '' }, onChange: p => void onUpdate(p) })
  const unnamed = built && !agent.model
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const off = disabled || !!blocked
  const live = working && !blocked
  const glow = (live || hero) && !blocked
  const send = async () => {
    if (!message.trim() || busy || off || unnamed) return
    setBusy(true)
    setError('')
    try { setNote((await onSend(message.trim())) || ''); setMessage('') }
    catch (e) { setError(extractError(e, 'Could not send the message.')) }
    finally { setBusy(false) }
  }
  const folder = agent.workdir.split(/[\\/]/).filter(Boolean).pop()
  const queued = note.startsWith('Queued')
  const placeholder = blocked || (unnamed ? 'Choose a model to start.' : live ? 'Add guidance — it reads this before its next step, or runs it next.'
    : startsChat ? `Start a new chat with ${agent.name}…` : `Message ${hint === undefined && agent.template === 'workstream' ? 'the AI' : agent.name}…`)
  const footer = hint ?? (startsChat && !hero ? 'Sending starts a new chat · open one above to continue it' : '')
  return <Flex direction="column" gap="6px">
    {note && <Flex pl="4px" align="center" gap="6px" fontSize="12px" fontWeight={500} color={queued ? 'info.solid' : 'accent.solid'}>
      {queued ? <Clock size={13} /> : <Check size={13} />}{note}</Flex>}
    {error && <Text pl="4px" role="alert" fontSize="12px" color="danger.solid">{error}</Text>}
    {(!blocked || built) && <Flex justify="flex-end" align="center" gap="8px" wrap="wrap">
      <Flex mr="auto"><RunsWhere /></Flex>
      <ContextRing used={context?.used ?? 0} parts={context?.parts}
        window={context?.window || (picker.models.find(m => m.id === picker.value.model)?.context_window ?? 0)} />
      <ModelPicker {...picker} /></Flex>}
    <Flex direction="column" borderWidth="1px" borderRadius="10px" overflow="hidden" bg={blocked ? 'bg.subtle' : 'bg.canvas'}
      borderColor={glow ? 'accent.solid' : 'border.default'} boxShadow={glow ? 'focus' : 'none'}
      _focusWithin={blocked ? undefined : { borderColor: 'accent.solid', boxShadow: 'focus' }}
      transition="border-color 0.15s, box-shadow 0.15s">
      {unsandboxed(agent, sandboxed) && !blocked && !hero && <Flex align="center" gap="8px" px="12px" py="7px" fontSize="12.5px"
        bg="warning.subtle" color="warning.solid" borderBottomWidth="1px" borderColor="warning.solid/30">
        <TriangleAlert size={14} />
        <Text flex="1"><Text as="strong" fontWeight={600}>Not sandboxed yet.</Text> {riskText(agent.tools, folder)}</Text>
        <Button size="sm" h="26px" variant="outline" disabled={settingUp} onClick={() => void setUpSandbox()}>{settingUp ? 'Setting up…' : 'Set up sandbox'}</Button>
        <Button size="sm" h="26px" variant="ghost" color="warning.solid" title="Take away editing and commands in this chat: it can only read"
          onClick={() => void onUpdate({ tools: agent.tools.filter(t => !RISKY.includes(t)) }).catch(e => setError(extractError(e, 'Could not change permissions.')))}>Make read-only</Button>
      </Flex>}
      {live && <Text px="14px" pt="10px" fontSize="12px" fontWeight={600} color="accent.solid">Send to running task</Text>}
      <Textarea rows={2} border="none" borderRadius={0} bg="transparent" resize="none" minH={hero ? '72px' : '56px'} maxH="140px"
        overflowY="auto" p="11px 14px 8px 14px" fontSize={hero ? '15px' : '14px'} lineHeight="1.55"
        _focusVisible={{ borderColor: 'transparent', boxShadow: 'none' }} value={message}
        disabled={busy || off} aria-label={startsChat ? 'Start a new chat' : 'Message'} placeholder={placeholder}
        onChange={e => setMessage(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send() } }} />
      <Flex align="center" gap="6px" px="10px" py="6px" minH="46px">
        {!blocked && <PermissionsChip agent={agent} sandboxed={sandboxed} disabled={busy} onChange={onUpdate} />}
        {!blocked && extra?.(busy)}
        {startsChat && agent.project_id && <Checkbox checked={agent.worktree ?? false} disabled={busy} onChange={worktree => void onUpdate({ worktree })}>
          <Text fontSize="12.5px" title="This chat works on its own branch in a copy of the repo; removed if a run changes nothing">Worktree</Text></Checkbox>}
        {footer && <Text ml="auto" mr="4px" fontSize="12px" color="fg.muted" truncate>{footer}</Text>}
        {working && onStop && <Flex ml={footer ? 0 : 'auto'}><StopButton composer stopping={stopping} onStop={onStop} /></Flex>}
        <Button ml={footer || (working && onStop) ? 0 : 'auto'} w="34px" h="34px" minW="34px" p="0" borderRadius="10px" flexShrink={0}
          disabled={off || busy || unnamed || !message.trim()} onClick={() => void send()}
          aria-label={live ? 'Send to running task' : startsChat ? 'Start chat' : 'Send message'}
          title={unnamed ? 'Choose a model first' : live ? 'Send to running task' : startsChat ? 'Start chat' : 'Send message'}
          _disabled={{ bg: 'bg.subtle', color: 'fg.muted', borderColor: 'border.default', opacity: 1, cursor: 'not-allowed' }}>
          <SendHorizontal size={17} /></Button>
      </Flex>
    </Flex>
  </Flex>
}
