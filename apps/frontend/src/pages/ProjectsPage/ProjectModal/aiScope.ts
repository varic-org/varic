// Whose the AI connected in the create wizard is: the workspace's — every project with none of
// its own and the workspace chat spend it — or this project's alone (R616). Asked only once the
// draft holds an AI; with nothing held there is nothing to place.
//
// A REACT-FREE LEAF like `aiLane.ts`: the wrong answer here renders perfectly — a key the user
// meant for the team that only one project can spend.
//
// Run: npm test -w apps/frontend  (test/create_ai_scope.test.mjs)

export type AiScope = 'workspace' | 'project'

export const AI_SCOPE_DEFAULT: AiScope = 'workspace'
export const AI_SCOPE_LABEL = 'Use this AI for'

export const AI_SCOPE_OPTIONS: { value: AiScope; label: string }[] = [
  { value: 'workspace', label: 'The whole workspace' },
  { value: 'project', label: 'This project only' },
]

/** Whether the draft holds an AI of its own: a vendor key on a row, a Claude key or plan pasted
 *  or signed in here (not one the workspace already has), a tested server, or a model picked on
 *  a provider with no built-in AI (the harness Create makes on it is what is placed). */
export function draftHoldsAi(d: { keys: boolean; claudeOwn: { api_key: boolean; subscription: boolean }; server: boolean; model?: boolean }): boolean {
  return d.keys || d.claudeOwn.api_key || d.claudeOwn.subscription || d.server || !!d.model
}

/** Where the chosen scope stores it, by plane. The project's sentences are Project Settings › AI's
 *  (`ProjectAISection.choices`) word for word: one promise, made the same on both screens. */
export function aiScopeHelper(scope: AiScope, isCloudFlow: boolean, workspaceName: string): string {
  if (scope === 'project') {
    return isCloudFlow ? 'Stored on the Varic server. Only this project uses it.'
      : 'Stored on this computer only. Only this project uses it. Never sent to the Varic server.'
  }
  if (!isCloudFlow) return 'Stored just for you, on this computer.'
  return `Stored on the Varic server for ${workspaceName ? `the ${workspaceName} team` : 'your team'}.`
}
