import { Brain, ListChecks } from '@varic/ui/icons'
import type { ChatMode } from './types'

// ─── The mode roster, the model catalog, the keys ─────────────────────────────
// Split out of helpers.ts (which is now the fence layer alone). Everything a SEND
// needs to name itself: which modes are armable in this context, what the composer
// says while one is armed, what colour it paints, which model it runs on, and the
// client-side identities a not-yet-persisted turn is keyed by.

// The prefill list is GONE. Two surfaces once shared it
// (AGENT_PROMPTS), then chat-modes v1 §12 split them into STARTER_PROMPTS for the
// empty state and chatModes() for the composer — but the starters only pasted text,
// and one of them ("Review the changes") pasted a sentence while a real Review MODE
// existed a few pixels below. A button named after the feature that does not use the
// feature is the confusion the split was supposed to end.
//
// So chatModes() is now the ONE roster, rendered by BOTH surfaces: the composer chips
// and the empty state's big buttons. They arm; nothing prefills; there is nothing left
// to drift.

/** GENERAL CHAT = no stream. THE predicate for the General/stream split.
 *
 *  Every surface that has to know asks this rather than spelling `streamId == null` again:
 *  the roster below, the send (`sendPipeline`), the composer and the shell. The chat pane
 *  is ONE element serving both surfaces, so a second spelling is exactly how half of it
 *  would come to think it was somewhere else. `streamId` is an optional prop, so an ABSENT
 *  stream is General too. */
export function isGeneralChat(streamId: number | null | undefined): boolean {
  return streamId == null
}

// The mode roster (plan §2), DERIVED PER SEND CONTEXT rather than a constant — because
// neither mode is available everywhere:
//
//   PLAN AND REVIEW in every workstream chat, on this computer and on a cloud project
//     alike. Review reads the diff the Changes pane shows, on the backend, so where the
//     project runs is not an input here. A send that cannot be reviewed (nothing changed
//     yet, no GitHub repository connected) is refused by the server with the sentence
//     that says what to do.
//   NOTHING AT ALL in General. Plan and Review are build affordances and a stream is where
//     building happens (Ashwani 2026-09-24, in front of the app): General answers questions
//     about this codebase and starts nothing. The roster is EMPTY rather than disabled —
//     both surfaces already render no row when it is, so the split needs no second flag,
//     and the self-disarm effect in modelState.ts drops a sticky mode on the way in.
//
// An UNKNOWN runtime ('' — a BYO/custom row the catalog has never heard of) stays armable:
// the server passes those through on purpose, and refusing here would break BYO for a
// reason that is not about modes.
export interface ModeContext {
  /** `isGeneralChat(streamId)` — computed ONCE, in modelState.ts, and handed down. */
  isGeneral: boolean
  /** The model the send will ACTUALLY run on — display name + catalog runtime. */
  modelName: string
  modelRuntime: string
}

export interface ModeChip {
  mode: ChatMode
  label: string
  icon: typeof Brain
  /** Rendered as a tooltip on a chip that is present but cannot arm here. No mode sets
   *  one today — Review's old "open a stream chat" reason died with the General roster —
   *  but the disarm effect and both surfaces are written against the roster rather than
   *  against a mode name, so a future conditional mode is covered by construction. */
  armable: boolean
  reason?: string
}

export function chatModes(ctx: ModeContext): ModeChip[] {
  if (ctx.isGeneral) return []
  // Review runs on any model: one that cannot be handed the `get_diff` tool is handed the
  // same diff as text by the server, so this surface never mentions vendors.
  return [
    { mode: 'plan', label: 'Plan', icon: Brain, armable: true },
    { mode: 'review', label: 'Review', icon: ListChecks, armable: true },
  ]
}

// The composer placeholders while a mode is armed — each names what the mode actually
// does, since the pill alone doesn't.
export const PLAN_PLACEHOLDER =
  'Describe what you want built — Plan explores your code first and writes a plan.'
export const REVIEW_PLACEHOLDER =
  'Ask about this workstream’s changes — Review reads the real diff before it answers.'

/** The composer's resting placeholder in a STREAM. Named because a gate reads it
 *  (test/chat_ask_hints.test.mjs): a stream is where building happens and its placeholder
 *  says so, which is exactly why General does NOT share it. */
/** What a General composer says once the chat is under way — the typing hints belong to the
 *  empty screen alone, and a static line is what a person wants beside a thread they are
 *  already reading. */
export const GENERAL_PLACEHOLDER = 'Ask anything\u2026'

export const STREAM_PLACEHOLDER = 'Ask the agents to plan, build, review, or explain\u2026'

/** GENERAL chat's rotating placeholder (Ashwani 2026-09-24, on the running app: a person
 *  should learn what they can ask without being told). Three questions for the three things
 *  this chat reaches — the CODE, the project's DATA, its CONNECTED services — because the
 *  range is the thing nobody guesses: read one question about the code and you assume that
 *  is all it does. The first two are the Sources popover's own examples, word for word, so
 *  the product says one thing in both places.
 *
 *  Written as a person types, not as feature descriptions. The cross-fade over them is CSS
 *  (composerHint.tsx) and its keyframes are cut for THREE — the two move together. */
export const GENERAL_HINT_POOL = [
  // A POOL, not a script. Three fixed questions taught the range but became wallpaper —
  // the same three every time you open the app say "these are the three things it does".
  // Drawing a few at random from a wide pool says the opposite, which is the truth
  // (Ashwani, 2026-09-24: "create 10-20 question and pick randomly 2-3").
  //
  // Every one is SELF-CONTAINED — no "this", no "it". A question standing alone in an empty
  // input has no antecedent to lean on and reads as a fragment if you give it one.
  //
  // Grouped by what answers them, and the groups are the point: the CODE, the project's own
  // DATA, its CONNECTED services. A draw that happened to be three code questions would
  // teach the same narrow thing the fixed three did, so the picker takes one from each.
  // the code
  'Which roles can edit settings?',
  'How does authentication work here?',
  'Where is rate limiting handled?',
  'What happens when a payment fails?',
  'Which endpoints are public?',
  'How is a password reset handled?',
  // the project's own data
  'How many users signed up last month?',
  'Which plan has the most cancellations?',
  'What is the average order value this quarter?',
  'Which customers have never logged in?',
  'How many orders shipped yesterday?',
  // its connected services
  'Why did the last deploy fail?',
  'What errors spiked yesterday?',
  'Which service is slowest right now?',
  'How many incidents opened this week?',
  'Which alerts fired overnight?',
]

/** Where each group starts, so a draw can take one from each rather than three of a kind. */
const HINT_GROUPS: [number, number][] = [[0, 6], [6, 11], [11, 16]]

/** `count` distinct questions, one per group first, then filling from anywhere.
 *
 *  `rand` is injected so a test can drive it; production passes nothing and gets
 *  `Math.random`. Pure — the caller decides WHEN to draw, which is once per mount, because
 *  redrawing on a render would swap the question under a reader mid-sentence. */
export function pickHints(count = 3, rand: () => number = Math.random): string[] {
  const out: string[] = []
  const taken = new Set<number>()
  const take = (from: number, to: number) => {
    const free = []
    for (let i = from; i < to; i++) if (!taken.has(i)) free.push(i)
    if (!free.length) return
    const pick = free[Math.floor(rand() * free.length) % free.length]
    taken.add(pick)
    out.push(GENERAL_HINT_POOL[pick])
  }
  for (const [from, to] of HINT_GROUPS) {
    if (out.length >= count) break
    take(from, to)
  }
  while (out.length < count && taken.size < GENERAL_HINT_POOL.length) take(0, GENERAL_HINT_POOL.length)
  return out
}

export const MODE_PLACEHOLDERS: Record<ChatMode, string> = {
  plan: PLAN_PLACEHOLDER,
  review: REVIEW_PLACEHOLDER,
}

/** Each mode's OWN colour family (@varic/ui `mode.*` — Plan blue, Review orange).
 *
 *  Until 2026-08-16 every mode painted itself with the app accent, so an armed Plan
 *  and an armed Review were the same composer: the border, the rail, the pill and the
 *  stamp all agreed a mode was on and none of them said which. The tones are the fix,
 *  and this map is the single place a mode is turned into one — a Record keyed by
 *  ChatMode, for MODE_STAMPS' reason: a third mode that forgets to bring a tone is a
 *  compile error, not a surface that quietly falls back to the accent.
 *
 *  Token strings, never hex: the values live in packages/ui's palette file and differ
 *  per palette AND per colour scheme. */
// `ring` is the FOCUS ring for an armed composer. It exists because the shared `focus`
// shadow is palette-aware but not MODE-aware: focusing an armed composer drew the
// accent's green ring around a Review-orange border, so two different colours claimed
// the same control. Mixed off the mode's own CSS var (Chakra emits
// `mode.review.solid` as `--chakra-colors-mode-review-solid`) at the same 3px/low-alpha
// shape the `focus` token uses, so the ring reads as the same affordance — just in the
// colour of the mode that is actually on.
export const MODE_TONE: Record<ChatMode, { solid: string; subtle: string; fg: string; ring: string }> = {
  plan: {
    solid: 'mode.plan.solid', subtle: 'mode.plan.subtle', fg: 'mode.plan.fg',
    ring: '0 0 0 3px color-mix(in srgb, var(--chakra-colors-mode-plan-solid) 22%, transparent)',
  },
  review: {
    solid: 'mode.review.solid', subtle: 'mode.review.subtle', fg: 'mode.review.fg',
    ring: '0 0 0 3px color-mix(in srgb, var(--chakra-colors-mode-review-solid) 22%, transparent)',
  },
}

// '' = "project default", on both planes: the server resolves the model per project
// (provider-pin aware — whatever vendor the project selected). The UI never names a
// concrete fallback: sending one when the user never chose made that resolution dead on
// the wire, and preselected a vendor nobody picked.
export const PROJECT_DEFAULT_MODEL = ''

// Provisional buffer key for a brand-new conversation (the real id only arrives in
// the done frame). A module-level monotonic counter makes a same-millisecond double
// mint structurally impossible — consumers only ever check `startsWith('new:')`,
// never parse the suffix.
let provisionalSeq = 0
export function mintProvisionalKey(streamId: number | null): string {
  provisionalSeq += 1
  return `new:${streamId ?? 'general'}:${Date.now()}-${provisionalSeq}`
}

// Stable client-side identity for a streamed/synthetic message (no server id
// until a reload). Stamped ONCE at creation, never recomposed — the invariant:
// a rendered message's React key must not change while the transcript is
// mounted. The provisional→real conversation re-key at the done frame used to
// recompose the positional fallback keys, remounting the whole turn's subtree
// and collapsing its freshly-attached trace at the exact moment nothing may
// move (maintainer-visible). Same module-level-counter shape as
// mintProvisionalKey above.
let clientKeySeq = 0
export function mintClientKey(): string {
  clientKeySeq += 1
  return `ck:${clientKeySeq}`
}

// F6b breadcrumb. A promoted-stream link is persisted as a normal message whose
// content is `__STREAM_LINK__:<id>:<name>` so it survives reload, then decoded back
// into a clickable client `stream-link` message. READ-ONLY now: General chat creates
// nothing, so nothing writes one any more — but every one already in a transcript
// still has to render as the link it was, not as raw marker bytes.
const STREAM_LINK_PREFIX = '__STREAM_LINK__:'

// STREAM_LINK_PREFIX is read by the DECODER too (messages.ts `toClientMessage`), so it
// crosses a module boundary — through this block rather than an `export` keyword on the
// declaration, which would make a moved body indistinguishable from an edited one.
export { STREAM_LINK_PREFIX }
