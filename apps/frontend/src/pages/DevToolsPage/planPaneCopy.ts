// ─── what the plan pane SAYS (split out of PlanPane.tsx) ──────────────────────
// The pane's locked strings, plus `conflictBody`, which unwraps the 409 that carries
// the current plan. (Every other failure is read by `extractError` in utils/apiError.)
// A LEAF — it imports nothing from the pane, so the two modules cannot form a cycle.

import type { PlanDetail } from '../../services/devtoolsService'

// The CTA reads "Extract tickets", not "Build". The button only ever CREATES tickets —
// running them is a separate act on the board — and "Build" claimed the work was being
// done, the same overclaim the "Built" → "Tickets created" rename already fixed on the
// card. The wire keeps its Build vocabulary (`plan_id`, `built_at`, `built_from_revision`,
// `_claim_plan_for_build`): this is a label, and renaming the schema would desync the two
// planes for nothing.
const BUILD_DIRTY_REASON = 'Save your edits first — extraction reads the saved plan.'
const RESTORE_TITLE =
  'Refill the editor with the plan as the model wrote it — the original always stays in the transcript.'

// `degraded_reason` is a MACHINE token (plans.py: not_materialized / no_repo_path /
// file_missing / unreadable / write_failed) and the pane used to print it straight onto
// the screen — a user who deleted their plan file read the word `file_missing` as the
// product's explanation. The token stays for logs; what a person reads is a sentence that
// says the same two things every time: your text is safe, and here is what to do about it.
//
// An UNKNOWN token must land on the fallback rather than leaking: the server can add a
// reason without this file being touched, and a lookup that fell through to the raw value
// would put us right back here.
const DEGRADED_COPY: Record<string, string> = {
  not_materialized:
    'This plan was never written into your repo — there was no usable project folder when it '
    + 'was made. Its text is safe here and Save keeps working; it just won’t appear as a file.',
  no_repo_path:
    'We can’t reach this project’s folder, so the plan file can’t be read. You’re seeing the '
    + 'copy kept here — point the project back at its folder and the file takes over again.',
  file_missing:
    'The plan file is gone from your repo — deleted, or swept up by `git clean`. You’re seeing '
    + 'the copy kept here, so nothing is lost: Save writes it back into `varic/plans/`.',
  unreadable:
    'The plan file is in your repo but we couldn’t read it — check its permissions, or whether '
    + 'something replaced it. You’re seeing the copy kept here; Save will try to write it again.',
  write_failed:
    'Your last save was kept here but could not be written to the plan file — the disk may be '
    + 'full or the folder read-only. Nothing is lost: fix the folder and press Save again.',
}
const DEGRADED_FALLBACK =
  'This plan isn’t saved into your repo right now — its text is safe here in the conversation.'

function degradedCopy(reason: string | null | undefined): string {
  return DEGRADED_COPY[reason || ''] || DEGRADED_FALLBACK
}

// The 409's heading. Three genuinely different events arrive on this one code path and the
// pane used to call all of them "changed outside the app":
//   · cloud, someone else saved  → the refusal must NAME them (R144's must-pass)
//   · local, stale_revision      → your OWN second window; nobody else is involved
//   · local, external_edit       → your own editor, outside the app
function conflictHeading(c: PlanConflict): string {
  if (c.reason === 'external_edit') return 'This plan was edited outside the app'
  if (c.updatedBy) return `${c.updatedBy} saved this plan while you were editing`
  return 'This plan was saved in another window'
}

// A 409 carries the CURRENT plan in its body: someone — a teammate, another window, or the
// user's own editor — wrote this plan while the pane held older bytes. Reading it out is the
// whole conflict UX: there is no force flag, so the current bytes are the only thing that
// makes the state pressable.
//
// The body carries THREE things and the pane needs all of them. It used to keep only the
// plan, which meant the server's own sentence — the one that names the teammate on cloud —
// was parsed and thrown away, and every conflict was reported with one hardcoded heading.
type PlanConflict = {
  /** The canonical bytes to reload FROM — no second request needed to recover. */
  plan: PlanDetail
  /** The server's sentence, rendered as-is. '' if a body ever arrives without one. */
  message: string
  /** `stale_revision` | `external_edit` — what the heading branches on. */
  reason: string
  /** Cloud only: who saved last. '' on local (no teammates) and before anyone has saved. */
  updatedBy: string
}

// FastAPI WRAPS whatever a route puts in HTTPException(detail=…), and ninja's cloud twin
// mirrors that wrapper deliberately, so the payload arrives at `data.detail`, not at the
// top level — reading the unwrapped shape silently returned null and turned the one
// recoverable error in this pane into the generic "could not save" dead end. Both shapes
// are accepted so a future unwrapped body cannot regress it.
function conflictBody(err: unknown): PlanConflict | null {
  if (!err || typeof err !== 'object' || !('response' in err)) return null
  const res = (err as { response?: { status?: number; data?: unknown } }).response
  if (res?.status !== 409) return null
  type Body = { plan?: PlanDetail; error?: string; reason?: string }
  const data = res.data as { detail?: Body } | Body | undefined
  const body = ((data as { detail?: Body })?.detail ?? (data as Body | undefined)) || {}
  const plan = body.plan ?? (data as PlanDetail | undefined)
  if (!plan || typeof plan.content !== 'string') return null
  return {
    plan,
    message: typeof body.error === 'string' ? body.error : '',
    reason: typeof body.reason === 'string' ? body.reason : '',
    updatedBy: (plan.updated_by || '').trim(),
  }
}

// Exported from a trailing block rather than by putting `export` on the declarations,
// so each body stays byte-identical to what the compiler-API guard captured — the
// shape WorkflowsTab/context.ts uses.
export { BUILD_DIRTY_REASON, conflictBody, conflictHeading, degradedCopy, RESTORE_TITLE }
export type { PlanConflict }
