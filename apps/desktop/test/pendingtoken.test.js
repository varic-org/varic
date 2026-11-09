// Unit tests for lib/pendingtoken (M7 Phase 5d) — the MAIN-process pending-token
// slot that holds a CREATE-time generated token until add-project seals it. The
// token is MEMORY-ONLY and must never leak; these tests assert the lifecycle:
// set → take-once → clear, TTL expiry, and idempotent clear.
const { test } = require('node:test');
const assert = require('node:assert');
const { PendingTokenSlot } = require('../lib/pendingtoken');

const TOK = 'sk-ant-oat01-PENDING_deadbeef-1234';

test('set then take returns the token once, then the slot is empty', () => {
  const s = new PendingTokenSlot();
  assert.equal(s.has(), false);
  s.set(TOK);
  assert.equal(s.has(), true);
  assert.equal(s.take(), TOK);
  // Consumed: a second take is null, slot is empty (can't seal into a later create).
  assert.equal(s.has(), false);
  assert.equal(s.take(), null);
  s.clear();
});

test('clear drops the token (modal cancel); take after clear is null', () => {
  const s = new PendingTokenSlot();
  s.set(TOK);
  s.clear();
  assert.equal(s.has(), false);
  assert.equal(s.take(), null);
});

test('clear is idempotent', () => {
  const s = new PendingTokenSlot();
  s.clear(); s.clear();
  assert.equal(s.take(), null);
});

test('TTL: an expired token is NOT returned by take/has (uses injected clock)', () => {
  let t = 1000;
  const s = new PendingTokenSlot({ ttlMs: 100, now: () => t });
  s.set(TOK);
  t = 1050;                       // within TTL
  assert.equal(s.has(), true);
  t = 1101;                       // past TTL (100ms)
  assert.equal(s.has(), false);
  assert.equal(s.take(), null);   // expired → not sealed
  s.clear();
});

test('set replaces a prior token (re-generate)', () => {
  const s = new PendingTokenSlot();
  s.set('sk-ant-oat01-OLD');
  s.set(TOK);
  assert.equal(s.take(), TOK);
  s.clear();
});

test('take always clears even when expired (no leak into the next create)', () => {
  let t = 0;
  const s = new PendingTokenSlot({ ttlMs: 10, now: () => t });
  s.set(TOK);
  t = 100;                        // expired
  assert.equal(s.take(), null);   // expired → null...
  t = 100;
  s.set('sk-ant-oat01-NEW');      // a fresh generate for a NEW create
  assert.equal(s.take(), 'sk-ant-oat01-NEW'); // only the new one, never the stale one
  s.clear();
});
