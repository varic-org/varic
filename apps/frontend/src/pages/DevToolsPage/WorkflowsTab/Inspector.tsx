// The per-node config panel: which form the selected node gets, the state behind it,
// and the Apply/Delete footer. The forms themselves are flat siblings in this
// directory (formsTrigger / formsAgent / formsCoding / formsData); the fields they
// edit live in inspectorState, and what Apply writes back lives in inspectorApply.
import type { ReactNode } from 'react'
import { Box, Flex, Text } from '../../../design-system'
import { Button } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { IconButton } from '../../../design-system/components/IconButton'
import { workflowService } from '../../../services/workflowService'
import type { ToolRow } from '../../../services/workflowService'
import type { Skill } from '../../../services/skillService'
import type { Connection as Conn } from '../../../services/connectionService'
import type { ModelEntry } from '../../../services/devtoolsService'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import { workflowAgentRuntimes } from '../../../components/runnableRuntimes'
import { useCanvasPalette } from './workflowCanvas'
import type { RefOpt } from './workflowShapes'
import { labelWithRef } from './ReturnsPanel'
import { fieldLabel, help as helpText, noteBox, parseActionMeta, sec as secProps } from './inspectorMeta'
import type { NodeStep } from './inspectorMeta'
import { useInspectorForm } from './inspectorState'
import type { InspectorCtx } from './inspectorCtx'
import { useCodeHost } from '../../../hooks/useCodeHost'
import { applyStep } from './inspectorApply'
import type { Flags } from './inspectorApply'
import type { ConnectionsStatus } from './sourcesMode'
import { closedOf, closedPick, heldStepHelp, pickableDatabases } from './limited'
import { triggerForm } from './formsTrigger'
import { agentForm, llmForm } from './formsAgent'
import { createIssueForm } from './formsCoding'
import {
  actionForm, conditionForm, destForm, plainForm, queryForm, readForm, transformForm,
} from './formsData'

function Inspector({ step, problems, skills, connections, connectionsStatus, projectRepo, projectId, refs, repeatTargets, feeders, tools, models, agentRuntimes, connectedProviders, isLocal, connect, agentPrefill, onManageSkills, onClose, onApply, onDelete }: {
  step: NodeStep | null
  skills: Skill[]
  /** LIST fields the immediate predecessors hand on — what "once per …" can iterate. */
  repeatTargets: RefOpt[]
  feeders: string[]
  problems?: string[]
  tools: ToolRow[]
  connections: Conn[]
  /** Whether `connections` is the answer, still on its way, or a failed fetch — the
      Sources field must not say "none connected" for either of the last two. */
  connectionsStatus: ConnectionsStatus
  projectRepo: string
  projectId: number
  refs: RefOpt[]
  /** Shared model catalog (GET /models/) — the same rows every picker uses. */
  models: ModelEntry[]
  /** The runtimes an agent step runs on this server (GET /models/ `agent_runtimes`);
      undefined until it answers. */
  agentRuntimes?: string[]
  connectedProviders: string[] | undefined
  /** Connect-a-provider, so the picker's Connect button actually connects. */
  connect?: ProviderConnect
  /** The server-resolved model this agent node should show when it names none — a
      LEGACY node saved before the field was required opens pre-selected, so saving
      fills it in rather than confronting the user with a blank required control. */
  agentPrefill: string
  /** Does the LOCAL orchestrator execute this project's workflows? It dispatches by
      dialect (agent_sdk.get_runner → CodexRunner), so GPT really runs there. The CLOUD
      agent node is Anthropic-only (run_builder.AgentExec talks to the Anthropic SDK
      directly), so non-Claude models must render unavailable rather than be offered
      and then fail deep. */
  isLocal: boolean
  onManageSkills: () => void
  onClose: () => void
  onApply: (id: string, patch: { label?: string; sub?: string; cfg?: Record<string, string> }) => void
  onDelete: (id: string) => void
}) {
  const pal = useCanvasPalette()
  const note = (c: ReactNode, green = false) => noteBox(pal, c, green)
  const help = (c: ReactNode, mt?: string) => helpText(pal, c, mt)
  const sec = secProps(pal)
  const flabel = (t: string) => fieldLabel(pal, t)
  const lref = (t: string, refs: RefOpt[], onPick: (token: string) => void) => labelWithRef(pal, t, refs, onPick)
  const f = useInspectorForm(step, agentPrefill)
  const gh = useCodeHost('github', undefined, !!step && parseActionMeta(step)[0] === 'github')
  const {
    connId, dirty, editDraft, editIdx, genPrompt, optDraft, options, setDirty,
    setEditDraft, setEditIdx, setGenBusy, setGenMsg, setOptDraft, setOptions, setQuery,
  } = f

  if (!step) return <Box p="16px 18px">{note('Click a node to configure it, or ＋ Add step.')}</Box>

  const isTrigger = step.type === 'trigger'
  const isAgent = step.type === 'agent'
  const isLlm = step.type === 'llm'
  const isQuery = step.type === 'query'
  const isAction = step.type === 'action'
  const isRead = step.type === 'read'
  const isDest = step.type === 'dest'
  const isCreateIssue = step.type === 'create_issue'
  const isTransform = step.type === 'transform'
  const isCondition = step.type === 'condition'
  const dbConns = pickableDatabases(connections)
  // The database this step already points at, when its editor may not use it: kept, named.
  const closedDb = closedPick(connections, connId)
  // A step that names a connection its editor may not use is shown, and not theirs to change.
  const held = closedOf(connections, step.cfg).map(c => c.name)
  const locked = held.length > 0
  const ghConns = connections.filter(c => c.integration === 'github')
  const [actIntg, actCap] = parseActionMeta(step)
  const isGithubComment = isAction && actIntg === 'github' && actCap === 'post_comment'
  const isGithubRead = isRead && actIntg === 'github' && (actCap === 'pr.diff' || actCap === 'repo')
  const readIsDiff = actCap === 'pr.diff'
  // Executes at run time, but has no dedicated form below — it falls through to the
  // generic branch, which must NOT then claim the step will be skipped. Mirrors the
  // run engine: ActionExec (github post_comment/post_review/reply_comment)
  // and ReadExec (github pr.diff/pr.comments/repo).
  const runsWithoutForm =
    (isAction && actIntg === 'github' && ['post_review', 'reply_comment'].includes(actCap))
    || (isRead && actIntg === 'github' && actCap === 'pr.comments')
  const title = step.type === 'loop' ? '⟲ For-each loop' : `${step.ic || '•'} ${step.label}`
  const dirtify = <T,>(setter: (v: T) => void) => (v: T) => { setter(v); setDirty(true) }
  // Which runtimes can actually execute this project's agent node — the server's answer
  // (GET /models/ `agent_runtimes`, read off the gate a save runs).
  const agentRunnableRuntimes = workflowAgentRuntimes(agentRuntimes)
  // "Use only these" with nothing ticked is not a saveable state: the engine would offer
  // nothing and the node would say so only in the JSON.
  const sourcesInvalid = isAgent && f.sourcesMode === 'selected' && f.sourceIds.length === 0
  const addOption = () => { const v = optDraft.trim(); if (v && !options.includes(v)) { setOptions(o => [...o, v]); setDirty(true) } setOptDraft('') }
  const removeOption = (i: number) => { setOptions(o => o.filter((_, j) => j !== i)); setDirty(true) }
  const startEdit = (i: number) => { setEditIdx(i); setEditDraft(options[i] ?? '') }
  const commitEdit = () => {
    const v = editDraft.trim()
    if (editIdx !== null && v && !options.some((o, j) => o === v && j !== editIdx)) {
      setOptions(o => o.map((x, j) => (j === editIdx ? v : x))); setDirty(true)
    }
    setEditIdx(null); setEditDraft('')
  }
  const runGenerate = async () => {
    if (!connId) { setGenMsg({ kind: 'err', text: 'Pick a database connection first.' }); return }
    if (!genPrompt.trim()) { setGenMsg({ kind: 'err', text: 'Describe what to fetch first.' }); return }
    setGenBusy(true); setGenMsg(null)
    try {
      const res = await workflowService.generateQuery(projectId, Number(connId), genPrompt.trim())
      setQuery(res.sql); setDirty(true)
      if (res.warning) setGenMsg({ kind: 'warn', text: res.warning })
    } catch (e) {
      const msg = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
      setGenMsg({ kind: 'err', text: msg || 'Could not generate the query.' })
    } finally { setGenBusy(false) }
  }

  // One bag for the four form modules and applyStep. Built AFTER the early return, so
  // `step` is non-null for every one of them and no branch has to re-check it.
  const flags: Flags = {
    isTrigger, isAgent, isLlm, isQuery, isAction, isRead, isDest, isCreateIssue,
    isTransform, isCondition,
  }
  const c: InspectorCtx = {
    ...f, step, pal, note, help, sec, flabel, lref, dirtify, skills, repeatTargets, feeders,
    tools, refs, models, connectedProviders, projectId, connect, isLocal, onManageSkills, onApply,
    connections, connectionsStatus, projectRepo,
    dbConns, closedDb, ghConns, actIntg, actCap, isGithubComment, isGithubRead, readIsDiff,
    ghRepos: gh.host?.connected && gh.host.enabled !== false ? gh.host.repos : [],
    ghLoading: gh.loading,
    runsWithoutForm, agentRunnableRuntimes, addOption, removeOption, startEdit,
    commitEdit, runGenerate,
  }
  const apply = () => applyStep({ ...c, ...flags })

  return (
    <Box>
      <Flex p="14px 18px" borderBottom={`1px solid ${pal.border}`} justify="space-between" align="flex-start" gap="10px">
        <Box>
          <Text fontSize="11px" letterSpacing="0.06em" textTransform="uppercase" color={pal.muted2} fontWeight={700}>{step.type} step</Text>
          <Text fontWeight={700} fontSize="15px" mt="3px">{title}</Text>
        </Box>
        <IconButton aria-label="Close" onClick={onClose} title="Close" color="fg.muted"><X size={16} /></IconButton>
      </Flex>
      <Box>
        {/* At the TOP, above the fields: a dangling binding fails the node at run time,
            after the steps before it have already called a model. Saying it here moves
            that discovery to the moment it is fixable. */}
        {problems?.length ? (
          <Box mx="18px" mt="16px" p="9px 11px" borderRadius="9px" bg={pal.warnBg} border={`1px solid ${pal.warnBorder}`}>
            <Text fontSize="10.5px" fontWeight={800} letterSpacing="0.04em" textTransform="uppercase" color={pal.warnText} mb="4px">
              {problems.length === 1 ? "This link won't resolve" : "These links won't resolve"}
            </Text>
            {problems.map((m, i) => (
              <Text key={i} fontSize="11.5px" color={pal.text} lineHeight="1.5">This step {m}</Text>
            ))}
          </Box>
        ) : null}
        {held.length > 0 && <Box mx="18px" mt="16px">{note(heldStepHelp(held))}</Box>}
        {/* `disabled` through a spread: Box's props are typed as a div's, but the DOM
            attribute is what does the disabling and Chakra forwards it untouched. */}
        <Box as="fieldset" {...({ disabled: locked || undefined } as object)} border="none" p="0" m="0" minW="0">
          {isTrigger ? (
            triggerForm(c)
          ) : isAgent ? (
            agentForm(c)
          ) : isLlm ? (
            llmForm(c)
          ) : isCreateIssue ? (
            createIssueForm(c)
          ) : isQuery ? (
            queryForm(c)
          ) : isAction ? (
            actionForm(c)
          ) : isDest ? (
            destForm(c)
          ) : isTransform ? (
            transformForm(c)
          ) : isCondition ? (
            conditionForm(c)
          ) : isRead ? (
            readForm(c)
          ) : (
            plainForm(c)
          )}
          {/* Siblings of the form's sections: `sec`'s last-of-type rule only lands on the
              true last block when every block shares one parent. */}
          {isTrigger && <Box {...sec}>{help('The trigger picks which connector fires this workflow.', '0')}</Box>}
        </Box>

        {/* Apply sticks to the panel's bottom edge (builderView's 328px box is the scroll
            container) until the form ends, then settles in flow with Delete beneath it. */}
        <Box position="sticky" bottom="0" zIndex={1} px="18px" py="12px" bg={pal.surface} borderTop={`1px solid ${pal.border}`}>
          <Button variant="solid" w="100%" py="9px" h="auto" fontSize="13px" disabled={!dirty || sourcesInvalid || locked} onClick={apply}>{dirty ? 'Apply changes' : 'Applied'}</Button>
        </Box>
        <Box px="18px" py="16px">
          <Button variant="outline" w="100%" py="9px" h="auto" fontSize="13px" color={pal.dangerText} borderColor={pal.dangerBorder} onClick={() => onDelete(step.id)}>Delete this step</Button>
        </Box>
      </Box>
    </Box>
  )
}

export { Inspector }
