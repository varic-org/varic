// The truthful age line under a running step: "last update 4s ago", escalating to
// "still working · last update 1m 2s ago" once nothing has moved for STALL_HINT_MS.
//
// aria-hidden on purpose: the text changes every second, so a screen reader would
// announce it endlessly. The step ABOVE it is the announced focal line (aria-live
// polite); this rides beneath as a visual-only reassurance.
//
// The escalation pairs colour WITH wording — never colour alone — so it still reads as
// a warning without colour perception.
//
// Lived in PreviewTab/panelStates.tsx, where the setup thread imported it across a
// feature boundary. It came here when preview was removed; it is a leaf and imports
// nothing but the design system, which is what makes it safe to own here.

import { Text } from '@varic/ui'

// ≥ this since the last progress ⇒ escalate the age to a warning tone.
const STALL_HINT_MS = 20000

function agoLabel(sinceMs: number): string {
  if (sinceMs < 3000) return 'just now'
  if (sinceMs < 60000) return `${Math.floor(sinceMs / 1000)}s ago`
  const m = Math.floor(sinceMs / 60000)
  const sec = Math.floor((sinceMs % 60000) / 1000)
  return `${m}m ${sec}s ago`
}

export function ActivityAge({ since }: { since: number | null }) {
  if (since === null) return null
  const elapsed = Math.max(0, Date.now() - since)
  const stalled = elapsed >= STALL_HINT_MS
  const label = agoLabel(elapsed)
  return (
    <Text aria-hidden textStyle="caption" fontSize="11px" fontWeight={stalled ? 600 : 400}
      color={stalled ? 'warning.solid' : 'fg.muted'}>
      {stalled ? `still working · last update ${label}` : `last update ${label}`}
    </Text>
  )
}
