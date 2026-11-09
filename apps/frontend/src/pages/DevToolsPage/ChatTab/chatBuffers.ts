// The chat buffer Map's rules, pure so they are tested as behaviour (chat_buffers.test.mjs).
// A buffer belongs to one project or workspace (`scope`, a `scopeKey`) and one stream: a
// switch never adopts, dismisses or sweeps another's.

import type { Message, StreamBuffer } from './types'

type Buffers = Map<string, StreamBuffer>

// A re-keyed buffer's old key still finds it: a reader holding the provisional 'new:*' key
// (the active key, until the re-key reaches it) must never see the buffer missing for a
// render. Per Map, so the Map stays the one store; provisional keys are minted per send and
// never reused, so an alias cannot shadow another buffer.
const aliases = new WeakMap<Buffers, Map<string, string>>()

const isLive = (b: StreamBuffer) => b.loading || b.extracting || !!(b.ticketDraft && b.ticketDraft.length)

function bufferAt(buffers: Buffers, key: string): StreamBuffer | undefined {
  return buffers.get(key) ?? buffers.get(aliases.get(buffers)?.get(key) ?? '')
}

// Remount re-bind: the key of this view's live buffer (the newest, Map order), else of its
// one undismissed finished buffer with messages; null when none or ambiguous.
function findActiveBufferKey(buffers: Buffers, scope: string | null, streamId: number | null): string | null {
  let liveKey: string | null = null
  let finishedKey: string | null = null
  let finishedCount = 0
  for (const [k, b] of buffers) {
    if (b.streamId !== streamId || b.scope !== scope) continue
    // Live wins outright, even dismissed (dismiss bars finished/idle buffers only).
    if (isLive(b)) { liveKey = k; continue }
    // An errored first turn's provisional ('new:' key, no id, [user, error]) IS a candidate
    // (BUG-1): the omnibox lands in General after a fast failure, and skipping it orphaned
    // the message and its error. It cannot go stale: a retry sweeps it, New Chat dismisses it.
    if (b.dismissed) continue
    if (b.messages.length > 0) { finishedKey = k; finishedCount += 1 }
  }
  if (liveKey) return liveKey
  return finishedCount === 1 ? finishedKey : null
}

// New Chat: bar this view's finished/idle buffers from re-adoption; live ones keep winning.
function dismissBuffers(buffers: Buffers, scope: string | null, streamId: number | null): void {
  for (const b of buffers.values()) {
    if (b.streamId !== streamId || b.scope !== scope || isLive(b)) continue
    b.dismissed = true
  }
}

// A new send in this view evicts its earlier provisional buffers that never got an id
// (an errored first turn), except the one under `keep`.
function sweepProvisional(buffers: Buffers, scope: string, streamId: number | null, keep: string): void {
  for (const [k, b] of buffers) {
    if (k !== keep && k.startsWith('new:') && b.scope === scope && b.conversationId === null
        && b.streamId === streamId && !b.loading && !b.extracting) buffers.delete(k)
  }
}

// The server named the conversation: the SAME buffer object moves under its id (in-flight
// reads stay attached) and the old key aliases it. True when the key changed.
function rekeyBuffer(buffers: Buffers, from: string, to: string): boolean {
  const b = buffers.get(from)
  if (!b) return false
  b.conversationId = to
  if (from === to) return false
  if (!buffers.has(to)) {
    buffers.set(to, b)
    buffers.delete(from)
  }
  if (!aliases.has(buffers)) aliases.set(buffers, new Map())
  aliases.get(buffers)!.set(from, to)
  return true
}

// A turn's messages: what is on screen, then the new turn's bubbles. A Retry answers the user
// message already shown (R137), so its failed turn's error goes and it adds no user bubble.
function turnMessages(base: Message[], optimistic: Message[], retry = false): Message[] {
  return [...(retry && base[base.length - 1]?.role === 'error' ? base.slice(0, -1) : base), ...optimistic]
}

export { bufferAt, dismissBuffers, findActiveBufferKey, rekeyBuffer, sweepProvisional, turnMessages }
