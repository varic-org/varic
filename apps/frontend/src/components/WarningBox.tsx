// The anatomy of "this worked, and here is the part that didn't".
//
// Extracted from CredentialLiveWarning, which now composes it. That component owns a
// reason → copy mapping and could therefore only ever say the four things
// credentialLive.ts knows about; the SHAPE is not credential-specific and a second
// caller needed it (a create whose project landed but whose token could not be sealed
// for next boot). A third look for the same idea is the drift this file prevents —
// CredentialLiveWarning already recorded this as the pattern going forward.
import type { ReactNode } from 'react'
import { Box, Flex, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'

/** How loudly a caveat is said. `alert` (assertive) when the box appears BECAUSE of
 *  the action just taken — it contradicts a success the user is expecting, so it must
 *  interrupt. `status` (polite) when it renders on open from a remembered fact, where
 *  an assertive alert competing with a dialog's own announcement is worse than
 *  useless (R232). */
export type Announce = 'alert' | 'status'

/**
 * The live region a warning is announced through — MOUNTED ALWAYS, EMPTY, filled later.
 *
 * THIS IS WHY IT IS NOT A PROP ON THE BOX. A live region announces CHANGES INSIDE a
 * subtree assistive tech is already watching. A node that enters the DOM with its text
 * already inside it is a new region rather than a change: `role="alert"` is picked up
 * by only some browser/SR pairs, and `role="status"` is routinely dropped entirely.
 * Every caller here renders its box behind `{caveat && …}`, so the role travelled in
 * on the same commit as the words every single time — which means R232's polite
 * re-announcement on reopen could not have been heard at all, and the assertive one
 * was at the mercy of the pairing. Hoisting the region out of that conditional is the
 * whole fix; the box below is now purely visual.
 *
 * BOTH politenesses are mounted, because which one applies is not known at mount (a
 * connect answers assertively, a reopen politely) and swapping the live-ness on a
 * mounted region is the same defect one layer down. Only one is ever non-empty, so
 * only one box is ever on screen; empty, they have no height and carry no spacing of
 * their own — every caller keeps its margin on the content INSIDE, never on the region.
 *
 * ARIA ATTRIBUTES, NOT `role="alert"` / `role="status"` — and the difference is not
 * cosmetic. ARIA defines those roles as exactly `aria-live="assertive"` +
 * `aria-atomic="true"` and `aria-live="polite"` + `aria-atomic="true"`, so what is
 * written below is spec-identical for announcement; nothing about how this is spoken
 * changed. What changed is the accessibility TREE. These regions live in the DevTools
 * shell for the lifetime of the page, so a `role` here is not a transient alert — it
 * is a second, permanently-present alert node on every screen in the app. That is a
 * local feature quietly adding a global landmark, and it broke a real-browser
 * conformance gate the moment it shipped: R140's plan-conflict tests do
 * `get_by_role('alert')` (which resolved to 2 elements, ours empty) and
 * `to_have_count(0)` after dismissal (which saw 1). Five failures, one cause, and
 * every unit suite was green — only the browser saw it. Teaching those tests to
 * ignore us would have been the tail wagging the dog: they mean THE conflict alert,
 * and the honest fix is for a page-level notice region not to claim the role at all.
 */
export function WarningLive({ announce, children }: { announce: Announce | null; children?: ReactNode }) {
  return (
    <>
      <Box aria-live="assertive" aria-atomic="true">{announce === 'alert' ? children : null}</Box>
      <Box aria-live="polite" aria-atomic="true">{announce === 'status' ? children : null}</Box>
    </>
  )
}

export interface WarningBoxProps {
  title: string
  body: string
}

export function WarningBox({ title, body }: WarningBoxProps) {
  return (
    // Fill / hairline / radius / padding are the already-approved anatomy from the
    // three warning boxes the modal family already draws (6px, not 8px, matching
    // the anyInvalid box beside it). py 9 rather than 8 because this one is two lines.
    // No `role` here on purpose — see WarningLive above.
    <Flex
      align="flex-start" gap="10px"
      px="12px" py="9px" borderRadius="6px"
      bg="warning.subtle" border="1px solid" borderColor="warning.solid"
    >
      {/* An icon COMPONENT, not the ⚠ glyph the older boxes use: a glyph inside
          announced text makes a screen reader read "warning sign" as part of the
          sentence, and ⚠ renders as colour emoji on macOS. Migrating the older three
          is out of scope; this is the pattern going forward (cf. VerifyBand). */}
      <Box as="span" display="flex" color="warning.solid" pt="1px" flexShrink="0" aria-hidden="true">
        <TriangleAlert size={15} />
      </Box>
      <Box flex="1" minW="0">
        {/* Both lines at fg.default: hierarchy is carried by WEIGHT, because muted
            grey on a tinted fill is exactly where AA contrast fails. Measured
            2026-09-03 against packages/ui/src/theme/tokens/colors.ts: fg.default on
            warning.subtle is 16.1:1 / 13.6:1 / 15.3:1 / 11.5:1 across classic+iris ×
            light+dark, and fg.muted there is 4.46:1 and 4.39:1 in the two dark
            palettes — under the 4.5:1 AA floor. The comment was right; do not. */}
        <Text textStyle="bodySmall" fontWeight="700" color="fg.default">{title}</Text>
        <Text textStyle="caption" color="fg.default" lineHeight="1.45" mt="2px">{body}</Text>
      </Box>
    </Flex>
  )
}
