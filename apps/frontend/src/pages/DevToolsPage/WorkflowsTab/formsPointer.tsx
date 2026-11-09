// The form for the Pointer step that still takes configuration: Queue the changes.
//
// It held TWO more forms until 2026-08-27. `resolveForm` (branch / model / step budget /
// screenshot toggle) went with the `resolve_marks` node itself — the resolver is deleted
// whole, the coding agent resolves (EVIDENCE_THROUGH_PLAN §2-3) — and `bandsForm` went with
// the band vocabulary: "which changes are made automatically" was a filter on a judgment
// that no longer exists, and a control that writes a key nothing reads is a lie with a
// dropdown. A saved graph's `resolve_marks` node falls through to the generic form, whose
// typeNote says the step is retired.
//
// Every field here is OPTIONAL — a blank means "use the default", which is why a step
// dragged out of the palette and never opened still runs.

import { Box } from '../../../design-system'
import { Input } from '@varic/ui'
import { MONO } from './workflowCanvas'
import type { InspectorCtx } from './inspectorCtx'

function queueForm({ flabel, note, help, sec, dirtify, name, setName, ptrBranch, setPtrBranch }: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            <Box {...sec}>
              {flabel('Branch to change')}
              <Input value={ptrBranch} onChange={e => dirtify(setPtrBranch)(e.target.value)} w="100%" fontFamily={MONO} fontSize="12px" placeholder="leave empty — use the branch the designer picked" />
              {help('Empty is usually right: the capture already carries the branch chosen in the extension, and that is where the pull request lands. Set this only to pin every build to one branch regardless.')}
            </Box>
            <Box {...sec}>{note(<>Every mark rides its evidence to the coding agent — one run, one commit per mark, one pull request. A mark the agent cannot place is <b>reported with its reason</b>, in the panel and the pull request — nothing is silently dropped.</>, true)}</Box>
          </>
  )
}

export { queueForm }
