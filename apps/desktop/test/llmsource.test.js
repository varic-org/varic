const { test } = require('node:test');
const assert = require('node:assert');
const { LLM_PREFIX, resolveLlmSource } = require('../lib/llmsource');

test('re-sources a [llm]-prefixed line and strips the prefix', () => {
  const entry = {
    source: 'backend',
    stream: 'stdout',
    line: '[llm] → #a3f twin-draw · claude-sonnet · sending 12,410 chars',
    ts: 1,
  };
  const out = resolveLlmSource(entry);
  assert.equal(out.source, 'llm');
  assert.equal(out.line, '→ #a3f twin-draw · claude-sonnet · sending 12,410 chars');
  assert.equal(out.stream, 'stdout');
  assert.equal(out.ts, 1);
  assert.notEqual(out, entry); // new object — the input is never mutated
  assert.equal(entry.source, 'backend');
});

test('stderr [llm] lines keep their stream (FAILED headers)', () => {
  const out = resolveLlmSource({
    source: 'backend',
    stream: 'stderr',
    line: '[llm] ← #b12 twin-gate · FAILED · 2.1s · TimeoutError',
    ts: 2,
  });
  assert.equal(out.source, 'llm');
  assert.equal(out.stream, 'stderr');
  assert.equal(out.line, '← #b12 twin-gate · FAILED · 2.1s · TimeoutError');
});

test('body continuation lines re-source too (per-line prefix)', () => {
  const out = resolveLlmSource({
    source: 'backend',
    stream: 'stdout',
    line: '[llm]   │ some prompt line',
    ts: 3,
  });
  assert.equal(out.source, 'llm');
  assert.equal(out.line, '  │ some prompt line');
});

test('non-llm lines pass through by reference, prefix mid-line ignored', () => {
  const plain = { source: 'backend', stream: 'stdout', line: 'INFO ready', ts: 4 };
  assert.equal(resolveLlmSource(plain), plain);
  const midline = { source: 'runner:3', stream: 'stdout', line: 'saw [llm] token', ts: 5 };
  assert.equal(resolveLlmSource(midline), midline);
});

test('non-string / missing line is untouched', () => {
  const weird = { source: 'system', stream: 'stdout', line: undefined, ts: 6 };
  assert.equal(resolveLlmSource(weird), weird);
});

test('prefix constant matches the server emitter', () => {
  assert.equal(LLM_PREFIX, '[llm] ');
});
