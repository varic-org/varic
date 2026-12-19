// BROWSE CONNECTIONS — the rules behind the dialog: which cards a search leaves, which of
// them this project already has, what the search box says, and the one header a preset
// composes from the token a person typed.
//
// A REACT-FREE LEAF, like `byAddress.ts`. Each answer here is invisible when it is wrong: a
// search that misses a word the card advertises is a card nobody finds; a "Connected" that
// keys on the wrong field is a lie either way; and a header composed with the prefix
// missing or doubled is a token the server rejects on a row that reads "Saved" forever.
//
// Nothing here says the protocol's name (`mcp_word.test.mjs`): the door and the form do.
//
// Run: npm test -w apps/frontend  (test/browse.test.mjs)
import type { CatalogPreset, IntegrationsCatalog } from '../../../services/integrationsCatalogTypes'
import type { Connection } from '../../../services/connectionTypes'

/** The cards a query leaves — every card for an empty query. Matched on the preset's own
 *  `search` words and its name, case-folded, as a substring: "sen" finds Sentry, "issues"
 *  finds it too, and "datadog" finds nothing until a Datadog preset ships. */
export function filterPresets(presets: CatalogPreset[], query: string): CatalogPreset[] {
  const q = query.trim().toLowerCase()
  if (!q) return presets
  return presets.filter(p => `${p.name} ${p.search}`.toLowerCase().includes(q))
}

/** The cards that connect an issue tracker: those `label` names ("Jira"), else every one. */
export function trackerPresets({ presets, trackers }: IntegrationsCatalog, label: string): CatalogPreset[] {
  const named = trackers.filter(t => new RegExp(`\\b${t.name.split(' ')[0]}\\b`, 'i').test(label))
  const ids = new Set((named.length ? named : trackers).map(t => t.preset))
  return presets.filter(p => ids.has(p.id))
}

/** The preset ids this project already has a row for — a row Browse saved carries
 *  `public_config.preset`. The card says "Connected" and stays pickable: a second Sentry
 *  org is a second row, not a mistake. */
export function connectedPresetIds(rows: Connection[]): Set<string> {
  const out = new Set<string>()
  for (const r of rows) {
    const preset = r.public_config?.preset
    if (typeof preset === 'string' && preset) out.add(preset)
  }
  return out
}

/** `Search 1 integration` / `Search 3 integrations`; with no count yet (the catalog has not
 *  answered), the plain verb — a placeholder must not promise a number it does not have. */
export function searchPlaceholder(count: number | null): string {
  if (count === null) return 'Search integrations'
  return `Search ${count} integration${count === 1 ? '' : 's'}`
}

/** The one header line a preset's token travels in — `Authorization: Sentry-Bearer <token>`
 *  — in the `Name: value` shape the by-address form's header box takes, so the save path is
 *  the same one a pasted header takes. The prefix carries its own trailing space. */
export function presetHeaders(preset: CatalogPreset, token: string): string {
  return `${preset.token_header}: ${preset.token_prefix}${token.trim()}`
}

/** What a blank token field says, built from the field's own label so the sentence names
 *  the thing the person has to go and get: "Paste your Sentry auth token." */
export function tokenError(preset: CatalogPreset): string {
  return `Paste your ${preset.token_label}.`
}

/** The sentence for a token the form must refuse, or '' when it is usable: blank, or one
 *  with a space or a line break INSIDE it (a paste that wrapped). `parseHeaders` splits the
 *  composed line at the break, so the header would carry only the first piece and the row
 *  would read "Saved" while the server refused every step. Whitespace around it is trimmed. */
export function tokenProblem(preset: CatalogPreset, token: string): string {
  const t = token.trim()
  if (!t) return tokenError(preset)
  if (/\s/.test(t)) return `That ${preset.token_label} has a space or line break in it — paste it as one line.`
  return ''
}

/** The help under the token field: the preset's own guide, then the one fact the header box
 *  also states — that what is pasted here is a secret. */
export function tokenHelp(preset: CatalogPreset): string {
  return `${preset.token_help} Stored as a secret and never shown again.`
}

/** Whether the preset's form asks for a token: not for the customer's own server, which takes
 *  no credential (`auth_modes: ['none']` — CubeAPM). Asking anyway would refuse every Save. */
export function takesToken(preset: CatalogPreset): boolean {
  return !preset.auth_modes?.includes('none')
}

/** What the form says when the server did not answer before Save: the reason as the backend
 *  gave it, then the one fix that is ours to name — where Varic runs, or the allowlist. */
export function reachProblem(host: string, reason: string): string {
  const why = reason.trim().replace(/[.\s]+$/, '')
  return `Varic couldn’t reach ${host}${why ? `: ${why}` : ''}. If it is on a private network `
    + 'or VPN, run Varic on a machine inside it, or ask your admin to add its IP to the private '
    + 'network allowlist.'
}
