// Which gate each of the wizard's buttons answers to. A step is gated only on fields it
// draws: a Next held by a field not on screen gives no way to learn what to do.
// Run: npm test -w apps/frontend  (test/project_step_gate.test.mjs)

export interface ProjectFormGate {
  isNameEmpty: boolean
  /** A personal workspace in the app: the folder picker supplies the repo, drawn on the Project step. */
  isDesktopLocal: boolean
  /** A git folder is picked and usable. Only consulted when `isDesktopLocal`. */
  folderReady: boolean
  /** A repository is picked and its push check did not refuse it. Local projects need none. */
  repoReady: boolean
  /** The KEY=VALUE app-env paste failed to parse. */
  envInvalid: boolean
  /** A create with no AI chosen: every run would be refused as "no model selected". */
  harnessMissing: boolean
  /** "My model" chosen and its server not yet answered a Test. */
  serverUnready: boolean
  /** A gateway chosen and no model picked on it. */
  modelMissing?: boolean
}

/** Create-mode steps. A Cloud project picks its repository on a step of its own. */
export const createSteps = (isDesktopLocal: boolean): string[] =>
  isDesktopLocal ? ['Project', 'Configure'] : ['Project', 'Repository', 'Configure']

/** Can Next leave the "Project" step? Name, plus the folder on the flow that shows one. */
export function canLeaveProjectStep(g: ProjectFormGate): boolean {
  if (g.isNameEmpty) return false
  return g.isDesktopLocal ? g.folderReady : true
}

/** Can Next leave the "Repository" step? */
export function canLeaveRepoStep(g: ProjectFormGate): boolean {
  return canLeaveProjectStep(g) && (g.isDesktopLocal || g.repoReady)
}

/** Can Create fire? Every earlier gate, plus the fields the last step draws. */
export function canSubmit(g: ProjectFormGate): boolean {
  return canLeaveRepoStep(g) && !g.envInvalid && !g.harnessMissing && !g.serverUnready && !g.modelMissing
}
