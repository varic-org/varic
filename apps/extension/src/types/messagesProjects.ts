/**
 * The panel's project picker, on the wire: the two asks and the two answers.
 *
 * IN ITS OWN FILE because `messages.ts` is at 490 lines against the 500-line ceiling
 * `infra/scripts/check_file_size.py` enforces, and these two contracts carry the reasoning
 * that file's style requires. `messages.ts` imports the four types and adds one arm to each
 * of its two unions, which is the whole of its growth.
 */

/**
 * WHICH PROJECTS COULD THIS SITE BE CONNECTED TO. Asked by the PANEL only — see the sender
 * gate in serviceWorker.ts.
 *
 * IT IS THE MOST PRIVATE OF THE PANEL-ONLY ASKS. `site` leaks one bit per origin the asker
 * already had to name; this one returns the designer's ENTIRE project list in a single call,
 * with no origin to guess. It rides the same gate as `site` and `branches`, in the same
 * `case`, so it cannot drift out of it.
 */
export interface ProjectsAsk {
  kind: 'projects'
}

/**
 * ATTACH THIS ORIGIN TO THIS PROJECT. The panel's only WRITE on that gate.
 *
 * `origin` is a REAL ORIGIN — `https://acme.com`, scheme included — and never the panel's
 * other spelling of "where am I" (`route`, `acme.com/pricing`). The backend's normalizer
 * bails when there is no scheme and hands the string straight back, so a route would be
 * stored as a claim that matches no page anyone will ever load. Nothing errors; the row is
 * just wrong, permanently, and only an admin can remove it.
 *
 * `project_id` comes from the row the designer pressed, and the server checks it against the
 * projects that caller can already reach — the panel is asserting a choice, not granting
 * itself one.
 */
export interface AttachOriginAsk {
  kind: 'attach-origin'
  project_id: number
  origin: string
}

/**
 * The caller's projects, as `GET /extension/projects/` answers it.
 *
 * A FAILURE IS NEVER AN EMPTY LIST — the same rule `BranchesResult` states. "You have no
 * projects" is a claim about the account and is a real, useful answer (it is the state the
 * Create control exists for); "we could not read them" is a claim about us. Rendering the
 * second as the first would tell a designer with twelve projects to go and make another.
 */
export type ProjectsResult =
  | { ok: true; projects: { id: number; name: string; repo: string }[] }
  | { ok: false; error: string; detail: string }

/**
 * The answer to an attach.
 *
 * `taken` IS ITS OWN ARM, not a flavour of `ok: false`, because the two lead to different
 * UI: a 409 kills every row in the picker (the origin is claimed, so no project in the list
 * can have it) while any other failure leaves them live, because pressing again IS the retry.
 *
 * `mine` IS THE SERVER'S FLAG, read from the 409 body's `error` field and never inferred from
 * `detail`. The panel draws a recovery control only when the holder is a project the designer
 * can actually reach; deciding that by pattern-matching the sentence would work until the
 * first rewording, at which point the button disappears and no test fails. Absent or
 * unrecognised reads as `false`, which draws no control — the safe direction, since offering
 * a release the designer cannot perform is a dead end wearing a button.
 */
export type AttachOriginResult =
  | { ok: true }
  | { ok: false; taken: true; detail: string; mine: boolean }
  | { ok: false; taken?: false; error: string; detail: string }
