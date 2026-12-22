// What a send needs to name itself: the composer's resting words, the default model, and
// the client-side identities a not-yet-persisted turn is keyed by.

/** What the composer says once the chat is under way — the typing hints belong to the
 *  empty screen alone, and a static line is what a person wants beside a thread they are
 *  already reading. */
export const GENERAL_PLACEHOLDER = 'Ask anything\u2026'

/** The chat's rotating placeholder (a person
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
  'Where are the settings saved?',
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
export function mintProvisionalKey(): string {
  provisionalSeq += 1
  return `new:${Date.now()}-${provisionalSeq}`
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
