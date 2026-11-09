import type { Harness } from '../../../services/devtoolsService'

/**
 * The model that reviews each ticket on this crew. The runner runs the per-ticket review
 * on the bughunter's own model when the crew pins one, and on the crew's review model
 * only when it does not — so a crew whose bughunter is pinned to Claude is reviewed by
 * Claude, whatever its review model is. A LEAF: type-only imports.
 */
export function reviewerModel(h: Pick<Harness, 'review_model' | 'agent_models'>): string {
  return h.agent_models.bughunter || h.review_model
}

/** The built-in two-vendor crews' own sentence, which a copy of one keeps. */
const WRITES_REVIEWS = /^\S+ writes, \S+ reviews\.$/

/**
 * A crew's description as its list row shows it. A copy carries the built-in's sentence
 * ("Claude writes, Gemini reviews.") whatever its models have since become, so that one
 * sentence is said from the models the crew will run on; anything else a person wrote is
 * theirs and is shown as written. `vendorOf` names a model's vendor, or nothing when the
 * model is not one the catalog knows — then the stored sentence stays.
 */
export function crewDescription(
  h: Pick<Harness, 'description' | 'worker_model' | 'review_model' | 'agent_models'>,
  vendorOf: (modelId: string) => string | undefined,
): string {
  const stored = h.description.trim()
  const writer = vendorOf(h.worker_model)
  const reviewer = vendorOf(reviewerModel(h))
  if (!WRITES_REVIEWS.test(stored) || !writer || !reviewer) return stored
  return `${writer} writes, ${reviewer} reviews.`
}
