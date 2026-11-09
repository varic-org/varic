// How a model a server serves (My model, any OpenAI-compatible server) reads where it is SHOWN:
// "mlx-community/Qwen3.6-35B-A3B-6bit" -> "Qwen3.6-35B". The stored and sent id never changes;
// the full id stays in the picker's detail and in a tooltip. Catalog models carry their own names.
//
// The rule: drop an org/path prefix, then trailing quantization/format tags and a MoE
// active-params tag. ONE pattern, in services/backend/devtools/shared_rules/short_names.json,
// which the backend reads (a harness's name); test/short_model_name.test.mjs fails when TAG
// says anything else.
export const TAG = /-(?:\d+bit|bf16|fp16|fp8|fp32|int4|int8|gguf|awq|gptq|mlx|q\d(?:_[a-z0-9]+)*|a\d+(?:\.\d+)?b)$/i

export function shortModelName(id: string): string {
  let s = id.slice(id.lastIndexOf('/') + 1)
  for (let next = s.replace(TAG, ''); next !== s && next; next = s.replace(TAG, '')) s = next
  return s || id
}

/** Each server id's shown name; two that shorten alike show their full ids. */
export function shortNames(ids: readonly string[]): Record<string, string> {
  const short = ids.map(shortModelName)
  return Object.fromEntries(ids.map((id, i) => [id, short.filter(s => s === short[i]).length > 1 ? id : short[i]]))
}

const SERVER = 'endpoint/'
/** A server row's id as its server lists it (no `endpoint/`), else null for a catalog row. */
export const serverId = (id: string): string | null => (id.startsWith(SERVER) ? id.slice(SERVER.length) : null)

/** The rows with each server model's name shortened, per server (`source`): what a picker shows. */
export function withShortNames<T extends { id: string; name: string; source?: string }>(rows: readonly T[]): T[] {
  const names: Record<string, Record<string, string>> = {}
  for (const src of new Set(rows.filter(r => serverId(r.id) !== null).map(r => r.source ?? ''))) {
    names[src] = shortNames(rows.filter(r => serverId(r.id) !== null && (r.source ?? '') === src).map(r => serverId(r.id)!))
  }
  return rows.map(r => { const id = serverId(r.id); return id === null ? r : { ...r, name: names[r.source ?? ''][id] } })
}
