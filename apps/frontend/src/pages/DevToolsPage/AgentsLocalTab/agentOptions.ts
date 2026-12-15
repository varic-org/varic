export const TOOL_GROUPS = [
  { label: 'Read files', hint: 'Open and list files in the working folder', tools: ['read', 'ls', 'find'] },
  { label: 'Search', hint: 'Search inside files', tools: ['grep'] },
  { label: 'Edit files', hint: 'Create, change and delete files', tools: ['write', 'edit'], risky: true },
  { label: 'Run commands', hint: 'Tests, git, scripts', tools: ['bash'], risky: true,
    where: { host: 'with your access', box: 'as the worker’s own user', sandbox: 'inside the sandbox, or the turn stops if it can’t start' } },
]

/** Varic's own issue tools: shown only for what the workspace can give (`agentsLocalService.issueTools`). */
export const ISSUE_TOOLS = { label: 'Tickets & pull requests', tools: ['issues'] }

/** What the switch lets it do: only the tools the workspace can give it now. */
export const issueToolsNote = (can: { issues: boolean; pull_requests: boolean }) =>
  [can.issues && 'Create ticket', can.pull_requests && 'Open pull request'].filter(Boolean).join(' · ')

export const ENGINE: Record<'claude' | 'codex' | 'pi', string> = {
  claude: 'Runs on the claude CLI', codex: 'Runs on the codex CLI', pi: 'Runs on Pi',
}
export const UNTESTED = 'Pick a model that passed Test server. None has yet? Test your server, then pick it.'

export const EFFORTS = [
  { value: '', label: 'Model default' },
  { value: 'off', label: 'Thinking off' },
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
  { value: 'xhigh', label: 'Extra high' },
  { value: 'max', label: 'Max' },
]

export const isRisky = (tools: string[] = []) =>
  TOOL_GROUPS.some(g => g.risky && g.tools.some(t => tools.includes(t)))

export const unsandboxed = (agent: { tools: string[]; sandbox?: boolean }, ready: boolean | null) =>
  isRisky(agent.tools) && ready === false && agent.sandbox !== false

export const toolHint = (g: (typeof TOOL_GROUPS)[number], cloud: boolean, boxed: boolean | null) =>
  !g.where || boxed === null ? g.hint : `${g.hint} — ${boxed ? g.where.sandbox : cloud ? g.where.box : g.where.host}`

export const toggleTools = (tools: string[], group: string[], on: boolean) =>
  on ? [...new Set([...tools, ...group])] : tools.filter(t => !group.includes(t))

const powers = (tools: string[]) => ({ edit: tools.includes('write') || tools.includes('edit'), run: tools.includes('bash') })

export function permissionLabel(tools: string[]) {
  const { edit, run } = powers(tools)
  return edit && run ? 'Can edit & run' : edit ? 'Can edit' : run ? 'Can run' : 'Read only'
}

export function riskText(tools: string[], folder = 'your folder') {
  const { edit, run } = powers(tools)
  return edit && run ? `It can change files and run commands in ${folder} with your access.`
    : edit ? `It can change files in ${folder} directly.` : `It can run commands in ${folder} with your access.`
}
