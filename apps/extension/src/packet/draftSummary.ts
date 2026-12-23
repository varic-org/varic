import type { PacketEntry } from '../types/packet'

/**
 * One change, as the side panel's list draws it (the mock's `.item` row).
 *
 * The panel cannot read the draft directly — the draft lives in the customer's tab, because
 * the capture that produced it does, and because a panel-held draft would die with the
 * panel. So the content script answers `draft-list` with these rows and nothing else: no
 * targets, no geometry, no crop bytes. A row is what fits in 318px of list, not a projection
 * of the packet.
 *
 * Pure and mode-dispatched so it is testable in Node against fixture entries — the panel has
 * no renderer in the suite, and "what does a measurement row say" is exactly the kind of
 * thing that silently rots when only a browser can answer it.
 */
export interface ChangeRow {
  entry_id: string
  /** The mock's `.thumb` character — one glyph per kind of mark. */
  glyph: string
  /** The mock's `kindName()`. */
  kind: string
  /** The mock's `.t2`: `from → to`. */
  from: string
  to: string
  /** The mock's `.t3`, in quotes: the designer's own words. */
  note: string
  /** The mock's `.scopetag` — set only when the mark lands on more than one element. */
  scope: string | null
  /** The mock's `.meastag` — a measurement's own reading. */
  meas: string | null
  /** A mark the designer parked as a note rather than an instruction. */
  isNote: boolean
  /**
   * The crop's asset id, when this mark has a picture — a REFERENCE, never the bytes.
   *
   * The docstring above still holds: a row carries no crop bytes. It could not — one 1600px
   * WebP is 60–300KB of base64 and the row travels over a message hop on every draft change.
   * The id is ~20 bytes and lets the panel ask the worker for the pixels once, for the marks
   * actually on screen. A region capture that took a real screenshot and then showed the
   * designer a glyph was the whole reason this field exists.
   */
  assetId: string | null
  /**
   * Every declaration this mark carries, as `padding: 16px → 24px`.
   *
   * A mark can now change several properties at once, and the row's single `from → to` line
   * can only show the first. Without this the other two would be invisible until the pull
   * request — which is exactly the surprise the accumulating popover was built to remove.
   */
  details: string[]
}

const NOTE_GLYPH = '“'

const SHAPE: Record<string, { glyph: string; kind: string }> = {
  text: { glyph: 'T', kind: 'Text' },
  style: { glyph: '↔', kind: 'Spacing' },
  region: { glyph: '⬚', kind: 'Region' },
  // Draw was removed from the extension on 2026-10-13. The three draw spots in this file
  // outlive the mode: a draft or session written by an older build still carries draw rows.
  draw: { glyph: '✎', kind: 'Drawing' },
  measure: { glyph: '⇹', kind: 'Distance' },
  devtools_capture: { glyph: '{}', kind: 'DevTools' },
}

function str(value: unknown): string {
  if (typeof value === 'string') return value
  return typeof value === 'number' ? String(value) : ''
}

function num(value: unknown): number | null {
  return typeof value === 'number' ? value : null
}

/**
 * `mode` is the closed vocabulary the backend shares; `intent.kind` is the open one that
 * tells a pick apart into text and spacing. Prefer the finer of the two when it is one we
 * can draw, and fall back to the mode — an unknown intent from a future build must render as
 * a row, never as a blank.
 */
function kindOf(entry: PacketEntry): string {
  const intent = str(entry.intent.kind)
  return intent !== '' && SHAPE[intent] !== undefined ? intent : entry.mode
}

/** "all 3" when a pick was widened to every sibling; nothing when it lands on one element. */
function scopeOf(entry: PacketEntry): string | null {
  const scope = entry.intent.scope as Record<string, unknown> | undefined | null
  if (scope === undefined || scope === null) return null
  if (scope.applies_to !== 'all') return null
  const count = num(scope.sibling_count) ?? entry.targets.length
  return `all ${count}`
}

/** A spacing property with the one side that was changed, when it was one side. */
function named(prop: string, side: unknown): string {
  const one = str(side)
  return prop !== '' && one !== '' && one !== 'all' ? `${prop} (${one} side only)` : prop
}

/** A property change reads as the property, not as two bare numbers. */
function property(entry: PacketEntry): [string, string] {
  const prop = named(str(entry.intent.property), entry.intent.side)
  const from = str(entry.intent.from)
  const to = str(entry.intent.to)
  if (prop === '') return [from, to]
  return [`${prop}: ${from}`, `${prop}: ${to}`]
}

function firstLabel(entry: PacketEntry): string | null {
  const marks = entry.intent.marks
  if (!Array.isArray(marks) || marks.length === 0) return null
  const label = str((marks[0] as { label?: unknown })?.label)
  return label === '' ? null : label
}

/** Region and draw carry pixels, not values: the left side names what was framed. */
function areaFrom(entry: PacketEntry): string {
  if (entry.mode === 'region') {
    const rect = entry.intent.rect as { w?: unknown; h?: unknown } | undefined
    const w = Math.round(num(rect?.w) ?? 0)
    const h = Math.round(num(rect?.h) ?? 0)
    return `region · ${w}×${h}`
  }
  const marks = Array.isArray(entry.intent.marks) ? entry.intent.marks.length : 0
  return `ink · ${marks} mark${marks === 1 ? '' : 's'}`
}

/**
 * A DevTools capture's row. It used to fall through to the ink branch and read
 * "ink · 0 marks" on every one — three real edits to three different rules rendered as three
 * identical rows saying nothing. The row has to answer "what did I change?" without the
 * designer opening anything: WHICH rule, and WHAT moved.
 */
function devtoolsSides(entry: PacketEntry): [string, string, string] {
  // No selector means a packet shape we do not recognise; fall back to naming the mode
  // rather than inventing a rule that was never there.
  const selector = str(entry.intent.selector) || 'DevTools'
  const changes = Array.isArray(entry.intent.declarations) ? entry.intent.declarations : []
  if (changes.length === 0) return ['', 'reverted', selector]
  const first = changes[0] as Record<string, unknown>
  const prop = str(first.property)
  const from = str(first.from)
  const to = str(first.to)
  // Longhand expansion means one `padding` edit arrives as four declarations. Naming the
  // first and counting the rest beats truncating a list nobody can read at this width.
  const more = changes.length > 1 ? `  +${changes.length - 1} more` : ''
  const head = prop === '' ? '' : `${prop} `
  // The SELECTOR goes in the title (see toRow) and the change gets the whole detail line.
  // At 352px with nowrap+ellipsis, spending the title on the constant word "DevTools" cost
  // the values themselves: rows read "…padding-bottom 21… → 33px +3 m…". The glyph already
  // says which mode this was.
  return [`${head}${from}`, `${to}${more}`, selector]
}

function sides(entry: PacketEntry): [string, string] {
  if (entry.mode === 'devtools_capture') {
    const [from, to] = devtoolsSides(entry)
    return [from, to]
  }
  if (entry.mode === 'pick') return property(entry)
  if (entry.mode === 'measure') {
    const change = entry.intent.should_be as Record<string, unknown> | undefined
    if (change === undefined) return [firstLabel(entry) ?? 'measured', entry.note]
    const prop = str(change.property)
    const head = prop === '' ? '' : `${prop}: `
    return [`${head}${str(change.from)}`, `${head}${str(change.to)}`]
  }
  // Region and draw: the instruction IS the note, so it takes the right-hand side and the
  // `.t3` line is left empty rather than printing the same sentence twice.
  return [areaFrom(entry), entry.note]
}

export function toRow(entry: PacketEntry): ChangeRow {
  const isNote = entry.intent.disposition === 'note'
  const shape = SHAPE[kindOf(entry)]
  const [from, to] = sides(entry)
  const carriesNote = entry.mode === 'region' || entry.mode === 'draw'
  return {
    entry_id: entry.entry_id,
    glyph: isNote ? NOTE_GLYPH : (shape?.glyph ?? '•'),
    // A DevTools row titles itself with the RULE it changed; every other mode titles itself
    // with the mode, because there is nothing more specific to say.
    kind: isNote
      ? 'Note'
      : entry.mode === 'devtools_capture'
        ? devtoolsSides(entry)[2]
        : (shape?.kind ?? entry.mode),
    from,
    to,
    note: carriesNote ? '' : entry.note,
    scope: scopeOf(entry),
    meas: entry.mode === 'pick' || entry.mode === 'devtools_capture' ? null : firstLabel(entry),
    isNote,
    assetId: assetIdOf(entry),
    details: detailsOf(entry),
  }
}

/**
 * The crop id on this entry, or null.
 *
 * `available` is checked, not just the id: an ImageEvidence states its own absence with a
 * reason, and an id that resolves to nothing must not read like a picture that arrived.
 */
/** `['padding: 16px → 24px', 'margin: 0px → 12px']` — one line per declaration. */
function detailsOf(entry: PacketEntry): string[] {
  const raw = (entry.intent as { declarations?: unknown }).declarations
  if (!Array.isArray(raw)) return []
  const out: string[] = []
  for (const item of raw) {
    if (typeof item !== 'object' || item === null) continue
    const d = item as { property?: string; side?: string; from?: string; to?: string; value?: string }
    const to = d.to ?? d.value ?? ''
    if ((d.property ?? '') === '' || to === '') continue
    const property = named(d.property ?? '', d.side)
    // A hand-typed property has no `from`: the element had no such value, and printing an
    // empty one would read as "it was blank" rather than "it was not set".
    out.push(d.from ? `${property}: ${d.from} → ${to}` : `${property}: ${to}`)
  }
  return out
}

function assetIdOf(entry: PacketEntry): string | null {
  const image = (entry.intent as { image?: { available?: boolean; asset_id?: string } }).image
  if (image?.available !== true) return null
  return typeof image.asset_id === 'string' && image.asset_id !== '' ? image.asset_id : null
}

export function toRows(entries: PacketEntry[]): ChangeRow[] {
  return entries.map(toRow)
}

/**
 * Which pages these marks were made on, in the order they were first marked.
 *
 * THE MARK'S OWN PAGE, never the session's. A build covers one origin and may cover several
 * pages of it — the designer marks up /pricing, walks to /demo in the same tab and marks
 * again — and every entry stamps its page at mark time for exactly that reason. Reading the
 * envelope's page here would put the whole session on whichever page it happened to start,
 * which is the defect `page: { ...draft.currentPage }` was added to close.
 *
 * Deduplicated, order preserved: the session row says "/ · /demo.html", and the first page
 * marked is the one the session is named after.
 */
export function pagesOf(entries: PacketEntry[]): string[] {
  const seen: string[] = []
  for (const entry of entries) {
    const path = entry.page?.path ?? ''
    if (path !== '' && !seen.includes(path)) seen.push(path)
  }
  return seen
}
