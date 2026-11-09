// The skill wire shapes, split out of skillService.ts so the calls and the shapes they
// carry sit in siblings — the devtoolsService/ convention. API types, so they stay
// beside their service rather than moving to src/types/.
// mirrors backend/agentbuilder/api_workflow.py SkillRow / SkillIn
export interface Skill {
  id: number
  name: string
  description: string
  body: string
  /** What the skill hands back: "field" / "field:type" strings; [] means plain text.
      A skill declaring `findings[]` is what makes an agent step a reviewer. */
  returns?: string[]
}

/** Skills are the workspace's: named directly, or through one of its projects. */
export type SkillScope = { workspace_id: number } | { project_id: number }

export type SkillIn = SkillScope & {
  name: string
  description?: string
  body?: string
  /** Omit to LEAVE the stored shape alone; `[]` clears it (R167). Sending nothing used
      to mean "clear it", so a rename destroyed what made the skill a reviewer. */
  returns?: string[]
}
