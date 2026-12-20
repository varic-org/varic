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
  /** A personal workspace in the app: the folder picker supplies the repo, drawn on the Project step. */
  isDesktopLocal: boolean
  /** A git folder is picked and usable. Only consulted when `isDesktopLocal`. */
  folderReady: boolean
  /** A typed `owner/repository` parses. Empty is valid FORMAT; whether it may be empty is below. */
  isRepoValid: boolean
  /** A team project with no repository: the server refuses it (runs work in the repo). */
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

/** Create-mode steps, the same in both kinds of workspace. */
export const CREATE_STEPS = ['Project', 'Configure']

/** Can Next leave the "Project" step? Name, plus the folder on the flow that shows one. */
export function canLeaveProjectStep(g: ProjectFormGate): boolean {
  if (g.isNameEmpty) return false
  return g.isDesktopLocal ? g.folderReady : true
}

/** Can Create/Save fire? Every earlier gate, plus the fields the last step draws. */
export function canSubmit(g: ProjectFormGate): boolean {
  return canLeaveProjectStep(g) && g.isRepoValid && !g.isRepoMissing && !g.envInvalid
    && !g.harnessMissing && !g.serverUnready && !g.modelMissing
}
