// Leaf module for the settings tab: the nav section ids. It imports nothing from the
// family, so every sibling can reach it without a cycle (CODEBASE_RULEBOOK.md, "File size & structure").

type Section = 'repository' | 'providers' | 'harness' | 'knowledge' | 'rulebook' | 'naming' | 'environment' | 'box' | 'workers' | 'siteorigins'

const SECTIONS: Section[] = ['repository', 'providers', 'harness', 'knowledge', 'rulebook', 'naming', 'environment', 'box', 'workers', 'siteorigins']

/**
 * The section a `?section=` deep link asked for, or the default when it named nothing this
 * tab has. Garbage in never reaches a pane.
 *
 * A section a local project cannot use is NOT resolved away here, and that is the point. It
 * used to be: the initial state swapped `siteorigins` for the default whenever the project
 * was local, so the Chrome extension's `Connect` button — which promises Site origins and
 * nothing else — landed the human on another pane with no explanation. The pane answers
 * instead (today that means one sentence on a local project).
 *
 * A section that LEAVES this screen is the same hazard read the other way: the default is a
 * plausible wrong pane, so the old address has to be caught BEFORE it reaches here. That is
 * `modelsTabRedirect` in navigation.ts, which sends `?section=server` to My model in AI
 * providers — the fallback below must never be what answers a moved section.
 */
const resolveSection = (requested: string | undefined): Section =>
  SECTIONS.includes(requested as Section) ? requested as Section : 'box'

/**
 * Whether a section is listed in the nav. `workers` is the deployment-wide staff view: it
 * lists only when a deployment is connected AND it answered the fleet read (`fleet`), so a
 * workspace owner is never shown a page that refuses them.
 */
const navLists = (
  id: Section,
  { hasDeployment, fleet = false }: { hasDeployment: boolean; fleet?: boolean },
): boolean => id !== 'workers' || (hasDeployment && fleet)

export type { Section }
export { SECTIONS, resolveSection, navLists }
