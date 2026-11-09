// The axios error envelope, read once. Both helpers were copy-pasted into 12 and 2
// files respectively before this existed; they had already drifted into three
// behaviours, which is exactly the failure a twelfth copy cannot catch.
//
// A LEAF: no react, no axios import, no service layer — the shape is all it knows.

/**
 * The server's own sentence for a failed call, or `fallback`.
 *
 * `detail` is what `ninja.errors.HttpError` puts on the wire; `error` is the older
 * hand-rolled shape a few endpoints still answer with. Both are read as `unknown`
 * and type-checked: a non-string `detail` returned as-is used to type-lie its way
 * into a `<Text>` and render `[object Object]`.
 *
 * There is deliberately NO `err.message` branch. Eleven of the twelve copies stopped
 * at the fallback, and axios's own wording is not a sentence to show a person:
 * 'timeout of 10000ms exceeded' is worse than 'Something went wrong', not better.
 * The one caller that wanted it (PlanPane, via planPaneCopy) opts in by passing
 * `axiosMessage(err)` AS its fallback — visible at the call site, which is where a
 * decision to show machine wording belongs.
 */
export function extractError(err: unknown, fallback = 'Something went wrong'): string {
  const data = (err as { response?: { data?: { detail?: unknown; error?: unknown } } })
    ?.response?.data
  return sentence(data?.detail ?? data?.error, fallback)
}

/** A string detail, or a 422's validation list (ninja and FastAPI both answer
 *  `[{msg: 'Value error, …'}]`) read as its messages without pydantic's prefix. */
function sentence(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail.trim() ? detail : fallback
  if (!Array.isArray(detail)) return fallback
  const msgs = detail
    .map(d => (d as { msg?: unknown })?.msg)
    .filter((m): m is string => typeof m === 'string' && m.trim() !== '')
    .map(m => m.replace(/^Value error, /, ''))
  return msgs.length ? msgs.join(' ') : fallback
}

/**
 * The same sentence, off a raw `fetch` Response that came back non-2xx.
 *
 * The SSE streams do not go through axios, so `extractError` cannot see their bodies —
 * every stream reader had this block inline instead. Four of them. The fifth
 * (`streamDevConsul`) did not, and the two failures the council raises as non-2xx —
 * 'The council cannot convene… This is a deployment problem, not something to retry'
 * (503, no .claude mount) and 'No <vendor> credential…' (400) — were both replaced by
 * 'Please try again', so the exact deployment state this was built to make visible read
 * as a transient blip and the user retried forever.
 *
 * Same `unknown` narrowing as `extractError`, for the same reason: a non-string `detail`
 * must fall back rather than render as `[object Object]`. A body that isn't JSON (a proxy's
 * HTML error page, an empty 502) is not a sentence either — it falls back too.
 */
export async function responseDetail(res: { json(): Promise<unknown> }, fallback: string): Promise<string> {
  let body: unknown
  try { body = await res.json() } catch { return fallback }
  const data = body as { detail?: unknown; error?: unknown } | null
  return sentence(data?.detail ?? data?.error, fallback)
}

/** Axios's own wording for a request that never reached the server, if it has one. */
export function axiosMessage(err: unknown): string {
  const message = (err as { message?: unknown })?.message
  return typeof message === 'string' && message.trim() ? message : ''
}

/** The HTTP status of a failed call, or undefined when it never got one. */
export function statusOf(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status
}
