/** The built-in "Extension builds" workflow (Varic Pointer) — the ONE shared
 *  place that decides which row it is, what it is called, and how its machine-parks read.
 *  Row, builder header and runs view all key off this module so they cannot disagree.
 *
 *  KEYED ON THE TRIGGER, NOT seed_key: the wire rows carry no seed_key, and `extension.build` is the same predicate the backend fires builds with.
 *  `kind === 'default'` keeps a user's own copy of the graph under the user's own name.
 *
 *  DISPLAY-ONLY. `defDisplayName` renames at render time and nothing else: the stored
 *  name is never rewritten, so no PUT can ever round-trip "Extension builds" into the
 *  stored row, and deep links (which go by id) are untouched.
 *
 *  A LEAF on purpose — no react, no service imports — so `node --test` can execute it
 *  (test/workflow_pointer.test.mjs; the deep_link.test.mjs convention).
 */

export const POINTER_TRIGGER = 'extension.build'
export const POINTER_DISPLAY_NAME = 'Extension builds'

interface PointerNode {
  type: string
  config?: Record<string, unknown> | null
}

interface PointerDefShape {
  name: string
  kind?: string
  nodes: PointerNode[]
}

/** The first trigger node's key — the same tolerant read triggerChip uses
 *  (nested `config.cfg.trigger` first, legacy flat `config.trigger` second). */
function triggerKeyOf(def: PointerDefShape): string {
  const t = def.nodes.find(n => n.type === 'trigger')
  const tc = (t?.config ?? {}) as Record<string, unknown>
  const inner = (tc.cfg && typeof tc.cfg === 'object' ? tc.cfg : {}) as Record<string, unknown>
  return String(inner.trigger ?? tc.trigger ?? '')
}

export function isPointerDef(def: PointerDefShape): boolean {
  return def.kind === 'default' && triggerKeyOf(def) === POINTER_TRIGGER
}

export function defDisplayName(def: PointerDefShape): string {
  return isPointerDef(def) ? POINTER_DISPLAY_NAME : def.name
}

/** The Pointer's only park is a MACHINE park (await_tickets — it resumes when the runner
 *  delivers, never on a click), so bare "Waiting" would read as waiting-for-you. Returns
 *  null for every status the ordinary label already says right. */
export function pointerStatusLabel(status: string): string | null {
  return status === 'awaiting_approval' ? 'Waiting to start' : null
}
