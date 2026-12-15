// The naming pane's decision layer — the dry-run response and a save refusal turned
// into what to paint, kept PURE (no react, no service layer) so
// `test/naming_state.test.mjs` can execute it under node's built-in runner (the
// bridgeState.ts / deepLink.ts arrangement; vitest is scoped to apps/extension by the
// rulebook). NamingSection.tsx renders what this module decides and adds nothing.
//
// Nothing here knows a template, a default or a variable name. All three come from the
// server, because they already exist twice (`branch_naming.py` and its orchestrator
// mirror) and a third copy in TypeScript would be the one no mint ever exercises.

import type {
  IssueKeyPlace, IssueKeySuggestion, NamingBranchPreview, NamingPreview, NamingTemplates, NamingVariable,
} from '../../../services/devtoolsService'

/** Which input a message belongs under. The server's own field names. */
export type NamingField =
  | 'branch_template' | 'pr_title_template' | 'commit_template'
  | 'issue_key_pattern' | 'issue_key_required_in' | 'issue_tracker' | 'issue_tracker_scope'

/** The template inputs: the ones with variable chips. */
export type TemplateField = 'branch_template' | 'pr_title_template' | 'commit_template'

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
  field: TemplateField,
): NamingVariable[] {
  if (field === 'commit_template') return variables.filter(v => v.in_commit)
  return variables.filter(v => (field === 'branch_template' ? v.in_branch : v.in_pr_title))
}

/**
 * The names with a ticket key, or null when no template places `{ticket}` — then names come
 * out the same with or without one, and a second block would teach nothing. A field that
 * does not place it renders the same either way, so its plain render stands in.
 */
export function withIssue(
  preview: NamingPreview,
): { branch: string; prTitle: string; commit: string | null } | null {
  const b = preview.branch.rendered_with_issue
  const t = preview.pr_title.rendered_with_issue
  const c = preview.commit?.valid ? preview.commit.rendered_with_issue : null
  if (!b && !t && !c) return null
  return {
    branch: b ?? preview.branch.rendered,
    prTitle: t ?? preview.pr_title.rendered,
    commit: preview.commit?.valid ? c ?? preview.commit.rendered : null,
  }
}

/** Where a key can be required, in the server's order. */
export const ISSUE_KEY_PLACES: { id: IssueKeyPlace; label: string }[] = [
  { id: 'branch', label: 'Branch name' },
  { id: 'pr_title', label: 'Pull request title' },
  { id: 'commits', label: 'Commit messages' },
]

export const ASKS_FOR_A_KEY = 'Off — your repo asks for one'

/** What a refused push said the repo wants, while the rule is off; null otherwise. */
export function suggestionOf(n: NamingTemplates | null): IssueKeySuggestion | null {
  const s = n?.issue_key_suggestion
  if (n?.require_issue_key || !s?.pattern || !s.required_in) return null
  return { pattern: s.pattern, required_in: s.required_in }
}

/** The Branches & PRs row's caption in the settings nav: the key pattern while the rule is on; a
 *  warning while it is off and a push was refused for a missing key; else the branch. */
export function namingCaption(n: NamingTemplates | null): { text: string; warn: boolean } | null {
  if (!n) return null
  if (n.require_issue_key && n.issue_key_pattern) return { text: n.issue_key_pattern, warn: false }
  if (suggestionOf(n)) return { text: ASKS_FOR_A_KEY, warn: true }
  return n.branch_template ? { text: n.branch_template, warn: false } : null
}

/** The draft differs from what is saved. */
export function namingDirty(saved: NamingTemplates | null, draft: NamingTemplates | null): boolean {
  if (!saved || !draft) return false
  const fields = ['branch_template', 'pr_title_template', 'commit_template',
    'require_issue_key', 'issue_key_pattern', 'issue_tracker', 'issue_tracker_scope', 'agents_create_issues'] as const
  return fields.some(f => saved[f] !== draft[f])
    || [...saved.issue_key_required_in].sort().join() !== [...draft.issue_key_required_in].sort().join()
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
