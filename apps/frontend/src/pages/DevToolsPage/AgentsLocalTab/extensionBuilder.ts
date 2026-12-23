// The ready-made agent a project's Chrome extension builds run on.
import type { LocalAgent } from '../../../services/agentsLocalTypes'

export const isExtensionBuilder = (agent: Partial<Pick<LocalAgent, 'template' | 'project_id'>>) =>
  agent.template === 'extension-builder' && agent.project_id != null

/** Its short name wherever agents are listed. */
export const EXTENSION_LABEL = 'Chrome extension'
/** What starts it, beside a person's message. */
export const EXTENSION_STARTS = 'someone presses Build in the Chrome extension'
/** The same, as its own line in a list of what starts an agent. */
export const EXTENSION_STARTS_ROW = 'Someone presses Build in the Chrome extension'
/** What an Extension builder with no runs says, where another agent is told to add a trigger. */
export const EXTENSION_NO_RUNS = 'It runs when someone presses Build in the Chrome extension. Run it now to check your instructions.'
