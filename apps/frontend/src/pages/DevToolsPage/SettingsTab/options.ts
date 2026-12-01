// Leaf module for the settings tab: the nav section ids and the three radio-card
// option sets. It imports nothing from the family, so every sibling can reach it
// without a cycle (CODEBASE_RULEBOOK.md, "File size & structure").

type Section = 'providers' | 'harness' | 'knowledge' | 'rulebook' | 'reasoningbank' | 'delivery' | 'naming' | 'reviews' | 'environment' | 'box' | 'runner' | 'workers' | 'siteorigins'

const SECTIONS: Section[] = ['providers', 'harness', 'knowledge', 'rulebook', 'reasoningbank', 'delivery', 'naming', 'reviews', 'environment', 'box', 'runner', 'workers', 'siteorigins']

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
 * Whether a section is listed in the nav. `onBox` is null until the project has said where it
 * runs: the machine-token pane stays out until then, because a box project's token is its
 * box's own and must never reach a screen, not even for the moment before the project loads.
 * `workers` is the deployment-wide staff view: it lists only when a deployment is connected AND
 * it answered the fleet read (`fleet`), so a workspace owner is never shown a page that refuses them.
 * `appRunner`: the app itself starts this project's runner (a local project in the
 * desktop app). The token and a start command there invite a second runner beside
 * the app's own, and one project takes one runner.
 */
const navLists = (
  id: Section,
  { hasDeployment, onBox, fleet = false, appRunner = false }: {
    hasDeployment: boolean; onBox: boolean | null; fleet?: boolean
    appRunner?: boolean
  },
): boolean =>
  (id !== 'workers' || (hasDeployment && fleet))
  && (id !== 'runner' || (onBox === false && !appRunner))

interface TierOption {
  value: string
  label: string
  description: string
  soon: boolean
}

const REASONINGBANK_MODES: TierOption[] = [
  {
    value: 'off',
    label: 'Off',
    description:
      'Disabled. The dev agents learn nothing from past runs and use no past lessons.',
    soon: false,
  },
  {
    value: 'shadow',
    label: 'Shadow',
    description:
      'Default. Learns lessons from every run and records what it would recall — but never injects them, so produced PRs are unchanged. Lets you observe what it learns before turning it on.',
    soon: false,
  },
  {
    value: 'on',
    label: 'On',
    description:
      'Active. Recalled lessons are fed to the implementer and reviewers on every run, so the agents stop repeating past mistakes.',
    soon: false,
  },
]

const REASONINGBANK_LABEL: Record<string, string> = Object.fromEntries(REASONINGBANK_MODES.map(m => [m.value, m.label]))

const DELIVERY_MODES: TierOption[] = [
  {
    value: 'pr',
    label: 'Pull request',
    description:
      'Default. After a run finishes, varic pushes its branch and opens a GitHub pull request for review.',
    soon: false,
  },
  {
    value: 'branch',
    label: 'Branch only',
    description:
      'varic pushes the branch but opens no pull request. For teams that run their own review process — pick the branch up yourself when you’re ready.',
    soon: false,
  },
]

const DELIVERY_LABEL: Record<string, string> = Object.fromEntries(DELIVERY_MODES.map(m => [m.value, m.label]))

const REVIEW_IDENTITIES: TierOption[] = [
  {
    value: 'account',
    label: 'My GitHub account',
    description:
      "Default. Review comments post under this project's own GitHub credential — so they show up as you (or whoever's token is connected). Requires a GitHub token in Integrations.",
    soon: false,
  },
  {
    value: 'bot',
    label: 'varic-bot',
    description:
      'Review comments post as the shared varic-bot identity instead of a person. Needs a varic-bot token configured. On varic.ai, if none is set it falls back to this project’s own token; in the desktop app the step fails instead of posting under your name.',
    soon: false,
  },
]

const REVIEW_IDENTITY_LABEL: Record<string, string> = Object.fromEntries(REVIEW_IDENTITIES.map(m => [m.value, m.label]))

export type { Section, TierOption }
export {
  SECTIONS,
  resolveSection,
  navLists,
  REASONINGBANK_MODES,
  REASONINGBANK_LABEL,
  DELIVERY_MODES,
  DELIVERY_LABEL,
  REVIEW_IDENTITIES,
  REVIEW_IDENTITY_LABEL,
}
