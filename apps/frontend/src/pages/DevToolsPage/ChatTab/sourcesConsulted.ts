// WHAT THIS ANSWER CONSULTED — the account under a chat turn (R410).
//
// A LEAF: it imports nothing, so `sources_consulted.test.mjs` can transpile it alone (the
// shapeMiss.ts arrangement, for the same reason).
//
// THE THREE STATES ARE THREE DIFFERENT SENTENCES, and collapsing any two of them is the
// failure this exists to prevent:
//
//   key absent   — this project has no connected source at all. Render NOTHING; a line
//                  saying "consulted none" here would invent a capability the project
//                  does not have.
//   `used: []`   — the project HAS sources and this turn reached none of them. The one
//                  case a person cannot see any other way: they ticked four sources, got
//                  a number back, and nothing on screen would otherwise distinguish that
//                  number from one the model made up.
//   `used: [..]` — the sources that were dialled AND answered. A server dropped mid-turn
//                  is not in it (the runtime is read after the turn, not before).
//
// The copy never names the protocol (R322, test/mcp_word.test.mjs). They are "sources".

/** One thing the account has to say about a source or a tool. */
export interface SourceNote {
  name: string
  reason: string
}

/** HOW the model asked for a source, when that was not its server's native tool-calling
 *  wire. A prompted answer's reliability is not a native one's, so the person reading a
 *  number off it is told which way it came. */
export interface SourceProtocol {
  name: string
  reason: string
  followed: boolean
}

/** One call this turn made: which source, which of ITS OWN tools, what it cost. */
export interface SourceCall {
  source: string
  tool: string
  ms: number
}

/** The done frame's `sources`, validated. Every field but `used` is ABSENT when empty —
 *  the wire omits them, and so does this, so a turn with nothing to report is exactly the
 *  shape that shipped before the account carried anything but names. */
export interface SourcesUsed {
  /** The source names actually consulted, in the order the runtime reports them. */
  used: string[]
  /** Tools the SERVERS declared and this read-only turn withheld, by name and reason. */
  refused?: SourceNote[]
  /** Sources that could not be asked at all — turned off, expired, dropped mid-turn. */
  unreached?: SourceNote[]
  /** Every call, in order. What lets a row say what its source was ASKED. */
  calls?: SourceCall[]
  /** Absent means the native wire — every turn that shipped before the prompted protocol. */
  protocol?: SourceProtocol
}

/** One rendered line of the account. `suffix` carries the words a non-answering row says
 *  for itself ('— refused: …'), because the trace's own failed wording ('— didn't finish')
 *  is about a step that broke, and a tool withheld on purpose did not break. */
export interface SourceRow {
  label: string
  suffix?: string
  failed: boolean
}

/**
 * Narrow the done frame's `sources` key, or null.
 *
 * NULL IS "SAY NOTHING", and that is the whole reason this returns null rather than an
 * empty list: an absent key and an empty `used` mean opposite things (no sources exist
 * vs none were consulted), so the absent one must not fall through into the sentence the
 * empty one earns. A malformed payload also renders nothing — a claim we cannot stand
 * behind is worse than silence on a surface whose entire job is honesty.
 */
export function toSourcesUsed(raw: unknown): SourcesUsed | null {
  const s = raw as
    | { used?: unknown; refused?: unknown; unreached?: unknown; calls?: unknown; protocol?: unknown }
    | null
    | undefined
  if (!s || typeof s !== 'object' || !Array.isArray(s.used)) return null
  const refused = notes(s.refused)
  const unreached = notes(s.unreached)
  const calls = toCalls(s.calls)
  const protocol = toProtocol(s.protocol)
  return {
    used: s.used.filter((n): n is string => typeof n === 'string' && !!n.trim()).map(n => n.trim()),
    ...(refused.length ? { refused } : {}),
    ...(unreached.length ? { unreached } : {}),
    ...(calls.length ? { calls } : {}),
    ...(protocol ? { protocol } : {}),
  }
}

/** A protocol note with no NAME says nothing, and a note with no REASON says the half a
 *  person cannot act on — both render as the native wire, which is what an absent key
 *  already means. */
function toProtocol(raw: unknown): SourceProtocol | null {
  const p = raw as SourceProtocol | null | undefined
  const name = text(p?.name)
  const reason = text(p?.reason)
  if (!name || !reason) return null
  return { name, reason, followed: p?.followed !== false }
}

function text(v: unknown): string {
  return typeof v === 'string' ? v.trim() : ''
}

function notes(raw: unknown): SourceNote[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map(r => ({ name: text((r as SourceNote | null)?.name), reason: text((r as SourceNote | null)?.reason) }))
    .filter(r => !!r.name)
}

function toCalls(raw: unknown): SourceCall[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map(c => {
      const call = c as SourceCall | null
      const ms = Number(call?.ms)
      return { source: text(call?.source), tool: text(call?.tool), ms: Number.isFinite(ms) && ms > 0 ? ms : 0 }
    })
    .filter(c => !!c.source)
}

/**
 * THE ROWS, in the order a person reads them: what answered, then what was withheld, then
 * what could not be reached.
 *
 * A source that answered says what it was ASKED — 'logs · search · 2 calls · 0.4 s' — and
 * a source with no calls is the bare name, never '0 calls': the model was offered it and
 * did not need it, which is not a failure and must not read as one. A withheld tool and a
 * dropped server are FAILED rows carrying their own reason, because both were invisible
 * before and an absent capability comes back as a confident claim that it never existed.
 *
 * Grouped by SOURCE, not by call: two calls to one server are one line about that server.
 * Nothing here splits a wire name to work out where a tool came from — every call already
 * carries its source.
 */
export function sourcesRows(s: SourcesUsed | null): SourceRow[] {
  if (!s) return []
  const calls = s.calls ?? []
  const answered = s.used.map(name => {
    const mine = calls.filter(c => c.source === name)
    if (mine.length === 0) return { label: name, failed: false }
    const tools = [...new Set(mine.map(c => c.tool).filter(Boolean))]
    const ms = mine.reduce((total, c) => total + c.ms, 0)
    const parts = [name, ...(tools.length ? [tools.join(', ')] : []), `${mine.length} call${mine.length === 1 ? '' : 's'}`]
    // Under 50 ms there is no honest tenth of a second to show, and '0.0 s' claims a
    // measurement the number does not carry.
    if (ms >= 50) parts.push(`${(ms / 1000).toFixed(1)} s`)
    return { label: parts.join(' · '), failed: false }
  })
  return [
    // FIRST, because it is the frame every row under it is read in: a turn that reached
    // its sources through the prompt did not reach them the way a native turn does.
    ...(s.protocol
      ? [{ label: PROMPTED_LABEL, suffix: `— ${s.protocol.reason}`, failed: !s.protocol.followed }]
      : []),
    ...answered,
    ...(s.refused ?? []).map(r => ({ label: r.name, suffix: `— refused: ${r.reason}`, failed: true })),
    ...(s.unreached ?? []).map(u => ({ label: u.name, suffix: `— not reached: ${u.reason}`, failed: true })),
  ]
}

/** The collapsed header: 'Sources consulted · 3' — one per ROW, so a withheld tool is
 *  counted in the line a person decides whether to open. Never rendered for an empty list:
 *  '· 0' is a count where the reader needs a sentence (see NO_SOURCES_LINE). */
export function sourcesHeader(rows: readonly unknown[]): string {
  return `Sources consulted · ${rows.length}`
}

/**
 * The one line a turn gets when the project HAS sources and the turn reached none.
 *
 * It says where the answer did NOT come from and stops. It does not say where it DID —
 * this surface knows the runtime's names and nothing else, and "the model answered from
 * the codebase" is a claim only the turn's own tools could support.
 */
/** The row the prompted protocol gets. It says WHAT HAPPENED, never the mechanism's name:
 *  'prompted protocol' is varic's word for it, and the reader needs the consequence. */
export const PROMPTED_LABEL = 'Asked in the prompt'

export const NO_SOURCES_LINE =
  'No sources consulted — nothing in this answer came from your connected sources or the web.'
