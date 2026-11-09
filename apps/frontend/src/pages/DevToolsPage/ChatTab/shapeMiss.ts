// The shape-miss notice: the sentence a Plan or Review turn shows INSTEAD of its card
// when the reply carried no parsable fence.
//
// A LEAF — it imports nothing, which is why `shape_miss.test.mjs` can transpile it on its
// own (the fence layer's arrangement, and for the same reason).
//
// WHY THIS EXISTS. The answer is fine and is right there; only the card is missing. Today
// nothing says so, so a person comparing GPT to Claude sees cards from one and prose from
// the other and concludes the second model is worse. It is a delivery difference, not a
// quality one — which is exactly why the copy below names the model without blaming it and
// never uses the word 'failed'.

/** The done frame's `shape_miss`, validated. */
export interface ShapeMiss {
  mode: 'plan' | 'review'
  reason: string
  model: string
}

/**
 * Narrow the done frame's `shape_miss` key, or null.
 *
 * The wire is untrusted and this one is OPTIONAL on both sides — an older host sends
 * nothing, and a partial payload must render nothing rather than a notice naming
 * `undefined`. `mode` and `model` are both load-bearing (the sentence says what shape was
 * expected and who ran); `reason` is carried through as-is and may legitimately be ''.
 */
export function toShapeMiss(raw: unknown): ShapeMiss | null {
  const m = raw as { mode?: unknown; reason?: unknown; model?: unknown } | null | undefined
  if (!m || (m.mode !== 'plan' && m.mode !== 'review')) return null
  if (typeof m.model !== 'string' || !m.model.trim()) return null
  return {
    mode: m.mode,
    reason: typeof m.reason === 'string' ? m.reason : '',
    model: m.model.trim(),
  }
}

// The mode's own name, as the composer chips spell it (modes.ts labels) — the user armed
// 'Plan', so the notice says Plan.
const MODE_LABEL: Record<ShapeMiss['mode'], string> = { plan: 'Plan', review: 'Review' }

/**
 * The locked sentence. Says three things and nothing else: which shape was expected, that
 * the answer above still stands, and which model ran. No blame, no retry advice — a retry
 * may well produce a card, but so may reading the answer that is already on screen.
 */
export function shapeMissText(miss: ShapeMiss): string {
  return `This reply didn’t come back in the shape ${MODE_LABEL[miss.mode]} mode needs, `
    + `so there’s no ${miss.mode} card — the answer above is it. Ran on ${miss.model}.`
}
