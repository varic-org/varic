// The inspector's "Can touch": where it works (`WorksOn`), its repos, each power as a switch that saves at
// once, the one risk warning, and what happens before a risky step.
import { useEffect, useState } from 'react'
import { Box, Button, Flex, HelpPopover, SegmentedControl, Text } from '@varic/ui'
import { agentsLocalService as service } from '../../../../services/agentsLocalService'
import type { AgentBrowserStatus, AgentInput, AgentIssueTools, Approvals, LocalAgent } from '../../../../services/agentsLocalTypes'
import { extractError } from '../../../../utils/apiError'
import { ISSUE_TOOLS, TOOL_GROUPS, issueToolsNote, permissionLabel, riskText, toggleTools, unsandboxed } from '../agentOptions'
import { APPROVALS, APPROVALS_SAID, AUTO_HELP } from '../RulesCard'
import { AgentRepos } from '../AgentRepos'
import { agentScope } from '../agentScope'
import { setUpSandbox } from '../sandboxSetup'
import { CommandRules } from './CommandRules'
import { WorksOn } from './WorksOn'
import { Needs, SMALL, Section, Toggle } from './parts'

const tail = (dir: string) => dir.split(/[\\/]/).filter(Boolean).pop() ?? dir

/** The browser's install, read while it is on and saved; again every 2.5s while it installs. */
function useBrowser(agent: LocalAgent): AgentBrowserStatus | null {
  const [status, setStatus] = useState<AgentBrowserStatus | null>(null)
  const on = agent.sandbox && agent.tools.includes('browser')
  useEffect(() => {
    setStatus(null)
    if (!on) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    const read = () => service.browserStatus(agent.id).then(s => {
      if (!live) return
      setStatus(s)
      if (s.state === 'installing') timer = setTimeout(read, 2500)
    }).catch(() => { if (live) timer = setTimeout(read, 5000) })
    void read()
    return () => { live = false; clearTimeout(timer) }
  }, [agent.id, on, agent.updated_at])
  return status
}

/** What the workspace can give it of the issue tools; read again when the agent changes. */
function useIssueTools(agent: LocalAgent): AgentIssueTools | null {
  const [can, setCan] = useState<AgentIssueTools | null>(null)
  useEffect(() => {
    let live = true
    service.issueTools(agent.id).then(c => { if (live) setCan(c) }).catch(() => { if (live) setCan(null) })
    return () => { live = false }
  }, [agent.id, agent.updated_at])
  return can
}

interface CanTouchProps {
  agent: LocalAgent
  /** This computer's sandbox: null while unknown. Always ready in the cloud. */
  ready: boolean | null
  onSave: (patch: Partial<AgentInput>) => Promise<boolean>
  onCheck: () => void
  /** Nothing has run it or starts it yet: Works on can still move it to another project. */
  untouched: boolean
}

export function CanTouch({ agent, ready, onSave, onCheck, untouched }: CanTouchProps) {
  const browser = useBrowser(agent)
  const issues = useIssueTools(agent)
  const [settingUp, setSettingUp] = useState(false)
  const [error, setError] = useState('')
  const noProject = agent.project_id === null
  const save = (patch: Partial<AgentInput>) => void onSave(patch)
  const sandbox = async () => {
    setSettingUp(true)
    setError('')
    try { const s = await setUpSandbox(); if (s.error) setError(s.error); onCheck() }
    catch (e) { setError(extractError(e, 'Could not set up the sandbox.')) }
    finally { setSettingUp(false) }
  }
  const browserOn = agent.sandbox && agent.tools.includes('browser')
  return <Section title="Can touch" aside={permissionLabel(agent.tools)}>
    <WorksOn agent={agent} untouched={untouched} onSave={save} />
    <Box px="8px" pt="4px"><Text {...SMALL} mb="4px">GitHub repos</Text>
      <AgentRepos scope={agentScope(agent)} value={agent.repos ?? []} onChange={repos => save({ repos })} /></Box>
    <Box h="4px" />
    {TOOL_GROUPS.map(g => <Toggle key={g.label} label={g.label} checked={g.tools.every(t => agent.tools.includes(t))}
      onChange={on => save({ tools: toggleTools(agent.tools, g.tools, on) })} />)}
    <Toggle label="Browser" checked={browserOn} disabled={!agent.sandbox} onChange={on => save({ tools: toggleTools(agent.tools, ['browser'], on) })}
      note={!agent.sandbox ? 'Requires a sandbox.' : browserOn && browser ? <Flex as="span" align="center" gap="6px" wrap="wrap">
        <Text as="span" role="status">{browser.state === 'failed' ? 'Installation failed. ' : ''}{browser.message}</Text>
        {browser.state === 'failed' && <Button variant="link" size="sm" fontSize="12px" onClick={() => save({ tools: agent.tools })}>Try again</Button>}
      </Flex> : undefined} />
    <Toggle label="Web" checked={agent.network && agent.tools.includes('web')} disabled={!agent.network}
      onChange={on => save({ tools: toggleTools(agent.tools, ['web'], on) })}
      note={agent.network ? undefined : 'Requires Internet access.'} />
    {issues && (issues.issues || issues.pull_requests) && <Toggle label={ISSUE_TOOLS.label}
      checked={ISSUE_TOOLS.tools.every(t => agent.tools.includes(t))} note={issueToolsNote(issues)}
      onChange={on => save({ tools: toggleTools(agent.tools, ISSUE_TOOLS.tools, on) })} />}
    <Toggle label="Internet access" checked={agent.network}
      onChange={network => save({ network, ...(!network && { tools: toggleTools(agent.tools, ['web'], false) }) })} />
    <Toggle label="Run in a sandbox" checked={agent.sandbox}
      onChange={on => save({ sandbox: on, ...(!on && { tools: toggleTools(agent.tools, ['browser'], false) }) })} />
    {!noProject && <Toggle label="Own worktree per chat" checked={!!agent.worktree} onChange={worktree => save({ worktree })} />}
    {unsandboxed(agent, ready) && <Needs title="Not sandboxed yet.">{riskText(agent.tools, agent.workdir ? tail(agent.workdir) : undefined)}
      <Box mt="8px"><Button size="sm" disabled={settingUp} onClick={() => void sandbox()}>{settingUp ? 'Setting up…' : 'Set up sandbox'}</Button></Box>
    </Needs>}
    {error && <Text px="8px" role="alert" fontSize="12.5px" color="danger.solid">{error}</Text>}
    <Flex align="center" gap="6px" px="8px" pt="8px"><Text {...SMALL}>Before risky steps</Text>
      <HelpPopover label="Before risky steps"><Box fontSize="12.5px" lineHeight="1.5">{AUTO_HELP}</Box></HelpPopover></Flex>
    <Box px="8px"><SegmentedControl size="sm" semantics="radio" aria-label="Before risky steps" value={agent.approvals ?? 'ask'} items={APPROVALS}
      onChange={v => save({ approvals: v as Approvals })} /></Box>
    <Text px="8px" {...SMALL}>{APPROVALS_SAID[agent.approvals ?? 'ask']}</Text>
    <CommandRules rules={agent.rules} onSave={rules => onSave({ rules })} />
  </Section>
}
