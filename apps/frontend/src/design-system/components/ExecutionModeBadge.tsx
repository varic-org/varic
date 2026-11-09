import { Badge } from '@varic/ui'
import type { BadgeTone } from '@varic/ui'

// execution_mode → { label, tone }. This is CATEGORICAL data — where a project
// runs — and it used to borrow two semantic tones: Local = success (green),
// Cloud = info (blue). Neither is what those tones mean, and it only looked
// deliberate while the accent happened to be green too.
//
// Marked / unmarked instead of two colours: Local carries the accent, Cloud is
// neutral. That pair stays legible under any accent, where two blues (accent +
// info) would not. [[R116]] blesses exactly this: a categorical label carries the
// accent or nothing, never a borrowed semantic tone.
//
// Missing/unknown → Cloud: the same default the backend's own Project model
// applies (`ExecutionMode.CLOUD`), and any project lacking an explicit mode is
// treated as the non-local default. See the KNOWN GAP note below for when this
// fires in practice.
function modeToBadge(executionMode?: string): { label: string; tone: BadgeTone } {
  return executionMode === 'local'
    ? { label: 'Local', tone: 'accent' }
    : { label: 'Cloud', tone: 'neutral' }
}

/**
 * The Local/Cloud chip — ONE implementation, rendered in BOTH hosts.
 *
 * There used to be two, hand-mirrored: one in pages/ProjectsPage and one inlined
 * in design-system/NavProjectSwitcher, each with its own copy of the mapping and a
 * comment explaining that the design system must not depend on pages/. The
 * duplication did exactly what duplication does — a retone of the tokens fixed the
 * project card and left the header chip green.
 *
 * Living here resolves the dependency the right way round: the design system owns
 * it, and pages/ imports it.
 *
 * It ALSO used to `return null` outside the Electron shell, on the grounds that
 * "the web product is cloud-only". The consequence was that the web UI displayed a
 * project's execution mode nowhere at all, while other surfaces went on branching
 * on that same mode. That host check is gone: this component maps data to a chip
 * and knows nothing about which shell it renders in. Deciding *where* a chip
 * appears is the caller's job — which is also what keeps the two-implementations
 * bug above from coming back through a side door.
 *
 * The old "KNOWN GAP" note here is resolved: the cloud API's `ProjectOut` emits
 * `execution_mode` (since the extension bridge shipped), a cloud API path CAN
 * hold a 'local' row (a project that runs on someone's computer), and in a browser
 * the prop is real transmitted data — a "Local" chip there marks one, which the web
 * surfaces render as a static card / full-pane placeholder
 * (isLocalProject && !isAppBackendHost).
 */
export function ExecutionModeBadge({ executionMode }: { executionMode?: string }) {
  const { label, tone } = modeToBadge(executionMode)
  return (
    <Badge tone={tone} variant="subtle" size="sm" shape="pill">
      {label}
    </Badge>
  )
}
