// The naming pane's decision layer — the dry-run response and a save refusal turned
// into what to paint, kept PURE (no react, no service layer) so
// `test/naming_state.test.mjs` can execute it under node's built-in runner (the
// bridgeState.ts / deepLink.ts arrangement; vitest is scoped to apps/extension by the
// rulebook). NamingSection.tsx renders what this module decides and adds nothing.
//
// Nothing here knows a template, a default or a variable name. All three come from the
// server, because they already exist twice (`branch_naming.py` and its orchestrator
// mirror) and a third copy in TypeScript would be the one no mint ever exercises.

import type { NamingBranchPreview, NamingVariable } from '../../../services/devtoolsService'

/** Which of the two inputs a message belongs under. The server's own field names. */
export type NamingField = 'branch_template' | 'pr_title_template'

/** A rendered branch cut at the id fragment the MINT appended (never at one the user
 *  placed). `appended` is '' whenever nothing was added. */
export interface AppendedIdSplit {
  head: string
  appended: string
}

/**
 * Split the rendered branch so the pane can paint the auto-appended id.
 *
 * Sliced at the server's `id_start`, NEVER by searching for the id token: the token can
 * legitimately appear inside the user's own fixed text (`s58/{slug}-{id}`), and a pane
 * that underlines the wrong span is worse than one that underlines none. An offset that
 * cannot be a slice of this string is treated as "no fragment" for the same reason.
 */
export function splitAppendedId(branch: NamingBranchPreview): AppendedIdSplit {
  const { rendered, id_start: start } = branch
  if (!branch.id_auto_appended || start === null || start < 0 || start >= rendered.length) {
    return { head: rendered, appended: '' }
  }
  return { head: rendered.slice(0, start), appended: rendered.slice(start) }
}

/**
 * A variable chip inserted at the caret, replacing any selection.
 *
 * Returns the caret position immediately AFTER the token — losing the caret is the
 * failure that makes an insert-chip worse than typing the five characters.
 *
 * A null offset means the input has no caret yet (it has never been focused, and a
 * never-focused input reports 0, which is indistinguishable from a deliberate caret at
 * the start). The token then goes at the END, because appending to a template you are
 * reading is the guess that is never destructive.
 */
export function insertToken(
  value: string,
  selStart: number | null,
  selEnd: number | null,
  token: string,
): { value: string; caret: number } {
  const start = Math.max(0, Math.min(selStart ?? value.length, value.length))
  const end = Math.max(start, Math.min(selEnd ?? value.length, value.length))
  return { value: value.slice(0, start) + token + value.slice(end), caret: start + token.length }
}

/** A rejected save: the server's sentence, addressed to the input that caused it. */
export interface SaveRefusal {
  /** '' when the server named no field — the pane falls back to its page-level box. */
  field: string
  detail: string
}

/**
 * A PATCH rejection → the one thing to say about it.
 *
 * `detail` verbatim, because only the server knows which refusal fired and every one of
 * its messages names a consequence the user can act on. `field` comes from the naming
 * handler's `{detail, field}` body; a refusal without one (a 500, an offline box) has no
 * input to sit under and gets the family's danger box instead.
 */
export function saveRefusal(err: unknown): SaveRefusal {
  if (err && typeof err === 'object' && 'response' in err) {
    const data = (err as { response?: { data?: { detail?: string; field?: string } } }).response?.data
    if (data?.detail) return { field: typeof data.field === 'string' ? data.field : '', detail: data.detail }
  }
  return { field: '', detail: 'Could not save. Please try again.' }
}

/**
 * The ONE message under an input, or null.
 *
 * A save refusal for this field wins over the dry-run's: it is the newer verdict and the
 * one the user just asked for. Never both — `Field errorText` carries `role="alert"`, so
 * two messages for one problem is two announcements of it.
 */
export function fieldError(
  field: NamingField,
  refusal: SaveRefusal | null,
  previewDetail: string | null | undefined,
): string | null {
  if (refusal && refusal.field === field) return refusal.detail
  return previewDetail || null
}

/** The chips under one input: what the server says is legal THERE. `{title}` keeps its
 *  spaces and capitals, so it is a PR title's variable and never a git ref's. */
export function variablesFor(
  variables: NamingVariable[],
  field: NamingField,
): NamingVariable[] {
  return variables.filter(v => (field === 'branch_template' ? v.in_branch : v.in_pr_title))
}

/**
 * The tokens that can render to nothing, as a spoken list — `{slug}, {title} and
 * {ticket}`. Built from the response rather than written out, so the sentence in the
 * help popover cannot end up naming a set the server no longer agrees with.
 */
export function emptyableTokens(variables: NamingVariable[]): string {
  const tokens = variables.filter(v => v.can_be_empty).map(v => v.token)
  if (tokens.length === 0) return ''
  if (tokens.length === 1) return tokens[0] as string
  return `${tokens.slice(0, -1).join(', ')} and ${tokens[tokens.length - 1]}`
}
