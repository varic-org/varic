// A random id minted in the browser — a chat turn's key, a pending attachment's id.
//
// `crypto.randomUUID` exists only in a SECURE CONTEXT (https, or localhost). A trial server
// (`install.sh --trial`) serves plain http on its IP, and there the browser leaves the
// function undefined: a bare `crypto.randomUUID()` threw before the first chat request was
// ever sent, and the composer said "working" forever (first stranger install, 2026-11-30).
// `crypto.getRandomValues` is available everywhere, so the fallback is a v4 UUID built from
// it — the same shape, so nothing downstream can tell the two apart.
export function randomUUID(): string {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  const b = new Uint8Array(16)
  c.getRandomValues(b)
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const hex = [...b].map((x) => x.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}
