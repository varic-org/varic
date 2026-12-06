// Which gate each of the wizard's two buttons answers to.
//
// A REACT-FREE LEAF beside the step, for the reason `githubStatus.ts` is one: the wrong answer
// here RENDERS PERFECTLY. A Next button held by a field that is not on the screen is
// indistinguishable from a Next button you have not earned yet — nothing is red, nothing is
// empty, and there is no way to learn what to do. That is worse than any bug it could come from.
//
// THE RULE: a step is gated only on fields IT DRAWS. When Repository moved onto the Configure
// step — a first-time connect happens there, so a picker offered a step earlier could only ever
// be free text — the `Project` step stopped answering for it. Create answers for it now, and
// Create lives on the same step as the field, where the format error is visible.
//
// Run: npm test -w apps/frontend  (test/project_step_gate.test.mjs)

export interface ProjectFormGate {
  isNameEmpty: boolean
  /** Desktop + Local: the folder picker supplies the repo, and it IS drawn on the Project step. */
  isDesktopLocal: boolean
  /** A git folder is picked and usable. Only consulted when `isDesktopLocal`. */
  folderReady: boolean
  /** A typed `owner/repository` parses. Empty is valid FORMAT; whether it may be empty is below. */
  isRepoValid: boolean
  /** Creating a cloud project with no repository: the server refuses it (runs work in the repo). */
  isRepoMissing: boolean
  /** The KEY=VALUE app-env paste failed to parse. */
  envInvalid: boolean
  /** A create with no AI chosen. Sent without one, the project is born with no harness and
   *  every run is refused as "no model selected". */
  harnessMissing: boolean
  /** "My model" chosen and its server not yet answered a Test. Create would make a project
   *  pointed at nothing; the fields that fix it are on this step. */
  serverUnready: boolean
  /** A gateway chosen and no model picked on it: there is nothing to build the project's
   *  harness on, and the picker that fixes it is on this step. */
  modelMissing?: boolean
}

/** Can Next leave the "Project" step? Name, plus the folder on the flow that shows one. */
/** Create-mode steps. A host with a door to the hosted side (the desktop app) asks where the
 *  project runs first; anywhere else there is no choice to present. */
export const MODE_STEP = 'How it runs'
export function createSteps(hasCloudDoor: boolean): string[] {
  return hasCloudDoor ? [MODE_STEP, 'Project', 'Configure'] : ['Project', 'Configure']
}

/** What Next does: on the mode step with Cloud picked it hands the create to the hosted
 *  side; everywhere else it advances. */
export function nextAction(step: string, mode: 'local' | 'cloud'): 'cloud' | 'advance' {
  return step === MODE_STEP && mode === 'cloud' ? 'cloud' : 'advance'
}

export function canLeaveProjectStep(g: ProjectFormGate): boolean {
  if (g.isNameEmpty) return false
  return g.isDesktopLocal ? g.folderReady : true
}

/** Can Create/Save fire? Every earlier gate, plus the fields the last step draws. */
export function canSubmit(g: ProjectFormGate): boolean {
  return canLeaveProjectStep(g) && g.isRepoValid && !g.isRepoMissing && !g.envInvalid
    && !g.harnessMissing && !g.serverUnready && !g.modelMissing
}
